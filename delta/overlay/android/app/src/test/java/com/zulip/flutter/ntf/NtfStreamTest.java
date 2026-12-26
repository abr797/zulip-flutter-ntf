package com.zulip.flutter.ntf;

import com.sun.net.httpserver.HttpsConfigurator;
import com.sun.net.httpserver.HttpsServer;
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
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyStore;
import java.util.ArrayList;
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
        "{\"event\":\"message\",\"id\":\"m1\",\"topic\":\"synthetic_topic\","
        + "\"title\":\"Test channel\",\"message\":\"Hello, мир\",\"priority\":5}";
    private static SSLContext serverTls;
    private static SSLSocketFactory defaultFactory;
    private HttpsServer server;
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
        server = HttpsServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.setHttpsConfigurator(new HttpsConfigurator(serverTls));
        server.start();
        baseUrl = "https://localhost:" + server.getAddress().getPort();
    }

    @After
    public void stopServer() {
        server.stop(0);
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
        assertEquals("m1", message.id);
        assertEquals("Test channel", message.title);
        assertEquals("Hello, мир", message.body);
        assertEquals(5, message.priority);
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
        assertEquals("m1", messages.get(0).id);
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
            exchange.getResponseHeaders().set("Location", baseUrl + "/redirected");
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
