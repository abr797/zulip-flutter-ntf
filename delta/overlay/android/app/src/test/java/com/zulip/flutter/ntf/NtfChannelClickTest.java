package com.zulip.flutter.ntf;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;

import org.junit.Test;
import static org.junit.Assert.*;

public class NtfChannelClickTest {
    @Test
    public void sharedBridgeAndTapContract() throws Exception {
        try (var source = getClass().getResourceAsStream("/ntf-channel-clicks.tsv")) {
            assertNotNull(source);
            try (var reader = new BufferedReader(new InputStreamReader(source, StandardCharsets.UTF_8))) {
                int count = 0;
                for (String line; (line = reader.readLine()) != null; ) {
                    String[] fields = line.split("\t", -1);
                    assertEquals(3, fields.length);
                    Long expected = fields[0].equals("-") ? null : Long.valueOf(fields[0]);
                    assertEquals("Fixture " + (++count), expected,
                        NtfChannelClick.resolve(fields[2], fields[1]));
                }
                assertEquals(36, count);
            }
        }
    }

    @Test
    public void boundedAndMissingMetadata() {
        String origin = "https://zulip.example.invalid";
        String prefix = origin + "/#narrow/channel/3-dev/topic/";
        assertEquals(Long.valueOf(3), NtfChannelClick.resolve(prefix + "a".repeat(16000) + "/near/1", origin));
        assertNull(NtfChannelClick.resolve(prefix + "a".repeat(16384) + "/near/1", origin));
        assertNull(NtfChannelClick.resolve(null, origin));
        assertNull(NtfChannelClick.resolve(prefix + "topic/near/1", null));
    }
}
