package com.zulip.flutter.ntf;

import android.content.Context;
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
    private final Context context;
    private final NtfSecureStore store;
    private final MethodChannel channel;
    private final Map<String, NtfReceiver> receivers = new HashMap<>();
    private boolean closed;

    public NtfHost(Context context, BinaryMessenger messenger) {
        this.context = context.getApplicationContext();
        store = new NtfSecureStore(this.context);
        // Keystore and disk work must not block Flutter's Android main thread.
        channel = new MethodChannel(messenger, "com.zulip.flutter/ntf",
            StandardMethodCodec.INSTANCE, messenger.makeBackgroundTaskQueue());
        channel.setMethodCallHandler(this::handle);
    }

    private synchronized void handle(MethodCall call, MethodChannel.Result result) {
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
                Set<String> stale = store.accountKeys();
                stale.addAll(receivers.keySet());
                stale.removeAll(keep);
                boolean failed = false;
                for (String key : stale) {
                    try {
                        remove(key);
                    } catch (Exception e) {
                        failed = true;
                    }
                }
                if (failed) throw new IllegalStateException("NTF cleanup incomplete");
                result.success(null);
                return;
            }
            String account = call.argument("key");
            if (!NtfSecureStore.validKey(account)) throw new IllegalArgumentException();
            switch (call.method) {
                case "read":
                    result.success(store.read(account));
                    return;
                case "write":
                    String record = call.argument("record");
                    if (record == null) throw new IllegalArgumentException();
                    store.write(account, record);
                    break;
                case "activate":
                    if (!receivers.containsKey(account)) {
                        String saved = store.read(account);
                        if (saved == null) throw new IllegalStateException();
                        JsonObject recordJson = JsonParser.parseString(saved).getAsJsonObject();
                        String base = recordJson.get("baseUrl").getAsString();
                        String topic = recordJson.get("topic").getAsString();
                        receivers.put(account, NtfReceiver.start(context, base, topic, account));
                    }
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

    private void remove(String account) throws Exception {
        NtfReceiver receiver = receivers.remove(account);
        if (receiver != null) receiver.close();
        try {
            NtfNotifications.removeAccount(context, account);
        } finally {
            store.remove(account);
        }
    }

    @Override
    public synchronized void close() {
        if (closed) return;
        closed = true;
        channel.setMethodCallHandler(null);
        for (NtfReceiver receiver : receivers.values()) receiver.close();
        receivers.clear();
    }
}
