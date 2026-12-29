package com.zulip.flutter.ntf;

import org.junit.After;
import org.junit.AfterClass;
import org.junit.Before;
import org.junit.BeforeClass;
import org.junit.Test;

import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.KeyManagerFactory;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLSocketFactory;
import javax.net.ssl.TrustManagerFactory;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyStore;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.Assert.*;

/** Exercises a single live JSON subscription with a loopback HTTPS fake. */
public class NtfStreamTest {
    private static final String TOPIC = "synthetic_topic";
    private static final String MESSAGE =
        "{\"event\":\"message\",\"id\":\"synthetic001\",\"topic\":\"synthetic_topic\","
        + "\"title\":\"Test channel\",\"message\":\"Hello, мир\",\"priority\":5}";
    private static SSLContext serverTls;
    private static SSLSocketFactory defaultFactory;
    private LoopbackHttpsServer server;
    private String baseUrl;

    @BeforeClass
    public static void configureTestTls() throws Exception {
        // Generate a disposable certificate with a localhost SAN; never weaken
        // hostname verification or accept all certificates.
        Path directory = Files.createTempDirectory("ntf-test-tls");
        Path keyStorePath = directory.resolve("test.p12");
        char[] password = "test-only".toCharArray();
        try {
            Process keytool = new ProcessBuilder(
                Path.of(System.getProperty("java.home"), "bin", "keytool").toString(),
                "-genkeypair", "-alias", "fake", "-keyalg", "RSA", "-keysize", "2048",
                "-dname", "CN=localhost", "-ext", "SAN=DNS:localhost",
                "-validity", "1", "-storetype", "PKCS12",
                "-keystore", keyStorePath.toString(), "-storepass", "test-only",
                "-keypass", "test-only", "-noprompt")
                .redirectErrorStream(true).start();
            if (!keytool.waitFor(30, TimeUnit.SECONDS)) {
                keytool.destroyForcibly();
                fail("Could not generate test TLS certificate");
            }
            assertEquals(0, keytool.exitValue());
            KeyStore store = KeyStore.getInstance("PKCS12");
            try (var input = Files.newInputStream(keyStorePath)) {
                store.load(input, password);
            }
            KeyManagerFactory keys = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm());
            keys.init(store, password);
            serverTls = SSLContext.getInstance("TLS");
            serverTls.init(keys.getKeyManagers(), null, null);

            KeyStore trust = KeyStore.getInstance("PKCS12");
            trust.load(null, null);
            trust.setCertificateEntry("fake", store.getCertificate("fake"));
            TrustManagerFactory managers =
                TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
            managers.init(trust);
            SSLContext clientTls = SSLContext.getInstance("TLS");
            clientTls.init(null, managers.getTrustManagers(), null);
            defaultFactory = HttpsURLConnection.getDefaultSSLSocketFactory();
            HttpsURLConnection.setDefaultSSLSocketFactory(clientTls.getSocketFactory());
        } finally {
            Files.deleteIfExists(keyStorePath);
            Files.deleteIfExists(directory);
        }
    }

    @AfterClass
    public static void restoreTestTls() {
        if (defaultFactory != null) {
            HttpsURLConnection.setDefaultSSLSocketFactory(defaultFactory);
        }
    }

    @Before
    public void startServer() throws IOException {
        server = new LoopbackHttpsServer(serverTls);
        baseUrl = "https://localhost:" + server.port();
    }

    @After
    public void stopServer() throws Exception {
        if (server != null) server.close();
    }

    @Test
    public void connectionStateRequiresAcceptedStreamAndReflectsFailure() throws Exception {
        CountDownLatch requested = new CountDownLatch(1);
        CountDownLatch accept = new CountDownLatch(1);
        CountDownLatch disconnect = new CountDownLatch(1);
        server.createContext("/", exchange -> {
            requested.countDown();
            try {
                assertTrue(accept.await(10, TimeUnit.SECONDS));
                exchange.sendResponseHeaders(200, 0);
                assertTrue(disconnect.await(10, TimeUnit.SECONDS));
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        });
        NtfDelivery.Checkpoint checkpoint = new NtfDelivery.Checkpoint() {
            public String read() { return null; }
            public void write(String value) {}
        };
        try (NtfDelivery delivery = new NtfDelivery(baseUrl, TOPIC, checkpoint,
                ignored -> {}, () -> {}, new long[]{60_000})) {
            delivery.start();
            assertTrue(requested.await(5, TimeUnit.SECONDS));
            assertEquals(NtfDelivery.State.CONNECTING, delivery.state());
            var initial = new HashMap<String, Object>();
            delivery.addDiagnostics(initial);
            assertTrue(initial.isEmpty());
            accept.countDown();
            awaitState(delivery, NtfDelivery.State.CONNECTED);
            var connected = new HashMap<String, Object>();
            delivery.addDiagnostics(connected);
            assertTrue((Long) connected.get("lastConnection") > 0);
            assertFalse(connected.containsKey("lastReceipt"));
            assertFalse(connected.containsKey("lastError"));
            delivery.recordDisplayOutcome("channelBlocked");
            var blocked = new HashMap<String, Object>();
            delivery.addDiagnostics(blocked);
            assertEquals("channelBlocked", blocked.get("lastError"));
            assertEquals(NtfDelivery.State.CONNECTED, delivery.state());
            disconnect.countDown();
            awaitState(delivery, NtfDelivery.State.FAILED);
            assertFalse(delivery.connected());
            var failed = new HashMap<String, Object>();
            delivery.addDiagnostics(failed);
            assertEquals(connected.get("lastConnection"), failed.get("lastConnection"));
            assertTrue(List.of("stream", "streamEnded").contains(failed.get("lastError")));
        } finally {
            accept.countDown();
            disconnect.countDown();
        }
    }

    private static void awaitState(NtfDelivery delivery, NtfDelivery.State expected)
            throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (delivery.state() != expected && System.nanoTime() < deadline) Thread.sleep(10);
        assertEquals(expected, delivery.state());
    }

    @Test
    public void receivesMessageOverHttpsWithoutRequestingHistory() throws Exception {
        AtomicReference<String> request = new AtomicReference<>();
        server.createContext("/", exchange -> {
            request.set(exchange.getRequestMethod() + " " + exchange.getRequestURI());
            exchange.sendResponseHeaders(200, 0);
            try (OutputStream response = exchange.getResponseBody()) {
                response.write((MESSAGE + "\n").getBytes(StandardCharsets.UTF_8));
            }
        });

        List<NtfStream.Message> messages = new ArrayList<>();
        try (NtfStream stream = new NtfStream(baseUrl, TOPIC)) {
            stream.receive(messages::add);
        }

        assertEquals("GET /synthetic_topic/json?since=none", request.get());
        assertEquals(1, messages.size());
        NtfStream.Message message = messages.get(0);
        assertEquals("synthetic001", message.id);
        assertEquals("Test channel", message.title);
        assertEquals("Hello, мир", message.body);
        assertEquals(5, message.priority);
    }
    @Test
    public void carriesOptionalClickWithoutDroppingMalformedClickMessages() throws Exception {
        String click = "https://zulip.example.invalid/#narrow/channel/3-dev/topic/.C3.BC/near/101";
        server.createContext("/", exchange -> {
            exchange.sendResponseHeaders(200, 0);
            try (OutputStream response = exchange.getResponseBody()) {
                String lines = MESSAGE.substring(0, MESSAGE.length() - 1)
                    + ",\"click\":\"" + click + "\"}\n"
                    + MESSAGE.substring(0, MESSAGE.length() - 1) + ",\"click\":123}\n"
                    + MESSAGE + "\n";
                response.write(lines.getBytes(StandardCharsets.UTF_8));
            }
        });
        List<NtfStream.Message> messages = new ArrayList<>();
        try (NtfStream stream = new NtfStream(baseUrl, TOPIC)) {
            stream.receive(messages::add);
        }
        assertEquals(3, messages.size());
        assertEquals(click, messages.get(0).click);
        assertNull(messages.get(1).click);
        assertNull(messages.get(2).click);
    }

    @Test
    public void ignoresNonMessagesMalformedAndWrongTopicsThenContinues() throws Exception {
        server.createContext("/", exchange -> {
            exchange.sendResponseHeaders(200, 0);
            try (OutputStream response = exchange.getResponseBody()) {
                String lines = "{\"event\":\"open\",\"topic\":\"synthetic_topic\"}\n"
                    + "{\"event\":\"keepalive\"}\n"
                    + "not JSON\n"
                    + "{event:'message',id:'bad',topic:'synthetic_topic',message:'not strict JSON'}\n"
                    + MESSAGE.replace("synthetic_topic", "wrong_topic") + "\n"
                    + MESSAGE.replace("synthetic001", "all") + "\n"
                    + MESSAGE.replace("synthetic001", "10m") + "\n"
                    + MESSAGE.replace("\"Hello, мир\"", "123") + "\n"
                    + MESSAGE + " trailing\n"
                    + "x".repeat(70_000) + "\n"
                    + MESSAGE + "\n";
                response.write(lines.getBytes(StandardCharsets.UTF_8));
            }
        });
        List<NtfStream.Message> messages = new ArrayList<>();
        try (NtfStream stream = new NtfStream(baseUrl, TOPIC)) {
            stream.receive(messages::add);
        }
        assertEquals(1, messages.size());
        assertEquals("synthetic001", messages.get(0).id);
    }

    @Test
    public void resumesUsingCursorAndDeduplicatesAcrossReconnectAndRestart() throws Exception {
        List<String> queries = new java.util.concurrent.CopyOnWriteArrayList<>();
        server.createContext("/", exchange -> {
            String query = exchange.getRequestURI().getQuery();
            queries.add(query);
            exchange.sendResponseHeaders(200, 0);
            try (OutputStream response = exchange.getResponseBody()) {
                response.write((MESSAGE + "\n").getBytes(StandardCharsets.UTF_8));
                if (!query.equals("since=none")) {
                    response.write((MESSAGE.replace("synthetic001", "synthetic002") + "\n").getBytes(StandardCharsets.UTF_8));
                }
            }
        });
        AtomicReference<String> saved = new AtomicReference<>();
        NtfDelivery.Checkpoint checkpoint = new NtfDelivery.Checkpoint() {
            public String read() { return saved.get(); }
            public void write(String value) { saved.set(value); }
        };
        List<String> seen = new java.util.concurrent.CopyOnWriteArrayList<>();
        CountDownLatch first = new CountDownLatch(1);
        try (NtfDelivery delivery = new NtfDelivery(baseUrl, TOPIC, checkpoint, m -> {
            seen.add(m.id);
            if (m.id.equals("synthetic002")) first.countDown();
        }, () -> {}, new long[]{20, 40})) {
            delivery.start();
            assertTrue(first.await(5, TimeUnit.SECONDS));
        }
        assertEquals(List.of("synthetic001", "synthetic002"), seen);
        assertEquals("since=none", queries.get(0));
        assertEquals("since=synthetic001", queries.get(1));
        CountDownLatch replay = new CountDownLatch(1);
        try (NtfDelivery delivery = new NtfDelivery(baseUrl, TOPIC, checkpoint, m -> {
            seen.add(m.id);
        }, () -> { if (queries.contains("since=synthetic002")) replay.countDown(); }, new long[]{20})) {
            delivery.start();
            assertTrue(replay.await(5, TimeUnit.SECONDS));
            // Allow the response to be consumed; subsequent duplicate-only
            // reconnect proves the cursor was unchanged.
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
            while (java.util.Collections.frequency(queries, "since=synthetic002") < 2
                    && System.nanoTime() < deadline) Thread.sleep(10);
            assertTrue(java.util.Collections.frequency(queries, "since=synthetic002") >= 2);
        }
        assertEquals(List.of("synthetic001", "synthetic002"), seen);
    }

    @Test
    public void failedCheckpointDoesNotPostOrAdvanceCursor() throws Exception {
        List<String> queries = new java.util.concurrent.CopyOnWriteArrayList<>();
        server.createContext("/", exchange -> {
            queries.add(exchange.getRequestURI().getQuery());
            exchange.sendResponseHeaders(200, 0);
            try (OutputStream response = exchange.getResponseBody()) {
                response.write((MESSAGE + "\n").getBytes(StandardCharsets.UTF_8));
            }
        });
        AtomicBoolean failFirstWrite = new AtomicBoolean(true);
        AtomicReference<String> saved = new AtomicReference<>();
        CountDownLatch receipt = new CountDownLatch(1);
        NtfDelivery.Checkpoint checkpoint = new NtfDelivery.Checkpoint() {
            public String read() { return saved.get(); }
            public void write(String value) throws IOException {
                if (value.contains("synthetic001") && failFirstWrite.getAndSet(false))
                    throw new IOException("synthetic write failure");
                saved.set(value);
            }
        };
        try (NtfDelivery delivery = new NtfDelivery(baseUrl, TOPIC, checkpoint, m -> {
            assertTrue(saved.get().contains("synthetic001"));
            receipt.countDown();
        }, () -> {}, new long[]{20})) {
            delivery.start();
            assertTrue(receipt.await(5, TimeUnit.SECONDS));
            assertTrue(queries.size() >= 2);
            var observations = new HashMap<String, Object>();
            delivery.addDiagnostics(observations);
            assertTrue((Long) observations.get("lastReceipt") > 0);
            assertTrue((Long) observations.get("lastConnection") > 0);
            assertTrue(List.of("checkpoint", "stream", "streamEnded").contains(observations.get("lastError")));
            assertFalse(observations.toString().contains("synthetic"));
        }
        List<String> observed = List.copyOf(queries);
        assertEquals("since=none", observed.get(0));
        assertTrue(observed.get(1).matches("since=[1-9][0-9]{9}"));
        for (String query : observed.subList(2, observed.size())) {
            assertEquals("since=synthetic001", query);
        }
    }

    @Test
    public void networkChangeCancelsBlockedStreamAndResumesFromLastEvent() throws Exception {
        CountDownLatch first = new CountDownLatch(1);
        CountDownLatch resume = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        List<String> queries = new java.util.concurrent.CopyOnWriteArrayList<>();
        server.createContext("/", exchange -> {
            String query = exchange.getRequestURI().getQuery();
            queries.add(query);
            exchange.sendResponseHeaders(200, 0);
            try (OutputStream response = exchange.getResponseBody()) {
                response.write((MESSAGE + "\n").getBytes(StandardCharsets.UTF_8));
                response.flush();
                if (query.equals("since=none")) {
                    try {
                        release.await(10, TimeUnit.SECONDS);
                        // If the old connection is still open, a late event must
                        // not be posted by the cancelled generation.
                        response.write((MESSAGE.replace("synthetic001", "synthetic003") + "\n")
                            .getBytes(StandardCharsets.UTF_8));
                    } catch (InterruptedException ignored) {}
                } else {
                    response.write((MESSAGE.replace("synthetic001", "synthetic002") + "\n")
                        .getBytes(StandardCharsets.UTF_8));
                }
            }
        });
        AtomicReference<String> saved = new AtomicReference<>();
        NtfDelivery.Checkpoint checkpoint = new NtfDelivery.Checkpoint() {
            public String read() { return saved.get(); }
            public void write(String value) { saved.set(value); }
        };
        List<String> seen = new java.util.concurrent.CopyOnWriteArrayList<>();
        try (NtfDelivery delivery = new NtfDelivery(baseUrl, TOPIC, checkpoint, m -> {
            seen.add(m.id);
            if (m.id.equals("synthetic001")) first.countDown();
            if (m.id.equals("synthetic002")) resume.countDown();
        }, () -> {}, new long[]{5000})) {
            delivery.start();
            assertTrue(first.await(5, TimeUnit.SECONDS));
            delivery.reconnect();
            // The platform may not interrupt a blocking read in disconnect().
            // Release the fake socket, but require no late old-stream delivery
            // and immediate retry (rather than the configured long backoff).
            release.countDown();
            assertTrue(resume.await(3, TimeUnit.SECONDS));
            assertEquals(List.of("since=none", "since=synthetic001"), queries);
            assertEquals(List.of("synthetic001", "synthetic002"), seen);
        } finally {
            release.countDown();
        }
    }

    @Test
    public void recoversCacheAfterDisconnectBeforeFirstMessage() throws Exception {
        List<String> queries = new java.util.concurrent.CopyOnWriteArrayList<>();
        server.createContext("/", exchange -> {
            String query = exchange.getRequestURI().getQuery();
            queries.add(query);
            exchange.sendResponseHeaders(200, 0);
            try (OutputStream response = exchange.getResponseBody()) {
                // Initial connection establishes a watermark, but has no message.
                // Fake ntfy replays cached publication only for a valid since query.
                if (query.matches("since=[1-9][0-9]{9}")) {
                    response.write((MESSAGE + "\n").getBytes(StandardCharsets.UTF_8));
                }
            }
        });
        AtomicReference<String> saved = new AtomicReference<>();
        NtfDelivery.Checkpoint checkpoint = new NtfDelivery.Checkpoint() {
            public String read() { return saved.get(); }
            public void write(String value) { saved.set(value); }
        };
        CountDownLatch receipt = new CountDownLatch(1);
        try (NtfDelivery delivery = new NtfDelivery(baseUrl, TOPIC, checkpoint, m -> {
            receipt.countDown();
        }, () -> {}, new long[]{20})) {
            delivery.start();
            assertTrue(receipt.await(5, TimeUnit.SECONDS));
        }
        assertEquals("since=none", queries.get(0));
        assertTrue(queries.get(1).matches("since=[1-9][0-9]{9}"));
    }

    @Test
    public void cancellationDoesNotWaitForStalledCheckpointAndLogoutDrainsIt() throws Exception {
        CountDownLatch writing = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        AtomicReference<String> saved = new AtomicReference<>();
        AtomicInteger posted = new AtomicInteger();
        server.createContext("/", exchange -> {
            exchange.sendResponseHeaders(200, 0);
            try (OutputStream response = exchange.getResponseBody()) {
                response.write((MESSAGE + "\n").getBytes(StandardCharsets.UTF_8));
            }
        });
        NtfDelivery.Checkpoint checkpoint = new NtfDelivery.Checkpoint() {
            public String read() { return saved.get(); }
            public void write(String value) throws Exception {
                if (value.contains("synthetic001")) {
                    writing.countDown();
                    if (!release.await(5, TimeUnit.SECONDS)) throw new IOException("test timeout");
                }
                saved.set(value);
            }
        };
        NtfDelivery delivery = new NtfDelivery(baseUrl, TOPIC, checkpoint,
            m -> posted.incrementAndGet(), () -> {}, new long[]{20});
        var executor = java.util.concurrent.Executors.newSingleThreadExecutor();
        try {
            delivery.start();
            assertTrue(writing.await(5, TimeUnit.SECONDS));
            executor.submit(delivery::cancel).get(1, TimeUnit.SECONDS);
            var draining = executor.submit(delivery::close);
            assertFalse(draining.isDone());
            release.countDown();
            draining.get(5, TimeUnit.SECONDS);
            assertEquals(0, posted.get());
        } finally {
            release.countDown();
            delivery.close();
            executor.shutdownNow();
        }
    }

    @Test
    public void preservesPriorityAndDefaultsMissingOrInvalidPriority() throws Exception {
        server.createContext("/", exchange -> {
            exchange.sendResponseHeaders(200, 0);
            try (OutputStream response = exchange.getResponseBody()) {
                for (String priority : List.of("1", "2", "3", "4", "5", "99", "2.5", "\"5\"")) {
                    response.write((MESSAGE.replace(":5}", ":" + priority + "}") + "\n")
                        .getBytes(StandardCharsets.UTF_8));
                }
                response.write((MESSAGE.replace(",\"priority\":5", "").replace(",\"title\":\"Test channel\"", "")
                    + "\n").getBytes(StandardCharsets.UTF_8));
            }
        });
        List<NtfStream.Message> messages = new ArrayList<>();
        try (NtfStream stream = new NtfStream(baseUrl, TOPIC)) {
            stream.receive(messages::add);
        }
        assertEquals(List.of(1, 2, 3, 4, 5, 3, 3, 3, 3),
            messages.stream().map(m -> m.priority).toList());
        assertEquals("", messages.get(8).title);
    }

    @Test
    public void redirectsDoNotTransmitTopicToAnotherEndpoint() throws Exception {
        AtomicInteger redirected = new AtomicInteger();
        server.createContext("/synthetic_topic/json", exchange -> {
            exchange.responseHeader("Location", baseUrl + "/redirected");
            exchange.sendResponseHeaders(302, -1);
            exchange.close();
        });
        server.createContext("/redirected", exchange -> {
            redirected.incrementAndGet();
            exchange.sendResponseHeaders(200, -1);
            exchange.close();
        });
        try (NtfStream stream = new NtfStream(baseUrl, TOPIC)) {
            IOException failure = assertThrows(IOException.class, () -> stream.receive(m -> fail()));
            assertFalse(failure.toString().contains(TOPIC));
        }
        assertEquals(0, redirected.get());
    }

    @Test
    public void rejectsUnsafeEndpointsAndTopicsWithoutDisclosingInputs() {
        for (String url : List.of("http://localhost", "https://user:pass@localhost",
                "https://localhost/?secret=synthetic_topic", "https://localhost/#fragment",
                "https://localhost/foo/../bar", "https://localhost/%2e%2e",
                "https://localhost:65536", "https://localhost:0")) {
            IllegalArgumentException e = assertThrows(IllegalArgumentException.class,
                () -> new NtfStream(url, TOPIC));
            assertEquals("Invalid ntfy subscription", e.getMessage());
        }
        for (String topic : List.of("", "../other", "foo,bar", "foo?bar", "foo/bar")) {
            assertThrows(IllegalArgumentException.class, () -> new NtfStream(baseUrl, topic));
        }
    }

    @Test
    public void tlsHostnameFailureAndHttpRejectionAreSanitized() {
        try (NtfStream stream = new NtfStream(baseUrl.replace("localhost", "127.0.0.1"), TOPIC)) {
            IOException failure = assertThrows(IOException.class, () -> stream.receive(m -> fail()));
            assertFalse(failure.toString().contains(TOPIC));
        }
        server.createContext("/", exchange -> {
            exchange.sendResponseHeaders(403, -1);
            exchange.close();
        });
        try (NtfStream stream = new NtfStream(baseUrl, TOPIC)) {
            IOException failure = assertThrows(IOException.class, () -> stream.receive(m -> fail()));
            assertFalse(failure.toString().contains(TOPIC));
        }
    }

    @Test
    public void closingSubscriptionStopsDelivery() throws Exception {
        server.createContext("/", exchange -> {
            exchange.sendResponseHeaders(200, 0);
            try (OutputStream response = exchange.getResponseBody()) {
                response.write((MESSAGE + "\n" + MESSAGE + "\n").getBytes(StandardCharsets.UTF_8));
            }
        });
        List<NtfStream.Message> messages = new ArrayList<>();
        try (NtfStream stream = new NtfStream(baseUrl, TOPIC)) {
            stream.receive(message -> {
                messages.add(message);
                stream.close();
            });
        }
        assertEquals(1, messages.size());
    }

    @Test
    public void deliversWhileServerKeepsStreamOpen() throws Exception {
        CountDownLatch delivered = new CountDownLatch(1);
        AtomicBoolean receivedBeforeEof = new AtomicBoolean();
        server.createContext("/", exchange -> {
            exchange.sendResponseHeaders(200, 0);
            try (OutputStream response = exchange.getResponseBody()) {
                response.write((MESSAGE + "\n").getBytes(StandardCharsets.UTF_8));
                response.flush();
                try {
                    receivedBeforeEof.set(delivered.await(5, TimeUnit.SECONDS));
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                }
            }
        });
        try (NtfStream stream = new NtfStream(baseUrl, TOPIC)) {
            stream.receive(message -> delivered.countDown());
        }
        assertTrue("A live push must not wait for EOF", receivedBeforeEof.get());
    }

    @Test
    public void closedBeforeReceiveDoesNotConnect() throws Exception {
        AtomicInteger requests = new AtomicInteger();
        server.createContext("/", exchange -> {
            requests.incrementAndGet();
            exchange.sendResponseHeaders(200, -1);
            exchange.close();
        });
        NtfStream stream = new NtfStream(baseUrl, TOPIC);
        stream.close();
        stream.receive(message -> fail("Closed subscription delivered a message"));
        assertEquals(0, requests.get());
    }

}
