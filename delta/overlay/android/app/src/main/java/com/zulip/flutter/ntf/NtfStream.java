package com.zulip.flutter.ntf;

// Adapted from ntfy Android (Apache-2.0), commit
// 294b76b6e76b7d8ed249cb9e328670186af7fa27:
// JsonConnection, ApiService.subscribe, NotificationParser and Util.topicUrlJson.
// Modified: one HTTPS topic, platform HTTPS and strict Gson JSON, message events only, no logs,
// no history/reconnect or persistence in this tracer bullet. See NTF-NOTICE.md.

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParseException;
import com.google.gson.JsonParser;
import com.google.gson.Strictness;
import com.google.gson.stream.JsonReader;
import com.google.gson.stream.JsonToken;

import javax.net.ssl.HttpsURLConnection;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.StringReader;
import java.net.URI;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.function.Consumer;

/** One cancellable, blocking ntfy JSON subscription. Call receive on an IO thread. */
final class NtfStream implements AutoCloseable {
    private static final int MAX_LINE_LENGTH = 64 * 1024;
    private static final String TOKEN_PATTERN = "[A-Za-z0-9_-]{1,64}";

    private final URL endpoint;
    private final String topic;
    private volatile boolean closed;
    private volatile HttpsURLConnection connection;

    NtfStream(String baseUrl, String topic) {
        this.topic = topic;
        try {
            URI base = new URI(baseUrl);
            String path = base.getRawPath();
            if (!"https".equalsIgnoreCase(base.getScheme()) || base.getHost() == null
                || base.getRawUserInfo() != null || base.getRawQuery() != null
                || base.getRawFragment() != null || path == null
                || base.getPort() == 0 || base.getPort() > 65535
                || !path.matches("(/[-A-Za-z0-9_~.]+)*/?")
                || !path.equals(base.normalize().getRawPath())
                || topic == null || !topic.matches(TOKEN_PATTERN)) {
                throw new IllegalArgumentException();
            }
            String prefix = path.endsWith("/") ? path.substring(0, path.length() - 1) : path;
            endpoint = new URI("https", null, base.getHost(), base.getPort(),
                prefix + "/" + topic + "/json", "since=none", null).toURL();
        } catch (Exception e) {
            // An invalid URL or exception's original message may contain the secret.
            throw new IllegalArgumentException("Invalid ntfy subscription");
        }
    }

    /** Reads one live stream to EOF, cancellation or failure, without replaying cache. */
    void receive(Consumer<Message> onMessage) throws IOException {
        if (closed) return;
        HttpsURLConnection current = null;
        try {
            current = (HttpsURLConnection) endpoint.openConnection();
            connection = current;
            if (closed) return;
            current.setInstanceFollowRedirects(false); // The topic is a capability secret.
            current.setUseCaches(false);
            current.setConnectTimeout(15_000);
            current.setReadTimeout(90_000); // Allows the normal ntfy keepalive interval.
            current.setRequestProperty("Accept", "application/x-ndjson");
            if (closed) return;
            if (current.getResponseCode() != 200) {
                throw new IOException("ntfy subscription rejected");
            }
            if (closed) return;
            try (BufferedReader reader = new BufferedReader(new InputStreamReader(
                current.getInputStream(), StandardCharsets.UTF_8.newDecoder()))) {
                while (!closed) {
                    String line = readLine(reader);
                    if (line == null) break;
                    Message message = parse(line);
                    if (message != null && !closed) {
                        onMessage.accept(message);
                    }
                }
            }
        } catch (IOException | SecurityException e) {
            if (!closed) {
                // In particular, do not propagate exceptions containing endpoint URLs.
                throw new IOException("ntfy subscription failed");
            }
        } finally {
            if (current != null) current.disconnect();
            connection = null;
        }
    }

    /**
     * Limit allocation per JSON line, discarding oversize events up to the newline
     * so a subsequent valid message can still be consumed.
     */
    private String readLine(BufferedReader reader) throws IOException {
        StringBuilder text = new StringBuilder();
        boolean oversize = false;
        int ch = -1;
        while (!closed && (ch = reader.read()) != -1 && ch != '\n') {
            if (text.length() < MAX_LINE_LENGTH) {
                text.append((char) ch);
            } else {
                oversize = true;
            }
        }
        if (ch == -1 && text.length() == 0) return null;
        return oversize ? "" : text.toString();
    }

    private Message parse(String line) {
        try (JsonReader reader = new JsonReader(new StringReader(line))) {
            reader.setStrictness(Strictness.STRICT);
            JsonElement value = JsonParser.parseReader(reader);
            if (!value.isJsonObject() || reader.peek() != JsonToken.END_DOCUMENT) return null;
            JsonObject event = value.getAsJsonObject();
            if (!"message".equals(stringField(event, "event"))
                || !topic.equals(stringField(event, "topic"))) {
                return null;
            }
            String id = stringField(event, "id");
            String body = stringField(event, "message");
            String title = stringField(event, "title");
            if (id == null || !id.matches(TOKEN_PATTERN) || body == null
                || (event.has("title") && !event.get("title").isJsonNull() && title == null)) {
                return null;
            }
            // Follow ntfy's toPriority: missing/out-of-range values default to 3.
            JsonElement priority = event.get("priority");
            int p = 3;
            if (priority != null && priority.isJsonPrimitive()
                && priority.getAsJsonPrimitive().isNumber()) {
                double number = priority.getAsDouble();
                if (number >= 1 && number <= 5 && number == Math.rint(number)) {
                    p = (int) number;
                }
            }
            return new Message(id, title == null ? "" : title, body, p);
        } catch (IOException | JsonParseException | IllegalStateException | NumberFormatException e) {
            return null;
        }
    }

    private static String stringField(JsonObject event, String key) {
        JsonElement element = event.get(key);
        return element != null && element.isJsonPrimitive() && element.getAsJsonPrimitive().isString()
            ? element.getAsString() : null;
    }

    /** Call on an IO thread: disconnect may need to interrupt a blocking read. */
    @Override
    public void close() {
        closed = true;
        HttpsURLConnection current = connection;
        if (current != null) current.disconnect();
    }

    static final class Message {
        final String id;
        final String title;
        final String body;
        final int priority;

        Message(String id, String title, String body, int priority) {
            this.id = id;
            this.title = title;
            this.body = body;
            this.priority = priority;
        }
    }
}
