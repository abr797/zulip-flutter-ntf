package com.zulip.flutter.ntf;

import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import org.junit.Test;
import static org.junit.Assert.*;

public class NtfSoundRulesTest {
    private static final String A = "a".repeat(64), B = "b".repeat(64);
    private static final String ORIGIN = "https://zulip.example.invalid";

    private static class MemoryStore implements NtfSoundRules.Store {
        final Map<String, String> records = new HashMap<>();
        public String read(String account) { return records.get(account); }
        public void write(String account, String record) { records.put(account, record); }
        public void remove(String account) { records.remove(account); }
        public Set<String> accountKeys() { return new HashSet<>(records.keySet()); }
    }

    private static String click(long channel) {
        return ORIGIN + "/#narrow/channel/" + channel + "-renamed/topic/hello/near/101";
    }

    @Test
    public void explicitRulesAreStableAcrossRestartAndIsolatedByLifetime() throws Exception {
        MemoryStore disk = new MemoryStore();
        var rules = new NtfSoundRules(disk);
        assertNull(rules.route(A, click(42)));
        assertTrue(rules.enable(A, ORIGIN, 42));
        assertTrue(rules.enable(A, ORIGIN, 43));
        String first = rules.route(A, click(42));
        assertNotNull(first);
        assertNotEquals(first, rules.route(A, click(43)));
        assertNull(rules.route(B, click(42)));
        assertNull(rules.route(A, click(99)));
        assertNull(rules.route(A, click(42).replace(ORIGIN, "https://other.invalid")));
        assertNull(rules.route(A, null));
        rules = new NtfSoundRules(disk);
        assertEquals(first, rules.route(A, click(42)));
        assertTrue(rules.enable(B, ORIGIN, 42));
        assertNotEquals(first, rules.route(B, click(42)));
        rules.disable(A, 42);
        assertNull(rules.route(A, click(42)));
        assertTrue(rules.enable(A, ORIGIN, 42));
        assertEquals(first, rules.route(A, click(42)));
        rules.retain(A, Set.of(43L));
        assertNull(rules.route(A, click(42)));
        assertNotNull(rules.route(A, click(43)));
        rules.erase(A);
        assertTrue(rules.channels(A).isEmpty());
        assertNotNull(rules.route(B, click(42)));
    }

    @Test
    public void capIsInstallationWideAndNeverEvicts() throws Exception {
        var rules = new NtfSoundRules(new MemoryStore());
        for (long i = 1; i <= 19; i++) assertTrue(rules.enable(A, ORIGIN, i));
        assertTrue(rules.enable(B, ORIGIN, 1));
        assertFalse(rules.enable(B, ORIGIN, 2));
        assertTrue(rules.enable(A, ORIGIN, 19));
        assertEquals(19, rules.channels(A).size());
        assertEquals(List.of(1L), rules.channels(B));
        rules.disable(A, 1);
        assertTrue(rules.enable(B, ORIGIN, 2));
        assertEquals(List.of(1L, 2L), rules.channels(B));
    }

    @Test
    public void invalidStorageOrOriginCannotSilentlyOverrideOrFallBack() throws Exception {
        MemoryStore disk = new MemoryStore();
        var rules = new NtfSoundRules(disk);
        assertTrue(rules.enable(A, ORIGIN, 42));
        try {
            rules.enable(A, "https://other.invalid", 43);
            fail("Conflicting origin accepted");
        } catch (IllegalArgumentException expected) {}
        assertEquals(List.of(42L), rules.channels(A));
        disk.records.put(A, "corrupt");
        try {
            rules.route(A, click(42));
            fail("Corrupt active rules treated as ordinary delivery");
        } catch (IllegalStateException expected) {}
    }
}
