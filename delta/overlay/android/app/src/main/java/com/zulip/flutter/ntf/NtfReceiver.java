package com.zulip.flutter.ntf;

import android.content.Context;

import java.io.IOException;

/**
 * Owns one live subscription and its native notification adapter. NTF-01 is
 * provisioned only from instrumentation; no user configuration or automatic start.
 * NTF-02/03 will supply the trusted account lifecycle and foreground service.
 */
public final class NtfReceiver implements AutoCloseable {
    private final NtfStream stream;
    private final NtfNotifications notifications;
    private boolean closed;

    private NtfReceiver(Context context, String baseUrl, String topic) {
        stream = new NtfStream(baseUrl, topic);
        notifications = new NtfNotifications(context);
    }

    /** Start an asynchronous subscription; returning does not mean it is connected. */
    public static NtfReceiver start(Context context, String baseUrl, String topic) {
        NtfReceiver receiver = new NtfReceiver(context, baseUrl, topic);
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
