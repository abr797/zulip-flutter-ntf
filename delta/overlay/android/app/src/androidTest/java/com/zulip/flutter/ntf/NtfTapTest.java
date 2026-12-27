package com.zulip.flutter.ntf;

import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.SystemClock;

import androidx.test.platform.app.InstrumentationRegistry;
import org.junit.Test;

import java.util.UUID;

import static org.junit.Assert.*;

/** Device tests for the tap envelope and account-specific PendingIntent identity. */
public class NtfTapTest {
    private static String account() {
        return UUID.randomUUID().toString().replace("-", "")
            + UUID.randomUUID().toString().replace("-", "");
    }
    private static final String EVENT = "synthetic001";
    private static final String CLICK =
        "https://zulip.example.invalid/#narrow/dm/10,43/near/101";

    @Test
    public void authenticateTapAndRejectForgedMalformedAndLoggedOutIntents() throws Exception {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        NtfSecureStore store = new NtfSecureStore(context);
        String first = account();
        String second = account();
        Uri data = Uri.parse("zulip://notification/ntf/" + first + "/" + EVENT);
        try {
            store.write(first, "synthetic");
            store.write(second, "synthetic");
            byte[] sealed = store.sealTap(first, EVENT, CLICK);
            Intent intent = new Intent(Intent.ACTION_VIEW, data)
                .putExtra(NtfTap.CLICK_EXTRA, sealed);
            Uri event = NtfTap.eventUrl(context, intent);
            assertNotNull(event);
            assertEquals(CLICK, event.getQueryParameter("click"));
            assertEquals(data.getPathSegments(), event.getPathSegments());
            assertNull(data.getQuery());
            assertNull(NtfTap.eventUrl(context, intent));

            // Plaintext from an arbitrary external ACTION_VIEW is not trusted.
            assertNull(NtfTap.eventUrl(context, new Intent(Intent.ACTION_VIEW, data)
                .putExtra(NtfTap.CLICK_EXTRA, CLICK)));
            assertNull(NtfTap.eventUrl(context, new Intent(Intent.ACTION_VIEW,
                data.buildUpon().appendQueryParameter("click", CLICK).build())));
            for (String invalid : new String[] {
                "zulip://notification//ntf/" + first + "/" + EVENT,
                "zulip://notification/ntf/" + second + "/" + EVENT,
                "zulip://notification/ntf/" + first + "/synthetic002",
                "https://zulip.example.invalid/ntf/" + first + "/" + EVENT
            }) {
                assertNull(NtfTap.eventUrl(context, new Intent(Intent.ACTION_VIEW, Uri.parse(invalid))
                    .putExtra(NtfTap.CLICK_EXTRA, sealed)));
            }
            byte[] tampered = sealed.clone();
            tampered[tampered.length - 1] ^= 1;
            assertNull(NtfTap.eventUrl(context, new Intent(Intent.ACTION_VIEW, data)
                .putExtra(NtfTap.CLICK_EXTRA, tampered)));
            store.remove(first);
            assertNull(NtfTap.eventUrl(context, new Intent(Intent.ACTION_VIEW, data)
                .putExtra(NtfTap.CLICK_EXTRA, sealed)));
        } finally {
            store.remove(first);
            store.remove(second);
        }
    }

    @Test
    public void pendingIntentIsDistinctByAccountAndAbsentForTestPush() throws Exception {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        assertTrue("Grant notification permission on the disposable device",
            manager.areNotificationsEnabled());

        NtfSecureStore store = new NtfSecureStore(context);
        String accountA = account();
        String accountB = account();
        PendingIntent first = null;
        PendingIntent second = null;
        try {
            store.write(accountA, "synthetic");
            store.write(accountB, "synthetic");
            NtfStream.Message message = new NtfStream.Message(EVENT, "Test", "Test", 3, CLICK);
            new NtfNotifications(context, accountA).show(message);
            new NtfNotifications(context, accountB).show(message);
            new NtfNotifications(context, accountA).show(
                new NtfStream.Message("synthetic002", "Enrollment", "Test", 3));
            first = pendingIntent(manager, accountA, EVENT);
            second = pendingIntent(manager, accountB, EVENT);
            assertNotNull(first);
            assertNotNull(second);
            assertNotEquals(first, second);
            assertEquals(context.getPackageName(), first.getCreatorPackage());
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                assertTrue(first.isImmutable());
                assertTrue(second.isImmutable());
            }
            assertNull(pendingIntent(manager, accountA, "synthetic002"));
        } finally {
            if (first != null) first.cancel();
            if (second != null) second.cancel();
            NtfNotifications.removeAccount(context, accountA);
            NtfNotifications.removeAccount(context, accountB);
            store.remove(accountA);
            store.remove(accountB);
        }
    }

    private PendingIntent pendingIntent(NotificationManager manager, String account, String eventId) {
        long deadline = SystemClock.elapsedRealtime() + 10_000;
        do {
            for (var entry : manager.getActiveNotifications()) {
                if (("ntf-message:" + account + ":" + eventId).equals(entry.getTag())) {
                    return entry.getNotification().contentIntent;
                }
            }
            SystemClock.sleep(100);
        } while (SystemClock.elapsedRealtime() < deadline);
        throw new AssertionError("Synthetic notification not shown");
    }
}
