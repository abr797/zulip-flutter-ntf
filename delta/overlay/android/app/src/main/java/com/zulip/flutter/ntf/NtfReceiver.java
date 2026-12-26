package com.zulip.flutter.ntf;

import android.content.Context;

import java.io.IOException;

/**
 * Owns one live subscription and its account-scoped native notification adapter.
 * NTF-02 starts it from trusted enrollment; NTF-03 adds foreground/reconnect.
 */
public final class NtfReceiver implements AutoCloseable {
    private final NtfStream stream;
    private final NtfNotifications notifications;
    private boolean closed;

    private NtfReceiver(Context context, String baseUrl, String topic, String account) {
        stream = new NtfStream(baseUrl, topic);
        notifications = new NtfNotifications(context, account);
    }

    /** Start an asynchronous subscription; returning does not mean it is connected. */
    public static NtfReceiver start(Context context, String baseUrl, String topic) {
        return start(context, baseUrl, topic, "synthetic");
    }

    static NtfReceiver start(Context context, String baseUrl, String topic, String account) {
        NtfReceiver receiver = new NtfReceiver(context, baseUrl, topic, account);
        new Thread(receiver::receive, "ntf-subscription").start();
        return receiver;
    }

    private void receive() {
        try {
            stream.receive(this::show);
        } catch (IOException ignored) {
            // NTF-03 will implement reconnect/status. No URL or payload logging.
        }
    }

    private synchronized void show(NtfStream.Message message) {
        if (!closed) notifications.show(message);
    }

    @Override
    public synchronized void close() {
        if (closed) return;
        closed = true; // Immediately stop posting, including any in-flight callback.
        // Do not disconnect a network stream on Android's main thread.
        new Thread(stream::close, "ntf-disconnect").start();
    }
}
