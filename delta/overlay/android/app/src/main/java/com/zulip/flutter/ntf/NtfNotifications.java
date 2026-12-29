package com.zulip.flutter.ntf;

// Priority-channel mapping adapted from ntfy Android NotificationService at
// 294b76b6e76b7d8ed249cb9e328670186af7fa27 (Apache-2.0).
// Modified: Zulip icon/identity, internal Zulip taps, no external click, no DND bypass.

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.Context;
import android.content.pm.PackageManager;
import android.os.Build;
import androidx.annotation.Nullable;

import com.zulip.flutter.R;

/** Native notifications owned by the ntfy adapter, not by upstream FCM. */
public final class NtfNotifications {
    static final String SERVICE_CHANNEL = "ntf-service";
    private static final String CHANNEL_PREFIX = "ntf-message-";
    private static final int MESSAGE_ID = 0x004E5446;
    private static final String MESSAGE_TAG_PREFIX = "ntf-message:";

    private final Context context;
    private final NotificationManager manager;
    private final String tagPrefix;
    private final String account;

    NtfNotifications(Context context, String account) {
        this.context = context.getApplicationContext();
        manager = this.context.getSystemService(NotificationManager.class);
        this.account = account;
        tagPrefix = MESSAGE_TAG_PREFIX + account + ":";
    }

    static void removeAccount(Context context, String account) {
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        String prefix = MESSAGE_TAG_PREFIX + account + ":";
        for (var entry : manager.getActiveNotifications()) {
            if (ownsChannel(entry.getNotification().getChannelId())
                && entry.getTag() != null && entry.getTag().startsWith(prefix)) {
                manager.cancel(entry.getTag(), entry.getId());
            }
        }
    }

    /** Keep upstream's channel cleanup and FCM notification queries in their own namespace. */
    public static boolean ownsChannel(@Nullable String id) {
        return id != null && (id.startsWith(CHANNEL_PREFIX) || id.equals(SERVICE_CHANNEL));
    }

    /** App-level OS permission, independent of whether the worker is connected. */
    static boolean notificationsAllowed(Context context) {
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        return manager.areNotificationsEnabled()
            && (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU
                || context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                    == PackageManager.PERMISSION_GRANTED);
    }

    @SuppressLint("MissingPermission") // OS permission is checked immediately before post.
    void show(NtfStream.Message message) {
        if (!notificationsAllowed(context)) return;

        final int importance;
        final int name;
        switch (message.priority) {
            case 1:
                importance = NotificationManager.IMPORTANCE_MIN;
                name = R.string.ntf_priority_min;
                break;
            case 2:
                importance = NotificationManager.IMPORTANCE_LOW;
                name = R.string.ntf_priority_low;
                break;
            case 4:
                importance = NotificationManager.IMPORTANCE_HIGH;
                name = R.string.ntf_priority_high;
                break;
            case 5:
                // Android has no distinct application-controlled importance above HIGH.
                importance = NotificationManager.IMPORTANCE_HIGH;
                name = R.string.ntf_priority_max;
                break;
            default:
                importance = NotificationManager.IMPORTANCE_DEFAULT;
                name = R.string.ntf_priority_default;
                break;
        }

        String channelId = CHANNEL_PREFIX + message.priority;
        manager.createNotificationChannel(new NotificationChannel(
            channelId, context.getString(name), importance));
        CharSequence title = message.title.isEmpty()
            ? context.getApplicationInfo().loadLabel(context.getPackageManager()) : message.title;
        Notification notification = new Notification.Builder(context, channelId)
            .setSmallIcon(R.drawable.zulip_notification)
            .setContentTitle(title)
            .setContentText(message.body)
            .setStyle(new Notification.BigTextStyle().bigText(message.body))
            .setVisibility(Notification.VISIBILITY_PRIVATE)
            .setOnlyAlertOnce(true)
            .setAutoCancel(true)
            .setContentIntent(NtfTap.contentIntent(context, account, message.id, message.click))
            .build();
        try {
            // Different tag/ID and channel namespace from upstream; no URL/topic in the tag.
            manager.notify(tagPrefix + message.id, MESSAGE_ID, notification);
        } catch (SecurityException ignored) {
            // Permission may have been revoked since the check. Never log the payload.
        }
    }
}
