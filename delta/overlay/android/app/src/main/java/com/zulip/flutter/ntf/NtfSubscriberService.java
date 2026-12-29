package com.zulip.flutter.ntf;

// Foreground lifecycle adapted from ntfy Android SubscriberService and
// SubscriberServiceManager, 294b76b6e76b7d8ed249cb9e328670186af7fa27 (Apache-2.0).
// Modified: non-exported, one service for validated accounts, no boot/work alarms,
// no FCM or battery exemption, no plaintext configuration in intents or logs.

import android.annotation.SuppressLint;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.net.ConnectivityManager;
import android.net.Network;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;

import com.zulip.flutter.R;

import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;

/** Service lifetime is independent of the UI Flutter engine. Same app process only. */
public final class NtfSubscriberService extends Service {
    private static final Object LOCK = new Object();
    private static final int SERVICE_ID = 0x004E5453;
    private static final Map<String, Pending> pending = new HashMap<>();
    // A destroyed service cancels synchronously but drains storage off the
    // main thread. A replacement must wait for the same account to drain.
    private static final Map<String, NtfReceiver> retiring = new HashMap<>();
    private static NtfSubscriberService running;

    private final Map<String, NtfReceiver> receivers = new HashMap<>();
    private final Handler main = new Handler(Looper.getMainLooper());
    private ConnectivityManager connectivity;
    private ConnectivityManager.NetworkCallback networkCallback;

    private static final class Pending {
        final String base;
        final String topic;
        final CompletableFuture<Void> ready = new CompletableFuture<>();
        Pending(String base, String topic) {
            this.base = base;
            this.topic = topic;
        }
    }

    /** Called on the host background TaskQueue. Android must actually promote the
     * service before returning success. No subscription secrets cross an Intent. */
    static void activate(Context context, String account, String base, String topic) throws Exception {
        Pending request;
        while (true) {
            NtfReceiver previous;
            synchronized (LOCK) {
                previous = retiring.get(account);
                if (previous == null) {
                    if (running != null) {
                        running.addAccount(account, base, topic);
                        return;
                    }
                    request = new Pending(base, topic);
                    if (pending.putIfAbsent(account, request) != null) {
                        throw new IllegalStateException("NTF activation already pending");
                    }
                    try {
                        context.startForegroundService(new Intent(context, NtfSubscriberService.class));
                    } catch (RuntimeException e) {
                        pending.remove(account);
                        throw new IllegalStateException("NTF foreground start unavailable");
                    }
                    break;
                }
            }
            drain(account, previous);
        }
        try {
            request.ready.get(10, TimeUnit.SECONDS);
        } catch (Exception e) {
            synchronized (LOCK) {
                if (pending.get(account) == request) pending.remove(account);
                // If promotion raced the wait timeout, the successful receiver is
                // already owned by the service; the next activation is idempotent.
            }
            throw new IllegalStateException("NTF foreground start incomplete");
        }
    }

    static Set<String> accountKeys() {
        synchronized (LOCK) {
            Set<String> keys = new HashSet<>(pending.keySet());
            keys.addAll(retiring.keySet());
            if (running != null) keys.addAll(running.receivers.keySet());
            return keys;
        }
    }

    static boolean hasLiveReceiver(String account) {
        synchronized (LOCK) {
            return running != null && running.receivers.containsKey(account);
        }
    }

    /** Read only the requested account's live worker state, never its credentials. */
    @NonNull static String connectionStatus(Context context, String account) {
        synchronized (LOCK) {
            NtfReceiver receiver = running == null ? null : running.receivers.get(account);
            if (receiver == null && !pending.containsKey(account)) return "notConfigured";
            try {
                ConnectivityManager manager = context.getSystemService(ConnectivityManager.class);
                if (manager == null) return "unknown";
                if (manager.getActiveNetwork() == null) return "offline";
            } catch (RuntimeException ignored) {
                return "unknown";
            }
            if (receiver == null) return "connecting";
            return switch (receiver.state()) {
                case CONNECTING -> "connecting";
                case CONNECTED -> "connected";
                case FAILED -> "failed";
                case UNKNOWN -> "unknown";
            };
        }
    }

    /** Only the live receiver for this account, never retiring or other workers. */
    static void addDiagnostics(String account, Map<String, Object> snapshot) {
        synchronized (LOCK) {
            NtfReceiver receiver = running == null ? null : running.receivers.get(account);
            if (receiver != null) receiver.addDiagnostics(snapshot);
        }
    }

    /** Stop before deleting credentials/checkpoint. Safe against in-flight posting. */
    static void remove(String account) {
        NtfReceiver receiver;
        synchronized (LOCK) {
            Pending request = pending.remove(account);
            if (request != null) request.ready.cancel(false);
            receiver = retiring.get(account);
            if (running != null) {
                NtfReceiver active = running.receivers.remove(account);
                if (active != null) {
                    active.cancel();
                    retiring.put(account, active);
                    receiver = active;
                }
                if (running.receivers.isEmpty()) {
                    NtfSubscriberService service = running;
                    running = null;
                    service.stopSelf();
                } else {
                    running.refreshStatus();
                }
            }
        }
        if (receiver != null) drain(account, receiver);
    }

    private static void drain(String account, NtfReceiver receiver) {
        receiver.close();
        synchronized (LOCK) {
            if (retiring.get(account) == receiver) retiring.remove(account);
        }
    }

    private void addAccount(String account, String base, String topic) {
        if (!receivers.containsKey(account)) {
            receivers.put(account, NtfReceiver.start(this, base, topic, account, this::refreshStatus));
        }
        refreshStatus();
    }

    @Override @Nullable public IBinder onBind(@NonNull Intent intent) { return null; }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        synchronized (LOCK) {
            try {
                NotificationManager manager = getSystemService(NotificationManager.class);
                manager.createNotificationChannel(new NotificationChannel(
                    NtfNotifications.SERVICE_CHANNEL, getString(R.string.ntf_service_channel),
                    NotificationManager.IMPORTANCE_LOW));
                Notification notice = notice(false);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                    startForeground(SERVICE_ID, notice, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
                } else {
                    startForeground(SERVICE_ID, notice);
                }
                running = this;
                watchNetwork();
                for (Map.Entry<String, Pending> entry : pending.entrySet()) {
                    Pending request = entry.getValue();
                    try {
                        addAccount(entry.getKey(), request.base, request.topic);
                        request.ready.complete(null);
                    } catch (RuntimeException e) {
                        request.ready.completeExceptionally(new IllegalStateException("NTF activation failed"));
                    }
                }
            } catch (RuntimeException e) {
                for (Pending request : pending.values()) {
                    request.ready.completeExceptionally(new IllegalStateException("NTF service unavailable"));
                }
                stopSelf(startId);
            } finally {
                pending.clear();
            }
            if (receivers.isEmpty()) {
                if (running == this) running = null;
                stopSelf(startId);
            }
        }
        // Never reconstruct subscriptions from possibly orphaned credentials in
        // a service-only process. The authorized Flutter accounts re-activate
        // on the next app start/resume. Respect OS/user-stop restrictions.
        return START_NOT_STICKY;
    }

    private void watchNetwork() {
        if (networkCallback != null) return;
        connectivity = getSystemService(ConnectivityManager.class);
        ConnectivityManager.NetworkCallback callback = new ConnectivityManager.NetworkCallback() {
            @Override public void onAvailable(Network network) { networkChanged(); }
            @Override public void onLost(Network network) { networkChanged(); }
        };
        try {
            connectivity.registerDefaultNetworkCallback(callback);
            networkCallback = callback;
        } catch (RuntimeException ignored) {
            // Normal socket timeouts and bounded retries remain available.
        }
    }

    void networkChanged() {
        synchronized (LOCK) {
            if (running != this) return;
            for (NtfReceiver receiver : receivers.values()) receiver.reconnect();
        }
    }

    private Notification notice(boolean connected) {
        Notification.Builder builder = new Notification.Builder(this, NtfNotifications.SERVICE_CHANNEL)
            .setSmallIcon(R.drawable.zulip_notification)
            .setContentTitle(getString(R.string.ntf_service_title))
            .setContentText(getString(connected ? R.string.ntf_service_connected : R.string.ntf_service_waiting))
            .setCategory(Notification.CATEGORY_SERVICE)
            .setVisibility(Notification.VISIBILITY_PRIVATE)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setShowWhen(false);
        Intent open = getPackageManager().getLaunchIntentForPackage(getPackageName());
        if (open != null) {
            builder.setContentIntent(PendingIntent.getActivity(this, SERVICE_ID, open,
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT));
        }
        return builder.build();
    }

    @SuppressLint("MissingPermission") // Permission checked before updating the foreground notice.
    private void refreshStatus() {
        main.post(() -> {
            synchronized (LOCK) {
                if (running != this || receivers.isEmpty()) return;
                boolean connected = true;
                for (NtfReceiver receiver : receivers.values()) connected &= receiver.connected();
                try {
                    NotificationManager manager = getSystemService(NotificationManager.class);
                    if (NtfNotifications.notificationsAllowed(this)) {
                        manager.notify(SERVICE_ID, notice(connected));
                    }
                } catch (RuntimeException ignored) {
                    // OS notification permission and restrictions still apply.
                }
            }
        });
    }

    @Override public void onDestroy() {
        Map<String, NtfReceiver> stopped;
        synchronized (LOCK) {
            if (running == this) running = null;
            stopped = new HashMap<>(receivers);
            for (Map.Entry<String, NtfReceiver> entry : stopped.entrySet()) {
                entry.getValue().cancel();
                retiring.put(entry.getKey(), entry.getValue());
            }
            receivers.clear();
            if (networkCallback != null) {
                try { connectivity.unregisterNetworkCallback(networkCallback); }
                catch (RuntimeException ignored) {}
                networkCallback = null;
            }
            stopForeground(STOP_FOREGROUND_REMOVE);
        }
        if (!stopped.isEmpty()) {
            new Thread(() -> stopped.forEach(NtfSubscriberService::drain), "ntf-retire").start();
        }
        super.onDestroy();
    }
}
