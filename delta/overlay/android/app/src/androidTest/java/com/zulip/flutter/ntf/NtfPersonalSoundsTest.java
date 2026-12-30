package com.zulip.flutter.ntf;

import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.Context;
import android.content.ContextWrapper;
import android.content.Intent;
import android.os.SystemClock;
import android.provider.Settings;

import androidx.test.platform.app.InstrumentationRegistry;
import org.junit.Test;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import static org.junit.Assert.*;

/** Exercise the real isolated Keystore and local NotificationManager. */
public class NtfPersonalSoundsTest {
    private static final String ORIGIN = "https://zulip.example.invalid";
    private static final String RECORD = "{\"botId\":1,\"retryAt\":0,\"managed\":true,"
        + "\"baseUrl\":\"https://example.invalid\","
        + "\"topic\":\"synthetic_abcdefghijklmnopqrstuvwxyzABCDEF\"}";

    private static String account() {
        return UUID.randomUUID().toString().replace("-", "")
            + UUID.randomUUID().toString().replace("-", "");
    }

    private static NtfStream.Message message(String id, long stream) {
        return new NtfStream.Message(id, "Synthetic", "Synthetic", 2,
            ORIGIN + "/#narrow/channel/" + stream + "-renamed/topic/hello/near/101");
    }

    private static String postedChannel(NotificationManager manager, String account, String event) {
        long deadline = SystemClock.elapsedRealtime() + 3000;
        do {
            for (var active : manager.getActiveNotifications()) {
                if (("ntf-message:" + account + ":" + event).equals(active.getTag())) {
                    return active.getNotification().getChannelId();
                }
            }
            SystemClock.sleep(50);
        } while (SystemClock.elapsedRealtime() < deadline);
        return null;
    }

    @Test
    public void explicitSettingsRouteRealMessagesAndPreserveAccountIsolation() throws Exception {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        assertTrue("Disposable device must allow notifications", NtfNotifications.notificationsAllowed(context));
        String first = account(), second = account();
        NtfSecureStore store = new NtfSecureStore(context);
        String c42 = NtfSoundRules.categoryId(first, 42), c43 = NtfSoundRules.categoryId(first, 43);
        List<String> opened = new ArrayList<>();
        var launcher = new ContextWrapper(context) {
            @Override public void startActivity(Intent intent) {
                assertEquals(Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS, intent.getAction());
                assertEquals(context.getPackageName(), intent.getStringExtra(Settings.EXTRA_APP_PACKAGE));
                opened.add(intent.getStringExtra(Settings.EXTRA_CHANNEL_ID));
            }
        };
        try {
            assertNull(NtfHost.personalSounds(context, store, first));
            assertEquals("unavailable", NtfHost.openPersonalSound(launcher, store, first, ORIGIN, 42));
            assertNull(manager.getNotificationChannel(c42));
            store.write(first, RECORD);
            store.write(second, RECORD);
            assertEquals("channel", NtfHost.openPersonalSound(launcher, store, first, ORIGIN, 42));
            assertEquals("channel", NtfHost.openPersonalSound(launcher, store, first, ORIGIN, 43));
            assertEquals(c42, opened.get(0));
            assertEquals(c43, opened.get(1));
            assertEquals(NotificationManager.IMPORTANCE_DEFAULT, manager.getNotificationChannel(c42).getImportance());
            assertEquals(2, NtfHost.personalSounds(context, store, first).size());
            assertTrue(NtfHost.personalSounds(context, store, second).isEmpty());

            var firstDisplay = new NtfNotifications(context, first);
            assertEquals("submitted", firstDisplay.show(message("synthetic001", 42)));
            assertEquals(c42, postedChannel(manager, first, "synthetic001"));
            assertEquals("submitted", firstDisplay.show(message("synthetic002", 43)));
            assertEquals(c43, postedChannel(manager, first, "synthetic002"));
            assertEquals("submitted", firstDisplay.show(message("synthetic003", 44)));
            assertEquals("ntf-message-2", postedChannel(manager, first, "synthetic003"));
            assertEquals("submitted", new NtfNotifications(context, second).show(message("synthetic001", 42)));
            assertEquals("ntf-message-2", postedChannel(manager, second, "synthetic001"));
            assertEquals("submitted", NtfHost.testPersonalSound(context, store, first, 42));
            assertEquals("unavailable", NtfHost.testPersonalSound(context, store, second, 42));

            var original = manager.getNotificationChannel(c42);
            assertTrue(NtfHost.disablePersonalSound(context, store, first, 42));
            assertEquals(original, manager.getNotificationChannel(c42));
            assertEquals("submitted", firstDisplay.show(message("synthetic004", 42)));
            assertEquals("ntf-message-2", postedChannel(manager, first, "synthetic004"));
            assertEquals("channel", NtfHost.openPersonalSound(launcher, store, first, ORIGIN, 42));
            assertEquals(original, manager.getNotificationChannel(c42));
            manager.deleteNotificationChannel(c42);
            assertEquals("failed", firstDisplay.show(message("synthetic005", 42)));
            assertNull(manager.getNotificationChannel(c42)); // no recreation on push
            assertEquals("failed", NtfHost.testPersonalSound(context, store, first, 42));

            // A blocked existing personal Android category cannot be bypassed.
            String blocked = NtfSoundRules.categoryId(first, 45);
            manager.createNotificationChannel(new NotificationChannel(blocked, "Synthetic",
                NotificationManager.IMPORTANCE_NONE));
            assertEquals("channel", NtfHost.openPersonalSound(launcher, store, first, ORIGIN, 45));
            assertEquals("channelBlocked", firstDisplay.show(message("synthetic006", 45)));
            assertEquals("channelBlocked", NtfHost.testPersonalSound(context, store, first, 45));
        } finally {
            NtfNotifications.removeAccount(context, first);
            NtfNotifications.removeAccount(context, second);
            NtfPersonalSounds.removeAccount(context, first);
            NtfPersonalSounds.removeAccount(context, second);
            store.remove(first);
            store.remove(second);
        }
        assertNull(manager.getNotificationChannel(c43));
        assertNotNull(manager.getNotificationChannel("ntf-message-2"));
        assertFalse(NtfPersonalSounds.accountKeys(context).contains(first));
    }
}
