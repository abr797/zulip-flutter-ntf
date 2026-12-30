package com.zulip.flutter.ntf;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;

/**
 * Durable, account-lifetime scoped channel rules. Only explicit configuration
 * may create a rule. The caller serializes access with OS channel operations.
 */
final class NtfSoundRules {
    static final String PREFIX = "ntf-message-personal-";
    private static final int CAP = 20;

    interface Store {
        String read(String account) throws Exception;
        void write(String account, String record) throws Exception;
        void remove(String account) throws Exception;
        Set<String> accountKeys() throws Exception;
    }

    private static final class Rules {
        final String origin;
        final TreeSet<Long> channels;
        Rules(String origin, TreeSet<Long> channels) {
            this.origin = origin;
            this.channels = channels;
        }
    }

    private final Store store;
    NtfSoundRules(Store store) { this.store = store; }

    private Rules read(String account) throws Exception {
        String raw = store.read(account);
        if (raw == null) return null;
        String[] parts = raw.split("\n", -1);
        if (parts.length < 3 || parts.length > CAP + 2 || !parts[0].equals("1")
                || !NtfChannelClick.sameOrigin(parts[1], parts[1])) {
            throw new IllegalStateException("Invalid NTF sound rules");
        }
        TreeSet<Long> ids = new TreeSet<>();
        for (int i = 2; i < parts.length; i++) {
            Long id = NtfChannelClick.positiveId(parts[i]);
            if (id == null || !ids.add(id)) throw new IllegalStateException("Invalid NTF sound rules");
        }
        return new Rules(parts[1], ids);
    }

    private void save(String account, Rules rules) throws Exception {
        if (rules.channels.isEmpty()) {
            store.remove(account);
            return;
        }
        StringBuilder text = new StringBuilder("1\n").append(rules.origin);
        for (long id : rules.channels) text.append('\n').append(id);
        store.write(account, text.toString());
    }

    List<Long> channels(String account) throws Exception {
        Rules rules = read(account);
        return rules == null ? Collections.emptyList() : new ArrayList<>(rules.channels);
    }

    boolean enable(String account, String origin, long id) throws Exception {
        if (id <= 0 || !NtfChannelClick.sameOrigin(origin, origin)) {
            throw new IllegalArgumentException("Invalid NTF sound target");
        }
        Rules rules = read(account);
        if (rules != null && !NtfChannelClick.sameOrigin(rules.origin, origin)) {
            throw new IllegalArgumentException("Conflicting NTF sound origin");
        }
        if (rules != null && rules.channels.contains(id)) return true;
        int total = 0;
        for (String key : store.accountKeys()) total += channels(key).size();
        if (total >= CAP) return false;
        if (rules == null) rules = new Rules(origin, new TreeSet<>());
        rules.channels.add(id);
        save(account, rules);
        return true;
    }

    void disable(String account, long id) throws Exception {
        Rules rules = read(account);
        if (rules != null && rules.channels.remove(id)) save(account, rules);
    }

    void retain(String account, Set<Long> accessible) throws Exception {
        Rules rules = read(account);
        if (rules != null && rules.channels.retainAll(accessible)) save(account, rules);
    }

    void erase(String account) throws Exception { store.remove(account); }

    String route(String account, String click) throws Exception {
        // Missing metadata cannot be an individual channel rule.
        if (!NtfChannelClick.isCandidate(click)) return null;
        Rules rules = read(account);
        if (rules == null) return null;
        Long id = NtfChannelClick.resolve(click, rules.origin);
        return id != null && rules.channels.contains(id) ? categoryId(account, id) : null;
    }

    static String accountPrefix(String account) {
        if (account == null || !account.matches("[0-9a-f]{64}")) {
            throw new IllegalArgumentException("Invalid NTF sound account");
        }
        return PREFIX + account + "-";
    }

    static String categoryId(String account, long id) {
        if (id <= 0) throw new IllegalArgumentException("Invalid NTF sound target");
        String prefix = accountPrefix(account);
        byte[] digest;
        try {
            digest = MessageDigest.getInstance("SHA-256").digest(
                (account + ":" + id).getBytes(StandardCharsets.US_ASCII));
        } catch (NoSuchAlgorithmException e) {
            throw new AssertionError(e);
        }
        StringBuilder result = new StringBuilder(prefix);
        for (byte b : digest) {
            result.append(Character.forDigit((b & 0xff) >>> 4, 16));
            result.append(Character.forDigit(b & 0xf, 16));
        }
        return result.toString();
    }

    /** The neutral suffix shown in both Android settings and the pulse rule. */
    static String code(String categoryId) {
        return categoryId.substring(categoryId.length() - 12);
    }

    static String owner(String categoryId) {
        if (categoryId == null || !categoryId.startsWith(PREFIX)) return null;
        String rest = categoryId.substring(PREFIX.length());
        return rest.matches("[0-9a-f]{64}-[0-9a-f]{64}") ? rest.substring(0, 64) : null;
    }
}
