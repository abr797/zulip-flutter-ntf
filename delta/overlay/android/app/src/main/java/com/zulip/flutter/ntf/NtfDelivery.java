package com.zulip.flutter.ntf;

// Reconnect/cursor pattern adapted from ntfy Android JsonConnection,
// 294b76b6e76b7d8ed249cb9e328670186af7fa27 (Apache-2.0).
// Modified: one account, bounded encrypted checkpoint, no payload/error logging.

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.function.Consumer;

/** Owns one worker, at most one stream, and an account-scoped delivery checkpoint. */
final class NtfDelivery implements AutoCloseable {
    interface Checkpoint {
        String read() throws Exception;
        void write(String value) throws Exception;
    }

    private static final int RECENT_LIMIT = 128;
    private static final long[] RETRY_MS = {5000, 10000, 15000, 20000, 30000, 45000, 60000, 120000};

    private final String baseUrl;
    private final String topic;
    private final String scope;
    private final Checkpoint checkpoint;
    private final Consumer<NtfStream.Message> display;
    private final Runnable statusChanged;
    private final long[] retry;
    private final Object lock = new Object();
    // Disk/Keystore and notification IPC never hold the lifecycle lock. Logout
    // waits for this gate on the background host queue before deleting the store.
    private final Object deliveryGate = new Object();
    private NtfStream stream;
    private boolean closed;
    private boolean started;
    private long generation;
    enum State { CONNECTING, CONNECTED, FAILED, UNKNOWN }
    private volatile State state = State.CONNECTING;
    // Bounded observations for the active worker only; never persisted.
    private volatile long lastConnection;
    private volatile long lastReceipt;
    private volatile String lastError;

    void addDiagnostics(Map<String, Object> snapshot) {
        long connection = lastConnection;
        long receipt = lastReceipt;
        String error = lastError;
        if (connection != 0) snapshot.put("lastConnection", connection);
        if (receipt != 0) snapshot.put("lastReceipt", receipt);
        if (error != null) snapshot.put("lastError", error);
    }

    // A nonexceptional Android rejection is an observation too. It must not
    // restart the stream or undo an already committed delivery checkpoint.
    void recordDisplayOutcome(String outcome) {
        switch (outcome) {
            case "permissionDenied": lastError = "permissionDenied"; break;
            case "channelBlocked": lastError = "channelBlocked"; break;
            case "failed": lastError = "display"; break;
            default: break;
        }
    }

    // Keep the exception types private; explicit package-visible constructors
    // avoid synthetic accessors when Android desugars the enclosing callbacks.
    private static final class CheckpointFailure extends IllegalStateException {
        CheckpointFailure() {}
    }

    private static final class DisplayFailure extends IllegalStateException {
        DisplayFailure() {}
    }

    NtfDelivery(String baseUrl, String topic, Checkpoint checkpoint,
                Consumer<NtfStream.Message> display, Runnable statusChanged) {
        this(baseUrl, topic, checkpoint, display, statusChanged, RETRY_MS);
    }

    NtfDelivery(String baseUrl, String topic, Checkpoint checkpoint,
                Consumer<NtfStream.Message> display, Runnable statusChanged, long[] retry) {
        new NtfStream(baseUrl, topic).close(); // Validate before activation succeeds.
        this.baseUrl = baseUrl;
        this.topic = topic;
        this.scope = scope(baseUrl, topic);
        this.checkpoint = checkpoint;
        this.display = display;
        this.statusChanged = statusChanged;
        this.retry = retry.clone();
    }

    private static String scope(String base, String topic) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                .digest((base + "\u0000" + topic).getBytes(StandardCharsets.UTF_8));
            StringBuilder result = new StringBuilder(64);
            for (byte b : digest) result.append(String.format(java.util.Locale.ROOT, "%02x", b & 255));
            return result.toString();
        } catch (Exception e) {
            throw new IllegalStateException("NTF checkpoint scope unavailable");
        }
    }

    void start() {
        synchronized (lock) {
            if (closed || started) return;
            started = true;
            new Thread(this::run, "ntf-subscription").start();
        }
    }

    State state() { return state; }
    boolean connected() { return state == State.CONNECTED; }

    private void setState(State value) {
        boolean wasConnected = connected();
        state = value;
        // The existing foreground notice only changes when connectivity does.
        if (wasConnected != connected()) statusChanged.run();
    }

    void reconnect() {
        synchronized (lock) {
            if (closed) return;
            generation++;
            if (stream != null) stream.cancelAsync();
            setState(State.CONNECTING);
            lock.notifyAll();
        }
    }

    /** Main-thread safe cancellation; no disk/IPC or waiting for the worker. */
    void cancel() {
        synchronized (lock) {
            closed = true;
            if (stream != null) stream.cancelAsync();
            setState(State.UNKNOWN);
            lock.notifyAll();
        }
    }

    /** Called on a background thread. Prevent posts or checkpoint writes after return. */
    @Override public void close() {
        cancel();
        synchronized (deliveryGate) { /* drain any in-flight delivery */ }
    }

    private boolean current(long attemptGeneration) {
        synchronized (lock) { return !closed && generation == attemptGeneration; }
    }

    private boolean stopped() {
        synchronized (lock) { return closed; }
    }

    private static final class Recent {
        final String scope;
        final Checkpoint checkpoint;

        Recent(String scope, Checkpoint checkpoint) {
            this.scope = scope;
            this.checkpoint = checkpoint;
        }
        String watermark;
        boolean watermarkSaved;
        final List<String> ids = new ArrayList<>();

        String cursor() { return ids.isEmpty() ? watermark : ids.get(ids.size() - 1); }

        void save() throws Exception {
            checkpoint.write(scope + "\n" + (watermark == null ? "" : watermark)
                + "\n" + String.join("\n", ids));
        }
    }

    private Recent readRecent() throws Exception {
        Recent recent = new Recent(scope, checkpoint);
        String value = checkpoint.read();
        if (value == null) return recent;
        String[] parts = value.split("\n", -1);
        if (!parts[0].matches("[0-9a-f]{64}") || parts.length < 3
            || parts.length > RECENT_LIMIT + 2) throw new IllegalStateException("Invalid checkpoint");
        if (!scope.equals(parts[0])) return recent;
        if (!parts[1].isEmpty()) {
            if (!NtfStream.validWatermark(parts[1])) throw new IllegalStateException("Invalid checkpoint");
            recent.watermark = parts[1];
            recent.watermarkSaved = true;
        }
        if (parts.length == 3 && parts[2].isEmpty()) return recent;
        for (int i = 2; i < parts.length; i++) {
            String id = parts[i];
            if (!NtfStream.validId(id) || recent.ids.contains(id)) throw new IllegalStateException("Invalid checkpoint");
            recent.ids.add(id);
        }
        return recent;
    }

    private void run() {
        int failures = 0;
        Recent remembered = null;
        while (true) {
            final long attemptGeneration;
            synchronized (lock) {
                if (closed) return;
                attemptGeneration = generation;
                setState(State.CONNECTING);
            }
            long start = System.nanoTime();
            String error = "checkpoint";
            try {
                final Recent recent;
                synchronized (deliveryGate) {
                    if (!current(attemptGeneration)) continue;
                    if (remembered == null) remembered = readRecent();
                    recent = remembered;
                    if (recent.watermark != null && !recent.watermarkSaved) {
                        recent.save();
                        recent.watermarkSaved = true;
                    }
                }
                error = "stream";
                final NtfStream attempt = new NtfStream(baseUrl, topic, recent.cursor());
                synchronized (lock) {
                    if (closed) return;
                    if (generation != attemptGeneration) continue;
                    stream = attempt;
                }
                try (attempt) {
                    attempt.receive(serverTime -> {
                        synchronized (deliveryGate) {
                            if (!current(attemptGeneration)) return;
                            // The first request never replays history. Once the server
                            // accepts the stream, retain a server timestamp so a
                            // disconnect before the first event can recover its cache.
                            if (recent.cursor() == null && NtfStream.validWatermark(Long.toString(serverTime))) {
                                recent.watermark = Long.toString(serverTime);
                                try { recent.save(); recent.watermarkSaved = true; }
                                catch (Exception e) {
                                    // Retain the watermark in memory for the retry.
                                    throw new CheckpointFailure();
                                }
                            }
                            synchronized (lock) {
                                if (current(attemptGeneration)) {
                                    lastConnection = System.currentTimeMillis();
                                    setState(State.CONNECTED);
                                }
                            }
                        }
                    }, message -> {
                        synchronized (deliveryGate) {
                            if (!current(attemptGeneration) || recent.ids.contains(message.id)) return;
                            List<String> old = new ArrayList<>(recent.ids);
                            if (recent.ids.size() == RECENT_LIMIT) recent.ids.remove(0);
                            recent.ids.add(message.id);
                            try {
                                // Commit before posting: do not resurrect dismissed notifications
                                // on a crash/restart. Never persist payloads or unencrypted IDs.
                                recent.save();
                            } catch (Exception e) {
                                recent.ids.clear();
                                recent.ids.addAll(old);
                                throw new CheckpointFailure();
                            }
                            // Reconnect does not invalidate an authenticated event already
                            // accepted for this account; logout/stop does.
                            if (!stopped()) {
                                lastReceipt = System.currentTimeMillis();
                                try { display.accept(message); }
                                catch (RuntimeException e) { throw new DisplayFailure(); }
                            }
                        }
                    });
                    error = "streamEnded";
                }
            } catch (CheckpointFailure ignored) {
                error = "checkpoint";
            } catch (DisplayFailure ignored) {
                error = "display";
            } catch (Exception ignored) {
                // Storage, transport and network errors may include secrets.
                // Retry without logging and without advancing an unsaved cursor.
            } finally {
                synchronized (lock) {
                    stream = null;
                    if (!closed && generation == attemptGeneration) {
                        lastError = error;
                        setState(State.FAILED);
                    }
                }
            }
            synchronized (lock) {
                if (closed) return;
                if (generation != attemptGeneration) {
                    failures = 0;
                    continue;
                }
                if (System.nanoTime() - start >= 30_000_000_000L) failures = 0;
                long delay = retry[Math.min(failures, retry.length - 1)];
                failures = Math.min(failures + 1, retry.length - 1);
                long until = System.nanoTime() + delay * 1_000_000L;
                while (!closed && generation == attemptGeneration) {
                    long remaining = until - System.nanoTime();
                    if (remaining <= 0) break;
                    try { lock.wait(Math.max(1L, remaining / 1_000_000L)); }
                    catch (InterruptedException ignored) {}
                }
            }
        }
    }
}
