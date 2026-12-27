package com.zulip.flutter

import android.annotation.SuppressLint
import android.app.Notification as AndroidNotification
import android.app.NotificationChannel as AndroidNotificationChannel
import android.app.NotificationManager
import android.os.SystemClock
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test

class NtfHostIsolationTest {
    @SuppressLint("MissingPermission") // Requires permission on disposable QA device.
    @Test
    fun upstreamHostOnlyEnumeratesItsOwnNotificationsAndChannels() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val manager = context.getSystemService(NotificationManager::class.java)
        assumeTrue("Requires notification permission", manager.areNotificationsEnabled())
        val host = AndroidNotificationHost(context)
        val ordinary = "ntf-test-upstream"
        val ntf = "ntf-message-test-isolation"
        val service = "ntf-service"
        val id = 42

        try {
            for (channel in listOf(ordinary, ntf, service)) {
                manager.createNotificationChannel(AndroidNotificationChannel(
                    channel, "Synthetic QA", NotificationManager.IMPORTANCE_LOW))
                manager.notify(channel, id, AndroidNotification.Builder(context, channel)
                    .setSmallIcon(R.drawable.zulip_notification)
                    .setContentTitle("Synthetic QA")
                    .setGroup("synthetic-qa-group")
                    .build())
            }

            val deadline = SystemClock.elapsedRealtime() + 10_000
            while (SystemClock.elapsedRealtime() < deadline) {
                val tags = manager.activeNotifications.map { it.tag }
                if (ordinary in tags && ntf in tags && service in tags) break
                SystemClock.sleep(100)
            }
            val systemTags = manager.activeNotifications.map { it.tag }
            assertTrue(ordinary in systemTags && ntf in systemTags && service in systemTags)

            // This channel list drives upstream's obsolete-channel deletion.
            val channels = host.getNotificationChannels().map { it.id }
            assertTrue(ordinary in channels)
            assertFalse(ntf in channels)
            assertFalse(service in channels)

            val tags = host.getActiveNotifications(emptyList(), emptyList(), false).map { it.tag }
            assertTrue(ordinary in tags)
            assertFalse(ntf in tags)
            assertFalse(service in tags)
        } finally {
            for (channel in listOf(ordinary, ntf, service)) {
                manager.cancel(channel, id)
                manager.deleteNotificationChannel(channel)
            }
        }
    }
}
