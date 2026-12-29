package com.zulip.flutter.ntf;

import android.app.Notification;
import android.app.NotificationManager;
import android.content.Context;
import android.content.ContextWrapper;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.provider.Settings;
import android.os.SystemClock;
import androidx.test.platform.app.InstrumentationRegistry;

import com.zulip.flutter.R;
import org.junit.Test;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.UUID;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;

import static org.junit.Assert.*;

/** Real Keystore and local NotificationManager regressions on a disposable device. */
public class NtfSecureStoreTest {
    private static String account() {
        return UUID.randomUUID().toString().replace("-", "")
            + UUID.randomUUID().toString().replace("-", "");
    }

    @Test
    public void statusSnapshotIsSanitizedAndDoesNotActivateStoredEnrollment() throws Exception {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        NtfSecureStore store = new NtfSecureStore(context);
        String account = account();
        String record = "{\"botId\":1,\"retryAt\":0,\"managed\":true,"
            + "\"baseUrl\":\"https://example.invalid\","
            + "\"topic\":\"synthetic_abcdefghijklmnopqrstuvwxyzABCDEF\"}";
        try {
            assertNull(NtfHost.statusSnapshot(context, store, account));
            store.write(account, record);
            var snapshot = NtfHost.statusSnapshot(context, store, account);
            assertNotNull(snapshot);
            assertEquals(2, snapshot.size());
            assertTrue(snapshot.containsKey("connection"));
            assertTrue(snapshot.containsKey("notificationsAllowed"));
            assertEquals("notConfigured", snapshot.get("connection"));
            assertEquals(NtfNotifications.notificationsAllowed(context), snapshot.get("notificationsAllowed"));
            assertEquals(record, store.read(account));
            assertFalse(NtfSubscriberService.accountKeys().contains(account));
        } finally {
            store.remove(account);
        }
    }

    @Test
    public void diagnosticsIsReadOnlyAndContainsOnlySafeFields() throws Exception {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        NtfSecureStore store = new NtfSecureStore(context);
        String account = account();
        String record = "{\"botId\":1,\"retryAt\":0,\"managed\":true,"
            + "\"baseUrl\":\"https://example.invalid\","
            + "\"topic\":\"synthetic_abcdefghijklmnopqrstuvwxyzABCDEF\"}";
        try {
            assertNull(NtfHost.diagnosticSnapshot(context, store, account));
            store.write(account, record);
            var before = manager.getNotificationChannels();
            var snapshot = NtfHost.diagnosticSnapshot(context, store, account);
            assertNotNull(snapshot);
            assertEquals("notConfigured", snapshot.get("connection"));
            assertEquals(true, snapshot.get("configured"));
            assertEquals(NtfNotifications.notificationsAllowed(context), snapshot.get("notificationsAllowed"));
            for (int i = 1; i <= 5; i++) {
                var channel = manager.getNotificationChannel("ntf-message-" + i);
                String expected = channel == null ? "notCreated"
                    : channel.getImportance() == NotificationManager.IMPORTANCE_NONE ? "blocked" : "enabled";
                assertEquals(expected, snapshot.get("channel" + i));
            }
            assertTrue(java.util.Arrays.asList("connection", "configured", "notificationsAllowed",
                "channel1", "channel2", "channel3", "channel4", "channel5", "powerSave",
                "batteryExempt", "backgroundRestricted", "version").containsAll(snapshot.keySet()));
            assertFalse(snapshot.toString().contains(account));
            assertFalse(snapshot.toString().contains("example.invalid"));
            assertFalse(snapshot.toString().contains("synthetic_"));
            assertEquals(new java.util.HashSet<>(before), new java.util.HashSet<>(manager.getNotificationChannels()));
            assertEquals(record, store.read(account));
            assertFalse(NtfSubscriberService.accountKeys().contains(account));
            store.remove(account);
            assertNull(NtfHost.diagnosticSnapshot(context, store, account));
        } finally {
            store.remove(account);
        }
    }

    /** Observe the exact outgoing Intent without actually navigating away from the test. */
    private static final class SettingsContext extends ContextWrapper {
        final ArrayList<Intent> attempts = new ArrayList<>();
        boolean rejectCategory;
        boolean rejectApp;

        SettingsContext(Context base) { super(base); }

        @Override public void startActivity(Intent intent) {
            attempts.add(intent);
            if ((rejectCategory && Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS.equals(intent.getAction()))
                    || (rejectApp && Settings.ACTION_APP_NOTIFICATION_SETTINGS.equals(intent.getAction()))) {
                throw new ActivityNotFoundException();
            }
        }
    }

    @Test
    public void soundSettingsUseOnlyRealMessageCategoriesAndSafeFallback() throws Exception {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        SettingsContext launcher = new SettingsContext(context);
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        NtfSecureStore store = new NtfSecureStore(context);
        String account = account();
        String record = "{\"botId\":1,\"retryAt\":0,\"managed\":true,"
            + "\"baseUrl\":\"https://example.invalid\","
            + "\"topic\":\"synthetic_abcdefghijklmnopqrstuvwxyzABCDEF\"}";
        try {
            var before = new HashSet<>(manager.getNotificationChannels());
            assertEquals("unavailable", NtfHost.openSoundSettings(launcher, store, account, 3));
            assertTrue(launcher.attempts.isEmpty());
            assertEquals(before, new HashSet<>(manager.getNotificationChannels()));
            store.write(account, record);
            assertEquals("failed", NtfHost.openSoundSettings(launcher, store, account, 0));
            assertEquals("failed", NtfHost.openSoundSettings(launcher, store, account, 6));
            assertTrue(launcher.attempts.isEmpty());
            assertEquals(before, new HashSet<>(manager.getNotificationChannels()));

            int[] importance = {NotificationManager.IMPORTANCE_MIN, NotificationManager.IMPORTANCE_LOW,
                NotificationManager.IMPORTANCE_DEFAULT, NotificationManager.IMPORTANCE_HIGH,
                NotificationManager.IMPORTANCE_HIGH};
            for (int p = 1; p <= 5; p++) {
                String id = "ntf-message-" + p;
                var original = manager.getNotificationChannel(id);
                assertEquals("channel", NtfHost.openSoundSettings(launcher, store, account, p));
                Intent intent = launcher.attempts.get(p - 1);
                assertEquals(Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS, intent.getAction());
                assertEquals(context.getPackageName(), intent.getStringExtra(Settings.EXTRA_APP_PACKAGE));
                assertEquals(id, intent.getStringExtra(Settings.EXTRA_CHANNEL_ID));
                assertEquals(new HashSet<>(Arrays.asList(Settings.EXTRA_APP_PACKAGE, Settings.EXTRA_CHANNEL_ID)),
                    intent.getExtras().keySet());
                assertTrue((intent.getFlags() & Intent.FLAG_ACTIVITY_NEW_TASK) != 0);
                assertNull(intent.getData());
                var channel = manager.getNotificationChannel(id);
                assertNotNull(channel);
                if (original != null) {
                    assertEquals(original, channel);
                } else {
                    assertEquals(importance[p - 1], channel.getImportance());
                }
            }
            // No other category (service/FCM) has been added or changed.
            var existingOther = new HashSet<>(before);
            existingOther.removeIf(c -> c.getId().startsWith("ntf-message-"));
            var afterOther = new HashSet<>(manager.getNotificationChannels());
            afterOther.removeIf(c -> c.getId().startsWith("ntf-message-"));
            assertEquals(existingOther, afterOther);

            launcher.rejectCategory = true;
            launcher.attempts.clear();
            assertEquals("app", NtfHost.openSoundSettings(launcher, store, account, 3));
            assertEquals(2, launcher.attempts.size());
            var fallback = launcher.attempts.get(1);
            assertEquals(Settings.ACTION_APP_NOTIFICATION_SETTINGS, fallback.getAction());
            assertEquals(context.getPackageName(), fallback.getStringExtra(Settings.EXTRA_APP_PACKAGE));
            assertEquals(java.util.Collections.singleton(Settings.EXTRA_APP_PACKAGE), fallback.getExtras().keySet());
            launcher.rejectApp = true;
            launcher.attempts.clear();
            assertEquals("failed", NtfHost.openSoundSettings(launcher, store, account, 3));
            assertEquals(2, launcher.attempts.size());
            assertEquals(record, store.read(account));
            assertFalse(NtfSubscriberService.accountKeys().contains(account));
            store.remove(account);
            launcher.attempts.clear();
            assertEquals("unavailable", NtfHost.openSoundSettings(launcher, store, account, 3));
            assertTrue(launcher.attempts.isEmpty());
        } finally {
            store.remove(account);
        }
    }

    @Test
    public void explicitLocalTestUsesMessageChannelWithoutReplacingRealNotifications() throws Exception {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        assertTrue("Grant notification permission on the disposable device",
            NtfNotifications.notificationsAllowed(context));
        NtfSecureStore store = new NtfSecureStore(context);
        String account = account();
        String other = account();
        String record = "{\"botId\":1,\"retryAt\":0,\"managed\":true,"
            + "\"baseUrl\":\"https://example.invalid\","
            + "\"topic\":\"synthetic_abcdefghijklmnopqrstuvwxyzABCDEF\"}";
        try {
            assertEquals("unavailable", NtfHost.testNotification(context, store, account));
            store.write(account, record);
            new NtfNotifications(context, account).show(
                new NtfStream.Message("synthetic001", "Real synthetic message", "Test", 3));
            new NtfNotifications(context, other).show(
                new NtfStream.Message("synthetic001", "Other synthetic message", "Test", 3));
            waitForNotification(manager, account, true);
            waitForNotification(manager, other, true);
            assertEquals("submitted", NtfHost.testNotification(context, store, account));
            assertEquals("submitted", NtfHost.testNotification(context, store, account));
            long deadline = SystemClock.elapsedRealtime() + 10_000;
            do {
                int tests = 0;
                for (var entry : manager.getActiveNotifications()) {
                    if (entry.getTag() == null
                            || !entry.getTag().startsWith("ntf-message:" + account + ":test:")) continue;
                    tests++;
                    Notification notice = entry.getNotification();
                    assertEquals("ntf-message-3", notice.getChannelId());
                    assertEquals(context.getString(R.string.ntf_test_title),
                        notice.extras.getCharSequence(Notification.EXTRA_TITLE).toString());
                    assertNull(notice.contentIntent);
                }
                if (tests == 2) break;
                if (SystemClock.elapsedRealtime() >= deadline) fail("Two distinct test notices were not observed");
                SystemClock.sleep(100);
            } while (true);
            assertTrue(hasNotification(manager, account));
            assertTrue(hasNotification(manager, other));
            assertEquals(record, store.read(account));
            assertFalse(NtfSubscriberService.accountKeys().contains(account));
            NtfNotifications.removeAccount(context, account);
            deadline = SystemClock.elapsedRealtime() + 10_000;
            do {
                boolean remaining = false;
                for (var entry : manager.getActiveNotifications()) {
                    remaining |= entry.getTag() != null
                        && entry.getTag().startsWith("ntf-message:" + account + ":");
                }
                if (!remaining) break;
                if (SystemClock.elapsedRealtime() >= deadline) fail("Account's notices were not removed");
                SystemClock.sleep(100);
            } while (true);
            assertTrue(hasNotification(manager, other));
        } finally {
            NtfNotifications.removeAccount(context, account);
            NtfNotifications.removeAccount(context, other);
            store.remove(account);
        }
    }

    @Test
    public void recordsAreEncryptedPersistentAndIsolated() throws Exception {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        NtfSecureStore store = new NtfSecureStore(context);
        String first = account();
        String second = account();
        String sample = "{\"topic\":\"synthetic_one\"}";
        File firstFile = new File(new File(context.getNoBackupFilesDir(), "ntf"), first);
        File secondFile = new File(firstFile.getParentFile(), second);
        try {
            assertNull(store.read(first));
            store.write(first, sample);
            store.write(second, "{\"topic\":\"synthetic_two\"}");
            assertEquals(sample, new NtfSecureStore(context).read(first));
            assertFalse(new String(Files.readAllBytes(firstFile.toPath()),
                StandardCharsets.ISO_8859_1).contains("synthetic_one"));
            assertTrue(store.accountKeys().contains(first));
            assertTrue(store.accountKeys().contains(second));

            // Ciphertext authenticated to the account: a swapped record must fail.
            Files.copy(firstFile.toPath(), secondFile.toPath(),
                java.nio.file.StandardCopyOption.REPLACE_EXISTING);
            assertThrows(Exception.class, () -> store.read(second));
            store.remove(first);
            assertNull(store.read(first));
            assertFalse(store.accountKeys().contains(first));
            assertTrue(store.accountKeys().contains(second));
        } finally {
            store.remove(first);
            store.remove(second);
        }
    }

    @Test
    public void encryptedDeliveryCheckpointDoesNotOverwriteEnrollment() throws Exception {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        NtfSecureStore enrollment = new NtfSecureStore(context);
        NtfSecureStore delivery = new NtfSecureStore(context, true);
        String first = account();
        String second = account();
        String cursor = "synthetic_cursor";
        File file = new File(new File(context.getNoBackupFilesDir(), "ntf-delivery"), first);
        try {
            enrollment.write(first, "{\"topic\":\"synthetic_one\"}");
            delivery.write(first, cursor);
            delivery.write(second, "synthetic_two");
            assertEquals(cursor, new NtfSecureStore(context, true).read(first));
            assertEquals("{\"topic\":\"synthetic_one\"}", enrollment.read(first));
            assertFalse(new String(Files.readAllBytes(file.toPath()),
                StandardCharsets.ISO_8859_1).contains(cursor));
            assertTrue(delivery.accountKeys().contains(first));
            delivery.remove(first);
            assertNull(delivery.read(first));
            assertFalse(delivery.accountKeys().contains(first));
            assertEquals("synthetic_two", delivery.read(second));
            assertNotNull(enrollment.read(first));
        } finally {
            delivery.remove(first);
            delivery.remove(second);
            enrollment.remove(first);
        }
    }

    @Test
    public void sameEventIdAndLogoutRemainAccountScoped() {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        assertTrue("Grant notification permission on the disposable device",
            manager.areNotificationsEnabled());
        String first = account();
        String second = account();
        NtfStream.Message message = new NtfStream.Message("synthetic001", "Test", "Test", 3);
        try {
            new NtfNotifications(context, first).show(message);
            new NtfNotifications(context, second).show(message);
            waitForNotification(manager, first, true);
            waitForNotification(manager, second, true);
            NtfNotifications.removeAccount(context, first);
            waitForNotification(manager, first, false);
            assertTrue(hasNotification(manager, second));
        } finally {
            NtfNotifications.removeAccount(context, first);
            NtfNotifications.removeAccount(context, second);
        }
    }

    private void waitForNotification(NotificationManager manager, String account, boolean expected) {
        long deadline = SystemClock.elapsedRealtime() + 10_000;
        do {
            if (hasNotification(manager, account) == expected) return;
            SystemClock.sleep(100);
        } while (SystemClock.elapsedRealtime() < deadline);
        fail("Synthetic notification did not reach expected state");
    }

    private boolean hasNotification(NotificationManager manager, String account) {
        for (var entry : manager.getActiveNotifications()) {
            if (("ntf-message:" + account + ":synthetic001").equals(entry.getTag())) return true;
        }
        return false;
    }
}
