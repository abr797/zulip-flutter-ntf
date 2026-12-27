package com.zulip.flutter.ntf;

import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLServerSocket;
import javax.net.ssl.SSLSocket;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/** Test-only HTTPS GET fixture, using Java APIs available to Android JVM unit tests. */
final class LoopbackHttpsServer implements AutoCloseable {
    interface Handler { void handle(Exchange exchange) throws IOException; }
    private final SSLServerSocket server;
    private final ExecutorService pool = Executors.newCachedThreadPool();
    private final Future<?> acceptTask;
    private final Map<String, Handler> handlers = new ConcurrentHashMap<>();
    private final Set<SSLSocket> clients = ConcurrentHashMap.newKeySet();
    private final AtomicReference<AssertionError> failure = new AtomicReference<>();

    LoopbackHttpsServer(SSLContext tls) throws IOException {
        server = (SSLServerSocket) tls.getServerSocketFactory().createServerSocket();
        server.bind(new InetSocketAddress("127.0.0.1", 0));
        acceptTask = pool.submit(() -> {
            while (!server.isClosed()) {
                try {
                    SSLSocket socket = (SSLSocket) server.accept();
                    clients.add(socket);
                    try {
                        pool.submit(() -> serve(socket));
                    } catch (java.util.concurrent.RejectedExecutionException e) {
                        clients.remove(socket);
                        socket.close();
                        if (!server.isClosed()) failure.compareAndSet(null, new AssertionError("Loopback worker rejected"));
                    }
                } catch (IOException ignored) {
                    if (!server.isClosed()) failure.compareAndSet(null, new AssertionError("Loopback accept failed"));
                }
            }
        });
    }

    int port() { return server.getLocalPort(); }
    void createContext(String path, Handler handler) { handlers.put(path, handler); }

    private void serve(SSLSocket socket) {
        try (socket) {
            socket.setSoTimeout(10_000);
            BufferedReader reader = new BufferedReader(new InputStreamReader(socket.getInputStream(), StandardCharsets.US_ASCII));
            String line = reader.readLine();
            if (line == null) return;
            String[] request = line.split(" ", 3);
            if (request.length != 3 || !request[0].equals("GET")) throw new AssertionError("Unexpected test HTTP request");
            while ((line = reader.readLine()) != null && !line.isEmpty()) { /* GET headers */ }
            URI uri = URI.create(request[1]);
            Handler handler = handlers.getOrDefault(uri.getPath(), handlers.get("/"));
            if (handler == null) throw new AssertionError("Unexpected test HTTP path");
            handler.handle(new Exchange(socket, request[0], uri));
        } catch (IOException ignored) {
            // Client disconnects and rejected TLS handshakes are deliberate test cases.
        } catch (AssertionError e) {
            failure.compareAndSet(null, e);
        } catch (RuntimeException e) {
            failure.compareAndSet(null, new AssertionError("Unexpected test fixture exception", e));
        } finally {
            clients.remove(socket);
        }
    }

    @Override public void close() throws Exception {
        try {
            server.close();
            // No new clients can enter the set after the accept loop exits.
            acceptTask.get(5, TimeUnit.SECONDS);
            for (SSLSocket socket : clients) socket.close();
        } finally {
            pool.shutdownNow();
        }
        if (!pool.awaitTermination(10, TimeUnit.SECONDS)) throw new AssertionError("Loopback server did not stop");
        if (failure.get() != null) throw failure.get();
    }

    static final class Exchange {
        private final SSLSocket socket;
        private final String method;
        private final URI uri;
        private final Map<String, String> headers = new java.util.LinkedHashMap<>();

        Exchange(SSLSocket socket, String method, URI uri) {
            this.socket = socket;
            this.method = method;
            this.uri = uri;
        }
        String getRequestMethod() { return method; }
        URI getRequestURI() { return uri; }
        void responseHeader(String name, String value) { headers.put(name, value); }
        OutputStream getResponseBody() throws IOException { return socket.getOutputStream(); }
        void close() throws IOException { socket.close(); }

        void sendResponseHeaders(int code, int length) throws IOException {
            String reason = switch (code) {
                case 200 -> "OK";
                case 302 -> "Found";
                case 403 -> "Forbidden";
                default -> "Test";
            };
            // A close-delimited body lets tests observe a live stream before EOF.
            StringBuilder response = new StringBuilder("HTTP/1.1 ").append(code).append(' ').append(reason)
                .append("\r\nConnection: close\r\nDate: ")
                .append(DateTimeFormatter.RFC_1123_DATE_TIME.format(ZonedDateTime.now(java.time.ZoneOffset.UTC)))
                .append("\r\n");
            if (length < 0) response.append("Content-Length: 0\r\n");
            else if (length > 0) response.append("Content-Length: ").append(length).append("\r\n");
            headers.forEach((name, value) -> response.append(name).append(": ").append(value).append("\r\n"));
            OutputStream out = socket.getOutputStream();
            out.write(response.append("\r\n").toString().getBytes(StandardCharsets.US_ASCII));
            out.flush();
        }
    }
}
