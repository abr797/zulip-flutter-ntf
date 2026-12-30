package com.zulip.flutter.ntf;

import android.app.ActivityManager;
import android.content.Context;
import android.os.Build;
import android.os.PowerManager;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import io.flutter.plugin.common.BinaryMessenger;
import io.flutter.plugin.common.MethodCall;
import io.flutter.plugin.common.MethodChannel;
import io.flutter.plugin.common.StandardMethodCodec;

import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** Small Android-only Flutter host seam. Storage and receiver changes are serial. */
public final class NtfHost implements AutoCloseable {
    // Multiple Flutter engines may overlap during detach/reattach.
    private static final Object OPERATIONS = new Object();
    // Fail open to ordinary FCM in this process after a confirmed revocation,
    // even if the durable rewrite failed. Retried under the same host lock.
    // A logout can straddle UI and FCM engines. The DB checks cover process restart.
    private static final Set<String> REMOVED = new HashSet<>();
    private static final Set<String> INVALIDATION_PENDING = new HashSet<>();
    private final Context context;
    private final NtfSecureStore store;
    private final MethodChannel channel;
    private final NtfSecureStore deliveryStore;
    private volatile boolean closed;

    public NtfHost(@NonNull Context context, @NonNull BinaryMessenger messenger) {
        this.context = context.getApplicationContext();
        store = new NtfSecureStore(this.context);
        deliveryStore = new NtfSecureStore(this.context, true);
        // Keystore and disk work must not block Flutter's Android main thread.
        channel = new MethodChannel(messenger, "com.zulip.flutter/ntf",
            StandardMethodCodec.INSTANCE, messenger.makeBackgroundTaskQueue());
        channel.setMethodCallHandler(this::handle);
    }

    private void handle(MethodCall call, MethodChannel.Result result) {
        synchronized (OPERATIONS) {
            handleSerial(call, result);
        }
    }

    private void handleSerial(MethodCall call, MethodChannel.Result result) {
        try {
            if (closed) throw new IllegalStateException("NTF host closed");
            if (call.method.equals("prune")) {
                List<?> keys = call.argument("keys");
                if (keys == null) throw new IllegalArgumentException();
                Set<String> keep = new HashSet<>();
                for (Object value : keys) {
                    if (!(value instanceof String) || !NtfSecureStore.validKey((String) value)) {
                        throw new IllegalArgumentException();
                    }
                    keep.add((String) value);
                }
                Set<String> stale = NtfSubscriberService.accountKeys();
                stale.removeAll(keep);
                boolean failed = false;
                // Stop stale live subscriptions even if Keystore enumeration fails.
                for (String key : stale) {
                    try { remove(key); }
                    catch (Exception e) { failed = true; }
                }
                stale.clear();
                try { stale.addAll(store.accountKeys()); }
                catch (Exception e) { failed = true; }
                try { stale.addAll(deliveryStore.accountKeys()); }
                catch (Exception e) { failed = true; }
                try { stale.addAll(NtfPersonalSounds.accountKeys(context)); }
                catch (Exception e) { failed = true; }
                stale.removeAll(keep);
                for (String key : stale) {
                    try { remove(key); }
                    catch (Exception e) { failed = true; }
                }
                if (failed) throw new IllegalStateException("NTF cleanup incomplete");
                result.success(null);
                return;
            }
            String account = call.argument("key");
            if (!NtfSecureStore.validKey(account)) throw new IllegalArgumentException();
            switch (call.method) {
                case "read":
                    if (REMOVED.contains(account)) throw new IllegalStateException();
                    if (INVALIDATION_PENDING.contains(account)) invalidate(account);
                    result.success(store.read(account));
                    return;
                case "write":
                    if (REMOVED.contains(account)) throw new IllegalStateException();
                    String record = call.argument("record");
                    if (record == null) throw new IllegalArgumentException();
                    if (INVALIDATION_PENDING.contains(account)) invalidate(account);
                    store.write(account, record);
                    break;
                case "managed":
                    if (REMOVED.contains(account)) { result.success(false); return; }
                    String status = store.read(account);
                    result.success(!INVALIDATION_PENDING.contains(account) && status != null
                        && NtfEnrollmentRecord.isManaged(JsonParser.parseString(status).getAsJsonObject()));
                    return;
                case "status":
                    result.success(statusSnapshot(context, store, account));
                    return;
                case "diagnostics":
                    result.success(diagnosticSnapshot(context, store, account));
                    return;
                case "testNotification":
                    result.success(testNotification(context, store, account));
                    return;
                case "openSoundSettings":
                    Object priority = call.argument("priority");
                    result.success(priority instanceof Integer
                        ? openSoundSettings(context, store, account, (Integer) priority) : "failed");
                    return;
                case "personalSounds":
                    result.success(personalSounds(context, store, account));
                    return;
                case "openPersonalSound":
                    String origin = call.argument("origin");
                    result.success(openPersonalSound(context, store, account,
                        origin, positiveChannelId(call.argument("channelId"))));
                    return;
                case "testPersonalSound":
                    result.success(testPersonalSound(context, store, account,
                        positiveChannelId(call.argument("channelId"))));
                    return;
                case "disablePersonalSound":
                    result.success(disablePersonalSound(context, store, account,
                        positiveChannelId(call.argument("channelId"))));
                    return;
                case "retainPersonalSounds":
                    List<?> accessible = call.argument("channelIds");
                    if (accessible == null) throw new IllegalArgumentException();
                    Set<Long> retained = new HashSet<>();
                    for (Object value : accessible) retained.add(positiveChannelId(value));
                    // This is a trusted model access update, not an enable action.
                    // It may invalidate a rule while enrollment is temporarily revoked.
                    if (!REMOVED.contains(account)) {
                        NtfPersonalSounds.retain(context, account, retained);
                    }
                    break;
                case "ordinaryAllowed":
                    if (REMOVED.contains(account)) { result.success(false); return; }
                    try {
                        String ordinaryStatus = store.read(account);
                        result.success(INVALIDATION_PENDING.contains(account) || ordinaryStatus == null
                            || !NtfEnrollmentRecord.isManaged(JsonParser.parseString(ordinaryStatus).getAsJsonObject()));
                    } catch (Exception ignored) {
                        result.success(true); // ordinary FCM fallback, DB lifetime still checked
                    }
                    return;
                case "restore":
                    REMOVED.remove(account);
                    break;
                case "invalidate":
                    if (REMOVED.contains(account)) throw new IllegalStateException();
                    invalidate(account);
                    break;
                case "activate":
                    if (REMOVED.contains(account)) throw new IllegalStateException();
                    String saved = store.read(account);
                    if (saved == null || INVALIDATION_PENDING.contains(account)) throw new IllegalStateException();
                    JsonObject recordJson = JsonParser.parseString(saved).getAsJsonObject();
                    if (!NtfEnrollmentRecord.validEnrollment(recordJson)) throw new IllegalArgumentException();
                    String base = recordJson.get("baseUrl").getAsString();
                    String topic = recordJson.get("topic").getAsString();
                    boolean alreadyManaged = NtfEnrollmentRecord.isManaged(recordJson);
                    try {
                        NtfSubscriberService.activate(context, account, base, topic);
                        if (!NtfEnrollmentRecord.isManaged(recordJson)) {
                            recordJson.addProperty("managed", true);
                            store.write(account, recordJson.toString());
                        }
                    } catch (Exception e) {
                        // A timeout may race actual promotion. Do not leave a
                        // first-time receiver displaying while ordinary FCM is active.
                        if (!alreadyManaged) {
                            NtfSubscriberService.remove(account);
                            NtfNotifications.removeAccount(context, account);
                        }
                        throw e;
                    }
                    break;
                case "prepareRemove":
                    suspend(account);
                    break;
                case "remove":
                    remove(account);
                    break;
                default:
                    result.notImplemented();
                    return;
            }
            result.success(null);
        } catch (Exception ignored) {
            // TLS URLs, bot replies and Keystore error detail must not cross into logs.
            result.error("ntf_operation_failed", null, null);
        }
    }

    /** A sanitized read under the same lock as activation, revocation and logout. */
    @Nullable static Map<String, Object> statusSnapshot(
            Context context, NtfSecureStore store, String account) throws Exception {
        return statusSnapshot(context, store, account, false);
    }

    @Nullable static Map<String, Object> diagnosticSnapshot(
            Context context, NtfSecureStore store, String account) throws Exception {
        return statusSnapshot(context, store, account, true);
    }

    private static Map<String, Object> statusSnapshot(Context context, NtfSecureStore store,
            String account, boolean detailed) throws Exception {
        synchronized (OPERATIONS) {
            if (REMOVED.contains(account) || INVALIDATION_PENDING.contains(account)) return null;
            String connection;
            boolean configured = false;
            try {
                String enrollment = store.read(account);
                if (enrollment == null
                        || !NtfEnrollmentRecord.isManaged(JsonParser.parseString(enrollment).getAsJsonObject())) {
                    return null;
                }
                configured = true;
                connection = NtfSubscriberService.connectionStatus(context, account);
            } catch (Exception storageFailure) {
                // A worker for this exact lifetime is evidence of prior activation:
                // the host removes a first-time worker if durable activation fails.
                // Keep its status visible, but do not claim a verified connection.
                if (!NtfSubscriberService.hasLiveReceiver(account)) throw storageFailure;
                connection = "unknown";
            }
            Map<String, Object> snapshot = new HashMap<>();
            snapshot.put("connection", connection);
            try {
                snapshot.put("notificationsAllowed", NtfNotifications.notificationsAllowed(context));
            } catch (RuntimeException ignored) {
                // Permission unknown, not assumed granted.
            }
            if (detailed) {
                if (configured) snapshot.put("configured", true);
                NtfSubscriberService.addDiagnostics(account, snapshot);
                try { NtfNotifications.addChannelDiagnostics(context, snapshot); }
                catch (RuntimeException ignored) { /* Unknown. */ }
                addSystemDiagnostics(context, snapshot);
            }
            return snapshot;
        }
    }

    /** Read public Android state only; no permission requests or mutations. */
    private static void addSystemDiagnostics(Context context, Map<String, Object> snapshot) {
        try {
            PowerManager power = context.getSystemService(PowerManager.class);
            if (power != null) {
                snapshot.put("powerSave", power.isPowerSaveMode());
                snapshot.put("batteryExempt", power.isIgnoringBatteryOptimizations(context.getPackageName()));
            }
        } catch (RuntimeException ignored) { /* Unknown. */ }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            try {
                ActivityManager activity = context.getSystemService(ActivityManager.class);
                if (activity != null) snapshot.put("backgroundRestricted", activity.isBackgroundRestricted());
            } catch (RuntimeException ignored) { /* Unknown. */ }
        }
        try {
            String version = context.getPackageManager().getPackageInfo(context.getPackageName(), 0).versionName;
            if (version != null && version.matches("[0-9]{1,6}(\\.[0-9]{1,6}){1,3}")) {
                snapshot.put("version", version);
            }
        } catch (Exception ignored) { /* Unknown. */ }
    }

    /** Only the currently managed account may explicitly ask for a local test. */
    @NonNull static String testNotification(
            Context context, NtfSecureStore store, String account) throws Exception {
        synchronized (OPERATIONS) {
            if (REMOVED.contains(account) || INVALIDATION_PENDING.contains(account)) return "unavailable";
            String enrollment = store.read(account);
            if (enrollment == null
                    || !NtfEnrollmentRecord.isManaged(JsonParser.parseString(enrollment).getAsJsonObject())) {
                return "unavailable";
            }
            return new NtfNotifications(context, account).showTest();
        }
    }

    /** Only an explicit request for a currently managed account may open settings. */
    @NonNull static String openSoundSettings(
            Context context, NtfSecureStore store, String account, int priority) throws Exception {
        synchronized (OPERATIONS) {
            if (REMOVED.contains(account) || INVALIDATION_PENDING.contains(account)) return "unavailable";
            if (priority < 1 || priority > 5) return "failed";
            String enrollment = store.read(account);
            if (enrollment == null
                    || !NtfEnrollmentRecord.isManaged(JsonParser.parseString(enrollment).getAsJsonObject())) {
                return "unavailable";
            }
            return NtfNotifications.openSoundSettings(context, priority);
        }
    }

    private static long positiveChannelId(Object value) {
        if (!(value instanceof Integer) && !(value instanceof Long)) throw new IllegalArgumentException();
        long id = ((Number) value).longValue();
        if (id <= 0) throw new IllegalArgumentException();
        return id;
    }

    /** Caller holds OPERATIONS; same durable ownership proof as ordinary settings. */
    private static boolean managedForPersonalSounds(NtfSecureStore store, String account) throws Exception {
        if (REMOVED.contains(account) || INVALIDATION_PENDING.contains(account)) return false;
        String enrollment = store.read(account);
        return enrollment != null && NtfEnrollmentRecord.isManaged(
            JsonParser.parseString(enrollment).getAsJsonObject());
    }

    @Nullable static List<Map<String, Object>> personalSounds(
            Context context, NtfSecureStore store, String account) throws Exception {
        synchronized (OPERATIONS) {
            return managedForPersonalSounds(store, account)
                ? NtfPersonalSounds.snapshot(context, account) : null;
        }
    }

    @NonNull static String openPersonalSound(Context context, NtfSecureStore store,
            String account, String origin, long id) throws Exception {
        synchronized (OPERATIONS) {
            return managedForPersonalSounds(store, account)
                ? NtfPersonalSounds.open(context, account, origin, id) : "unavailable";
        }
    }

    @NonNull static String testPersonalSound(Context context, NtfSecureStore store,
            String account, long id) throws Exception {
        synchronized (OPERATIONS) {
            return managedForPersonalSounds(store, account)
                ? NtfPersonalSounds.test(context, account, id) : "unavailable";
        }
    }

    static boolean disablePersonalSound(Context context, NtfSecureStore store,
            String account, long id) throws Exception {
        synchronized (OPERATIONS) {
            if (!managedForPersonalSounds(store, account)) return false;
            NtfPersonalSounds.disable(context, account, id);
            return true;
        }
    }

    /** Keep the pinned bot identity and cooldown, but retire its subscription. */
    private void invalidate(String account) throws Exception {
        INVALIDATION_PENDING.add(account);
        try {
            String saved = store.read(account);
            if (saved != null) {
                JsonObject record = JsonParser.parseString(saved).getAsJsonObject();
                record.remove("baseUrl");
                record.remove("topic");
                record.addProperty("managed", false);
                store.write(account, record.toString());
            }
        } finally {
            // The host lock serializes status queries with this operation. Even
            // if disk fails, stop and clear notifications; a later bounded check
            // retries the durable invalidation and cannot switch to another bot.
            try { NtfSubscriberService.remove(account); }
            finally {
                try { NtfNotifications.removeAccount(context, account); }
                finally { deliveryStore.remove(account); }
            }
        }
        INVALIDATION_PENDING.remove(account);
    }

    private void suspend(String account) throws Exception {
        REMOVED.add(account);
        NtfSubscriberService.remove(account);
        NtfNotifications.removeAccount(context, account);
    }

    private void remove(String account) throws Exception {
        REMOVED.add(account);
        NtfSubscriberService.remove(account);
        try {
            NtfNotifications.removeAccount(context, account);
        } finally {
            try { NtfPersonalSounds.removeAccount(context, account); }
            finally {
                try { deliveryStore.remove(account); }
                finally { store.remove(account); }
            }
        }
        INVALIDATION_PENDING.remove(account);
    }

    @Override
    public void close() {
        if (closed) return;
        closed = true;
        channel.setMethodCallHandler(null);
        // The foreground service outlives the Flutter engine.
    }
}
