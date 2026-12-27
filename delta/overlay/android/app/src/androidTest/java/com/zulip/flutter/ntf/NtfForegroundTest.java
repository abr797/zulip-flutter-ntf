package com.zulip.flutter.ntf;

import android.app.Activity;
import android.app.Notification;
import android.app.NotificationManager;
import android.content.Context;
import android.content.Intent;
import android.os.SystemClock;
import androidx.test.platform.app.InstrumentationRegistry;
import org.junit.Test;

import java.util.UUID;

import static org.junit.Assert.*;
import static org.junit.Assume.assumeTrue;

/** Disposable Android only. Activate through the same foreground service seam as enrollment. */
public class NtfForegroundTest {
    @Test
    public void foregroundNoticeAndLastAccountRemoval() throws Exception {
        String base = InstrumentationRegistry.getArguments().getString("ntfTestBaseUrl");
        assumeTrue("Requires isolated synthetic HTTPS ntfy endpoint", base != null);
        var instrumentation = InstrumentationRegistry.getInstrumentation();
        Context context = instrumentation.getTargetContext();
        NotificationManager notifications = context.getSystemService(NotificationManager.class);
        assertTrue("Grant notification permission on the disposable device", notifications.areNotificationsEnabled());
        assertTrue("Requires clean disposable installation", NtfSubscriberService.accountKeys().isEmpty());
        String first = (UUID.randomUUID().toString() + UUID.randomUUID().toString()).replace("-", "");
        String second = (UUID.randomUUID().toString() + UUID.randomUUID().toString()).replace("-", "");
        Intent launch = context.getPackageManager().getLaunchIntentForPackage(context.getPackageName());
        assertNotNull(launch);
        launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        Activity activity = instrumentation.startActivitySync(launch);
        instrumentation.waitForIdleSync();
        NtfSecureStore delivery = new NtfSecureStore(context, true);
        try {
            NtfSubscriberService.activate(context, first, base, "synthetic_ntf_03_first");
            NtfSubscriberService.activate(context, second, base, "synthetic_ntf_03_second");
            waitForNotice(notifications, true);
            NtfSubscriberService.remove(first);
            assertFalse(NtfSubscriberService.accountKeys().contains(first));
            assertTrue(NtfSubscriberService.accountKeys().contains(second));
            waitForNotice(notifications, true);
            NtfSubscriberService.remove(second);
            waitForNotice(notifications, false);
        } finally {
            NtfSubscriberService.remove(first);
            NtfSubscriberService.remove(second);
            NtfNotifications.removeAccount(context, first);
            NtfNotifications.removeAccount(context, second);
            delivery.remove(first);
            delivery.remove(second);
            instrumentation.runOnMainSync(activity::finish);
        }
    }

    private void waitForNotice(NotificationManager manager, boolean expected) {
        long deadline = SystemClock.elapsedRealtime() + (expected ? 30_000 : 10_000);
        do {
            boolean found = false;
            for (var active : manager.getActiveNotifications()) {
                Notification notification = active.getNotification();
                if (NtfNotifications.SERVICE_CHANNEL.equals(notification.getChannelId())) {
                    found = true;
                    assertTrue((notification.flags & Notification.FLAG_FOREGROUND_SERVICE) != 0);
                    assertTrue((notification.flags & Notification.FLAG_ONGOING_EVENT) != 0);
                }
            }
            if (found == expected) return;
            SystemClock.sleep(100);
        } while (SystemClock.elapsedRealtime() < deadline);
        fail("Foreground notice did not reach expected state");
    }
}
