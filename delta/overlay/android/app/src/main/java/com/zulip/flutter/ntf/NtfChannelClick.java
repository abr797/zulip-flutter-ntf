package com.zulip.flutter.ntf;

import java.net.URI;
import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.StandardCharsets;
import java.util.regex.Pattern;

/** A channel-only routing candidate. No navigation, network, or payload retention. */
final class NtfChannelClick {
    private static final Pattern ORIGIN = Pattern.compile("https://[A-Za-z0-9.-]+(?::[0-9]+)?");
    private static final int MAX_CLICK_LENGTH = 16 * 1024;

    static boolean isCandidate(String click) {
        return click != null && click.length() <= MAX_CLICK_LENGTH
            && click.contains("/#narrow/channel/");
    }

    static Long resolve(String click, String trustedOrigin) {
        if (!isCandidate(click) || trustedOrigin == null) return null;
        int fragment = click.indexOf("/#");
        if (fragment < 0 || !sameOrigin(click.substring(0, fragment), trustedOrigin)) return null;
        String[] parts = click.substring(fragment + 2).split("/", 8);
        if (parts.length != 7 || !parts[0].equals("narrow") || !parts[1].equals("channel")
                || !parts[3].equals("topic") || !parts[5].equals("near")) return null;
        int separator = parts[2].indexOf('-');
        if (separator <= 0) return null;
        Long id = positiveId(parts[2].substring(0, separator));
        if (id == null || positiveId(parts[6]) == null
                || !validHashComponent(parts[2].substring(separator + 1))
                || !validHashComponent(parts[4])) return null;
        return id;
    }

    static boolean sameOrigin(String raw, String trusted) {
        if (raw == null || trusted == null || !ORIGIN.matcher(raw).matches()
                || !ORIGIN.matcher(trusted).matches()) return false;
        try {
            URI a = URI.create(raw);
            URI b = URI.create(trusted);
            return a.getHost() != null && b.getHost() != null
                && a.getHost().equalsIgnoreCase(b.getHost())
                && a.getPort() <= 65535 && b.getPort() <= 65535
                && port(a) == port(b);
        } catch (IllegalArgumentException ignored) {
            return false;
        }
    }

    private static int port(URI uri) {
        return uri.getPort() == -1 ? 443 : uri.getPort();
    }

    static Long positiveId(String raw) {
        if (raw.isEmpty() || raw.charAt(0) < '1' || raw.charAt(0) > '9') return null;
        for (int i = 1; i < raw.length(); i++) {
            char ch = raw.charAt(i);
            if (ch < '0' || ch > '9') return null;
        }
        try { return Long.valueOf(raw); }
        catch (NumberFormatException ignored) { return null; }
    }

    private static int hex(char ch) {
        if (ch >= '0' && ch <= '9') return ch - '0';
        if (ch >= 'A' && ch <= 'F') return ch - 'A' + 10;
        return -1;
    }

    // Only validate the bridge's canonical encoding and UTF-8. Never decode
    // the channel name or topic to use as an identity. Linear in bounded input.
    private static boolean validHashComponent(String text) {
        byte[] bytes = new byte[text.length()];
        int end = 0;
        for (int i = 0; i < text.length(); i++) {
            char ch = text.charAt(i);
            if (ch >= 'a' && ch <= 'z' || ch >= 'A' && ch <= 'Z'
                    || ch >= '0' && ch <= '9' || ch == '-' || ch == '_' || ch == '~') {
                bytes[end++] = (byte) ch;
            } else if (ch == '.' && i + 2 < text.length()) {
                int high = hex(text.charAt(++i));
                int low = hex(text.charAt(++i));
                if (high < 0 || low < 0) return false;
                bytes[end++] = (byte) (high * 16 + low);
            } else {
                return false;
            }
        }
        try {
            StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes, 0, end));
            return true;
        } catch (CharacterCodingException ignored) {
            return false;
        }
    }
}
