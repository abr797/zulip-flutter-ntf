package com.zulip.flutter.ntf;

import android.app.Activity;
import android.app.Notification;
import android.app.NotificationManager;
import android.content.Context;
import android.content.Intent;
import android.content.res.Configuration;
import android.os.SystemClock;
import androidx.test.platform.app.InstrumentationRegistry;
import org.junit.Test;

import com.zulip.flutter.R;

import java.util.Locale;
import java.util.UUID;

import static org.junit.Assert.*;
import static org.junit.Assume.assumeTrue;

/** Disposable Android only. Activate through the same foreground service seam as enrollment. */
public class NtfForegroundTest {
    @Test
    public void foregroundNoticeTitleUsesPulseBrandInEnglishAndRussian() {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        Configuration configuration = new Configuration(context.getResources().getConfiguration());
        configuration.setLocale(Locale.ENGLISH);
        assertEquals("pulse notification service",
            context.createConfigurationContext(configuration).getString(R.string.ntf_service_title));
        configuration.setLocale(new Locale("ru"));
        assertEquals("Служба уведомлений pulse",
            context.createConfigurationContext(configuration).getString(R.string.ntf_service_title));
    }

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
        // The real Flutter startup asynchronously prunes orphaned native keys.
        // waitForIdleSync only drains the Android main queue, not the Dart startup.
        // An encrypted synthetic orphan provides an observable, fail-closed barrier.
        String orphan = (UUID.randomUUID().toString() + UUID.randomUUID().toString()).replace("-", "");
        Intent launch = context.getPackageManager().getLaunchIntentForPackage(context.getPackageName());
        assertNotNull(launch);
        launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        NtfSecureStore enrollment = new NtfSecureStore(context);
        NtfSecureStore delivery = new NtfSecureStore(context, true);
        Activity activity = null;
        try {
            assertTrue(enrollment.accountKeys().isEmpty());
            assertTrue(delivery.accountKeys().isEmpty());
            enrollment.write(orphan, "{");
            delivery.write(orphan, "{}");
            assertTrue(enrollment.accountKeys().contains(orphan));
            assertTrue(delivery.accountKeys().contains(orphan));
            activity = instrumentation.startActivitySync(launch);
            instrumentation.waitForIdleSync();
            waitForStartupPrune(enrollment, delivery, orphan);
            NtfSubscriberService.activate(context, first, base, "synthetic_ntf_03_first");
            NtfSubscriberService.activate(context, second, base, "synthetic_ntf_03_second");
            assertTrue("First live receiver missing after activation", NtfSubscriberService.hasLiveReceiver(first));
            assertTrue("Second live receiver missing after activation", NtfSubscriberService.hasLiveReceiver(second));
            waitForNotice(context, notifications, true);
            assertNotEquals("notConfigured", NtfSubscriberService.connectionStatus(context, first));
            assertNotEquals("notConfigured", NtfSubscriberService.connectionStatus(context, second));
            // A corrupted synthetic record cannot establish durable ownership.
            // A live receiver still identifies which account needs an unknown status.
            enrollment.write(first, "{");
            var snapshot = NtfHost.statusSnapshot(context, enrollment, first);
            assertNotNull(snapshot);
            assertEquals("unknown", snapshot.get("connection"));
            assertEquals(true, snapshot.get("notificationsAllowed"));
            assertNull(NtfHost.statusSnapshot(context, enrollment, second));
            NtfSubscriberService.remove(first);
            assertThrows(Exception.class, () -> NtfHost.statusSnapshot(context, enrollment, first));
            assertEquals("notConfigured", NtfSubscriberService.connectionStatus(context, first));
            assertNotEquals("notConfigured", NtfSubscriberService.connectionStatus(context, second));
            assertFalse(NtfSubscriberService.accountKeys().contains(first));
            assertTrue(NtfSubscriberService.accountKeys().contains(second));
            waitForNotice(context, notifications, true);
            NtfSubscriberService.remove(second);
            assertEquals("notConfigured", NtfSubscriberService.connectionStatus(context, second));
            waitForNotice(context, notifications, false);
        } finally {
            NtfSubscriberService.remove(first);
            NtfSubscriberService.remove(second);
            NtfNotifications.removeAccount(context, first);
            NtfNotifications.removeAccount(context, second);
            try {
                enrollment.remove(first);
                delivery.remove(first);
                delivery.remove(second);
                enrollment.remove(orphan);
                delivery.remove(orphan);
            } finally {
                if (activity != null) instrumentation.runOnMainSync(activity::finish);
            }
        }
    }

    private void waitForStartupPrune(NtfSecureStore enrollment, NtfSecureStore delivery,
                                     String orphan) throws Exception {
        long deadline = SystemClock.elapsedRealtime() + 30_000;
        do {
            if (!enrollment.accountKeys().contains(orphan)
                    && !delivery.accountKeys().contains(orphan)) {
                assertTrue("Unexpected enrollment keys after startup prune", enrollment.accountKeys().isEmpty());
                assertTrue("Unexpected delivery keys after startup prune", delivery.accountKeys().isEmpty());
                return;
            }
            SystemClock.sleep(100);
        } while (SystemClock.elapsedRealtime() < deadline);
        fail("Startup prune did not remove the synthetic orphan");
    }

    private void waitForNotice(Context context, NotificationManager manager, boolean expected) {
        long deadline = SystemClock.elapsedRealtime() + (expected ? 30_000 : 10_000);
        do {
            boolean found = false;
            for (var active : manager.getActiveNotifications()) {
                Notification notification = active.getNotification();
                if (NtfNotifications.SERVICE_CHANNEL.equals(notification.getChannelId())) {
                    found = true;
                    assertEquals(context.getString(R.string.ntf_service_title),
                        notification.extras.getCharSequence(Notification.EXTRA_TITLE).toString());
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
