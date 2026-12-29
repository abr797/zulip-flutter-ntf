package com.zulip.flutter.ntf;

import android.content.Context;
import androidx.annotation.NonNull;

/** Android adapter for one account's reconnecting delivery worker. */
public final class NtfReceiver implements AutoCloseable {
    private final NtfDelivery delivery;

    private NtfReceiver(Context context, String baseUrl, String topic, String account,
                        NtfDelivery.Checkpoint checkpoint, Runnable statusChanged) {
        NtfNotifications notifications = new NtfNotifications(context, account);
        delivery = new NtfDelivery(baseUrl, topic, checkpoint,
            message -> display(notifications, message), statusChanged);
    }

    private void display(NtfNotifications notifications, NtfStream.Message message) {
        delivery.recordDisplayOutcome(notifications.show(message));
    }

    /** Instrumentation-only synthetic start; no durable synthetic account. */
    @NonNull public static NtfReceiver start(@NonNull Context context, @NonNull String baseUrl, @NonNull String topic) {
        NtfDelivery.Checkpoint checkpoint = new NtfDelivery.Checkpoint() {
            private String value;
            public String read() { return value; }
            public void write(String next) { value = next; }
        };
        return start(context, baseUrl, topic, "synthetic", checkpoint, () -> {});
    }

    static NtfReceiver start(Context context, String baseUrl, String topic, String account,
                             Runnable statusChanged) {
        NtfSecureStore store = new NtfSecureStore(context, true);
        NtfDelivery.Checkpoint checkpoint = new NtfDelivery.Checkpoint() {
            public String read() throws Exception { return store.read(account); }
            public void write(String value) throws Exception { store.write(account, value); }
        };
        return start(context, baseUrl, topic, account, checkpoint, statusChanged);
    }

    private static NtfReceiver start(Context context, String baseUrl, String topic, String account,
                                     NtfDelivery.Checkpoint checkpoint, Runnable statusChanged) {
        NtfReceiver receiver = new NtfReceiver(context, baseUrl, topic, account, checkpoint, statusChanged);
        receiver.delivery.start();
        return receiver;
    }

    boolean connected() { return delivery.connected(); }
    NtfDelivery.State state() { return delivery.state(); }
    void addDiagnostics(java.util.Map<String, Object> snapshot) { delivery.addDiagnostics(snapshot); }
    void reconnect() { delivery.reconnect(); }
    void cancel() { delivery.cancel(); }

    @Override public void close() { delivery.close(); }
}
