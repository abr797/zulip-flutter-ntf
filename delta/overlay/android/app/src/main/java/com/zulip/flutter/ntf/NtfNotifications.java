package com.zulip.flutter.ntf;

// Priority-channel mapping adapted from ntfy Android NotificationService at
// 294b76b6e76b7d8ed249cb9e328670186af7fa27 (Apache-2.0).
// Modified: Zulip icon/identity, internal Zulip taps, no external click, no DND bypass.

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import android.provider.Settings;
import androidx.annotation.Nullable;
import androidx.annotation.NonNull;

import com.zulip.flutter.R;

import java.util.UUID;
import java.util.function.Supplier;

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

    /** Inspect existing message channels without creating or changing any. */
    static void addChannelDiagnostics(Context context, java.util.Map<String, Object> snapshot) {
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        if (manager == null) return;
        for (int priority = 1; priority <= 5; priority++) {
            try {
                NotificationChannel channel = manager.getNotificationChannel(CHANNEL_PREFIX + priority);
                snapshot.put("channel" + priority, channel == null ? "notCreated"
                    : channel.getImportance() == NotificationManager.IMPORTANCE_NONE ? "blocked" : "enabled");
            } catch (RuntimeException ignored) { /* Unknown. */ }
        }
    }

    @NonNull String show(NtfStream.Message message) {
        CharSequence title = message.title.isEmpty()
            ? context.getApplicationInfo().loadLabel(context.getPackageManager()) : message.title;
        // The lock spans selection and post. A rule removal cannot race a
        // notification into the old category; logout drains the worker first.
        synchronized (NtfPersonalSounds.LOCK) {
            if (!notificationsAllowed(context)) return "permissionDenied";
            final String personal;
            try {
                personal = NtfPersonalSounds.route(context, account, message.click);
            } catch (Exception ignored) {
                // Unreadable active rules must not silently bypass a user's silence.
                return "failed";
            }
            return post(message.priority, personal, title, message.body, message.id,
                () -> NtfTap.contentIntent(context, account, message.id, message.click));
        }
    }

    /** Test the default real message category, with no message data or tap route. */
    @NonNull String showTest() {
        // Real message IDs are 12 alphanumeric characters; the reserved colon
        // prefix cannot collide. The account prefix preserves logout cleanup.
        return post(3, null, context.getString(R.string.ntf_test_title),
            context.getString(R.string.ntf_test_body), "test:" + UUID.randomUUID(), () -> null);
    }

    /** A synthetic test of precisely the selected existing personal category. */
    @NonNull String showPersonalTest(String personal) {
        return post(0, personal, context.getString(R.string.ntf_test_title),
            context.getString(R.string.ntf_test_body), "test:" + UUID.randomUUID(), () -> null);
    }

    /** The same IDs and defaults for real, test and user-created categories.
     * Existing categories are never re-registered or modified. */
    @Nullable private static NotificationChannel ensureMessageChannel(
            Context context, NotificationManager manager, int priority) {
        String channelId = CHANNEL_PREFIX + priority;
        NotificationChannel existing = manager.getNotificationChannel(channelId);
        if (existing != null) return existing;
        final int importance;
        final int name;
        switch (priority) {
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

        manager.createNotificationChannel(new NotificationChannel(
            channelId, context.getString(name), importance));
        return manager.getNotificationChannel(channelId);
    }

    /** Explicit Android settings launch. Extras carry only app package and category ID. */
    @NonNull static String openSoundSettings(Context context, int priority) {
        if (priority < 1 || priority > 5) return "failed";
        try {
            NotificationManager manager = context.getSystemService(NotificationManager.class);
            NotificationChannel channel = manager == null ? null : ensureMessageChannel(context, manager, priority);
            if (channel != null) return openChannelSettings(context, channel);
        } catch (RuntimeException ignored) {
            // OEM may not expose the category screen or channel creation may fail.
            // Fall back to the app notification settings without logging details.
        }
        return openAppSettings(context);
    }

    @NonNull static String openChannelSettings(Context context, NotificationChannel channel) {
        try {
            context.startActivity(new Intent(Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS)
                .putExtra(Settings.EXTRA_APP_PACKAGE, context.getPackageName())
                .putExtra(Settings.EXTRA_CHANNEL_ID, channel.getId())
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            return "channel";
        } catch (RuntimeException ignored) {
            return openAppSettings(context);
        }
    }

    @NonNull private static String openAppSettings(Context context) {
        try {
            context.startActivity(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                .putExtra(Settings.EXTRA_APP_PACKAGE, context.getPackageName())
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            return "app";
        } catch (RuntimeException ignored) {
            return "failed";
        }
    }

    /** "submitted" means only that the Android notification request returned. */
    @SuppressLint("MissingPermission") // OS permission is checked immediately before post.
    @NonNull private String post(int priority, @Nullable String personal, CharSequence title, String body,
                                 String suffix, Supplier<PendingIntent> tap) {
        if (!notificationsAllowed(context)) return "permissionDenied";
        try {
            NotificationChannel channel = priority == 0 ? null
                : ensureMessageChannel(context, manager, priority);
            if (priority != 0 && channel == null) return "failed";
            // A disabled original priority cannot be circumvented by a personal rule.
            if (channel != null && channel.getImportance() == NotificationManager.IMPORTANCE_NONE) {
                return "channelBlocked";
            }
            // Never create a personal category on delivery or select an ordinary
            // category in place of a missing/blocked active personal category.
            if (personal != null) channel = manager.getNotificationChannel(personal);
            if (channel == null) return "failed";
            if (channel.getImportance() == NotificationManager.IMPORTANCE_NONE) {
                return "channelBlocked";
            }
            if (!notificationsAllowed(context)) return "permissionDenied";
            Notification notification = new Notification.Builder(context, channel.getId())
                .setSmallIcon(R.drawable.zulip_notification)
                .setContentTitle(title)
                .setContentText(body)
                .setStyle(new Notification.BigTextStyle().bigText(body))
                .setVisibility(Notification.VISIBILITY_PRIVATE)
                .setOnlyAlertOnce(true)
                .setAutoCancel(true)
                .setContentIntent(tap.get())
                .build();
            // The test and normal messages share the same display path.
            manager.notify(tagPrefix + suffix, MESSAGE_ID, notification);
            return "submitted";
        } catch (SecurityException ignored) {
            // Permission may have been revoked since the check. Never log the payload.
            return notificationsAllowed(context) ? "failed" : "permissionDenied";
        }
    }
}
