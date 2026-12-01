package com.nexaflow.worker;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.Map;

/** Starts a real supervisor (with its executor child JVM) on a free port and talks HTTP to it. */
final class WorkerHarness implements AutoCloseable {
    static final String SERVICE_KEY = "it-service-key";
    static final String CONTROL_KEY = "it-control-key";

    final Path stateDir;
    final Supervisor supervisor;
    final int port;
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(5)).build();

    record Reply(int status, Map<String, Object> body, long elapsedMs) {
        @SuppressWarnings("unchecked")
        Map<String, Object> result() {
            return (Map<String, Object>) body.get("result");
        }
    }

    WorkerHarness(String module) throws IOException {
        stateDir = Files.createTempDirectory("worker-it-");
        supervisor = new Supervisor("it-" + module, module, stateDir, SERVICE_KEY, CONTROL_KEY, 0, System.getenv());
        port = supervisor.start();
    }

    Path tokenFile() {
        return stateDir.resolve("secrets").resolve("node-token");
    }

    Reply get(String path, String header, String key) throws Exception {
        HttpRequest.Builder b = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path))
                .timeout(Duration.ofSeconds(60)).GET();
        if (header != null) {
            b.header(header, key);
        }
        return send(b.build());
    }

    Reply post(String path, String header, String key, Object body) throws Exception {
        HttpRequest.Builder b = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path))
                .timeout(Duration.ofSeconds(60))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(Json.write(body)));
        if (header != null) {
            b.header(header, key);
        }
        return send(b.build());
    }

    Reply op(String operation, Map<String, Object> params) throws Exception {
        return post("/v1/ops/" + operation, "X-NexaFlow-Service-Key", SERVICE_KEY,
                Map.of("params", params, "context", Map.of("actor", "it", "request_ref", "IT-1", "trigger", "interactive")));
    }

    Reply control(String action, Object body) throws Exception {
        return body == null ? get("/v1/control/" + action, "X-Worker-Control-Key", CONTROL_KEY)
                : post("/v1/control/" + action, "X-Worker-Control-Key", CONTROL_KEY, body);
    }

    private Reply send(HttpRequest request) throws Exception {
        long t = System.nanoTime();
        HttpResponse<String> response = http.send(request, HttpResponse.BodyHandlers.ofString());
        long elapsed = (System.nanoTime() - t) / 1_000_000;
        return new Reply(response.statusCode(), Json.parseObject(response.body()), elapsed);
    }

    /** Fraction of a CPU this process may use according to cgroup v2 (1.0 when unlimited or unknown). */
    static double cpuShare() {
        try {
            String[] parts = Files.readString(Path.of("/sys/fs/cgroup/cpu.max")).trim().split("\\s+");
            if (parts.length == 2 && !parts[0].equals("max")) {
                return Double.parseDouble(parts[0]) / Double.parseDouble(parts[1]);
            }
        } catch (IOException | NumberFormatException e) {
            // unknown
        }
        return 1.0;
    }

    @Override
    public void close() {
        supervisor.stop();
    }
}
