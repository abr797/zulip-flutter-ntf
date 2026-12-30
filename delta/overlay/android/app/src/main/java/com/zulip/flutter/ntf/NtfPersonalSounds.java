package com.zulip.flutter.ntf;

import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.Context;

import com.zulip.flutter.R;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** Native rule/OS channel operations. Receiver code never takes the host lock. */
final class NtfPersonalSounds {
    static final Object LOCK = new Object();
    // Retain a failed access revocation until authenticated storage accepts it.
    // An intervening access grant must not reattach the older rule.
    private static final Map<String, Set<Long>> pendingAccess = new HashMap<>();

    private static NtfSoundRules rules(Context context) {
        return new NtfSoundRules(NtfSecureStore.sounds(context));
    }

    /** Caller holds LOCK. Failure prevents routing or reopening old rules. */
    private static NtfSoundRules reconciled(Context context, String account) throws Exception {
        NtfSoundRules rules = rules(context);
        Set<Long> retained = pendingAccess.get(account);
        if (retained != null) {
            rules.retain(account, retained);
            pendingAccess.remove(account);
        }
        return rules;
    }

    /** Caller holds LOCK across selection and notification submission. */
    static String route(Context context, String account, String click) throws Exception {
        // The isolated native tracer has no enrollment lifetime.
        return NtfSecureStore.validKey(account) && NtfChannelClick.isCandidate(click)
            ? reconciled(context, account).route(account, click) : null;
    }

    static List<Map<String, Object>> snapshot(Context context, String account) throws Exception {
        synchronized (LOCK) {
            NotificationManager manager = context.getSystemService(NotificationManager.class);
            List<Map<String, Object>> result = new ArrayList<>();
            for (long id : reconciled(context, account).channels(account)) {
                String categoryId = NtfSoundRules.categoryId(account, id);
                NotificationChannel channel = manager.getNotificationChannel(categoryId);
                Map<String, Object> row = new HashMap<>();
                row.put("channelId", id);
                row.put("code", NtfSoundRules.code(categoryId));
                row.put("state", channel == null ? "notCreated"
                    : channel.getImportance() == NotificationManager.IMPORTANCE_NONE ? "blocked" : "enabled");
                result.add(row);
            }
            return result;
        }
    }

    /** Explicitly enable (or reopen) one category. Do not overwrite OS choices. */
    static String open(Context context, String account, String origin, long id) throws Exception {
        synchronized (LOCK) {
            if (!reconciled(context, account).enable(account, origin, id)) return "limitReached";
            NotificationManager manager = context.getSystemService(NotificationManager.class);
            String categoryId = NtfSoundRules.categoryId(account, id);
            NotificationChannel channel = manager.getNotificationChannel(categoryId);
            if (channel == null) {
                manager.createNotificationChannel(new NotificationChannel(categoryId,
                    context.getString(R.string.ntf_personal_channel, NtfSoundRules.code(categoryId)),
                    NotificationManager.IMPORTANCE_DEFAULT));
                channel = manager.getNotificationChannel(categoryId);
            }
            if (channel == null) return "failed";
            return NtfNotifications.openChannelSettings(context, channel);
        }
    }

    static String test(Context context, String account, long id) throws Exception {
        synchronized (LOCK) {
            if (!reconciled(context, account).channels(account).contains(id)) return "unavailable";
            return new NtfNotifications(context, account)
                .showPersonalTest(NtfSoundRules.categoryId(account, id));
        }
    }

    static void disable(Context context, String account, long id) throws Exception {
        synchronized (LOCK) {
            // Keep the OS category, including user-selected silence. Later
            // re-enable of the same lifetime and target reuses its exact ID.
            reconciled(context, account).disable(account, id);
        }
    }

    static void retain(Context context, String account, Set<Long> accessible) throws Exception {
        synchronized (LOCK) {
            Set<Long> pending = pendingAccess.get(account);
            if (pending == null) pendingAccess.put(account, new HashSet<>(accessible));
            else pending.retainAll(accessible);
            reconciled(context, account);
        }
    }

    /** Find even disabled categories or orphaned records after interrupted logout. */
    static Set<String> accountKeys(Context context) throws Exception {
        synchronized (LOCK) {
            Set<String> keys = new HashSet<>(NtfSecureStore.sounds(context).accountKeys());
            keys.addAll(pendingAccess.keySet());
            NotificationManager manager = context.getSystemService(NotificationManager.class);
            for (NotificationChannel category : manager.getNotificationChannels()) {
                String owner = NtfSoundRules.owner(category.getId());
                if (owner != null) keys.add(owner);
            }
            return keys;
        }
    }

    /** Only after the receiver is drained and the lifetime is confirmed removed. */
    static void removeAccount(Context context, String account) throws Exception {
        synchronized (LOCK) {
            try {
                NotificationManager manager = context.getSystemService(NotificationManager.class);
                for (NotificationChannel category : manager.getNotificationChannels()) {
                    if (account.equals(NtfSoundRules.owner(category.getId()))) {
                        manager.deleteNotificationChannel(category.getId());
                        if (manager.getNotificationChannel(category.getId()) != null) {
                            throw new IllegalStateException("NTF personal channel not removed");
                        }
                    }
                }
            } finally {
                rules(context).erase(account);
                pendingAccess.remove(account);
            }
        }
    }
}
