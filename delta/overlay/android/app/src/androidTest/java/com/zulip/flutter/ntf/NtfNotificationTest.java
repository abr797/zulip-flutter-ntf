package com.zulip.flutter.ntf;

import android.app.Notification;
import android.app.NotificationManager;
import android.content.Context;
import android.service.notification.StatusBarNotification;
import android.os.SystemClock;
import androidx.test.platform.app.InstrumentationRegistry;
import org.junit.Test;

import static org.junit.Assert.*;
import static org.junit.Assume.assumeTrue;

/**
 * Device-level tracer. Opt in with an isolated, TLS-valid synthetic ntfy endpoint;
 * see docs/ntf-01-tracer.md in the private NTF repository.
 */
public class NtfNotificationTest {
    @Test
    public void liveSyntheticMessageIsShownByZulip() {
        String baseUrl = InstrumentationRegistry.getArguments().getString("ntfTestBaseUrl");
        assumeTrue("Requires isolated synthetic ntfy endpoint", baseUrl != null);
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        assertTrue("Grant notification permission on the disposable test device",
            manager.areNotificationsEnabled());
        assertEquals("Requires a clean disposable app installation", 0, countNtf(manager));

        try (NtfReceiver receiver = NtfReceiver.start(context, baseUrl, "synthetic_ntf_01")) {
            long deadline = SystemClock.elapsedRealtime() + 60_000;
            do {
                for (StatusBarNotification active : manager.getActiveNotifications()) {
                    Notification notification = active.getNotification();
                    if (!NtfNotifications.ownsChannel(notification.getChannelId())) continue;
                    assertEquals(context.getPackageName(), active.getPackageName());
                    assertEquals("NTF-01 tracer", notification.extras.getCharSequence(Notification.EXTRA_TITLE).toString());
                    assertEquals("Synthetic notification", notification.extras.getCharSequence(Notification.EXTRA_TEXT).toString());
                    assertEquals("ntf-message-5", notification.getChannelId());
                    assertEquals(NotificationManager.IMPORTANCE_HIGH,
                        manager.getNotificationChannel(notification.getChannelId()).getImportance());
                    assertNull("No external click or forged Zulip navigation", notification.contentIntent);
                    assertEquals(1, countNtf(manager));
                    return;
                }
                SystemClock.sleep(100);
            } while (SystemClock.elapsedRealtime() < deadline);
            fail("No synthetic ntfy notification received");
        } finally {
            // Only own tracer notifications on the disposable installation.
            for (StatusBarNotification active : manager.getActiveNotifications()) {
                if (NtfNotifications.ownsChannel(active.getNotification().getChannelId())) {
                    manager.cancel(active.getTag(), active.getId());
                }
            }
        }
    }

    private static int countNtf(NotificationManager manager) {
        int count = 0;
        for (StatusBarNotification notification : manager.getActiveNotifications()) {
            if (NtfNotifications.ownsChannel(notification.getNotification().getChannelId())) count++;
        }
        return count;
    }
}
