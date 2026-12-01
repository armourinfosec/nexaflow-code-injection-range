package com.nexaflow.worker;

import com.nexaflow.worker.labs.Lab;
import com.nexaflow.worker.labs.Labs;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.URISyntaxException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.regex.Pattern;

/**
 * HTTP front of a NexaFlow worker (port 8700, lab network only).
 *
 * <pre>
 *   GET  /healthz
 *   POST /v1/ops/&lt;operation&gt;   X-NexaFlow-Service-Key   business operations (web, jobs)
 *   GET  /v1/control/status      X-Worker-Control-Key     state for the validator
 *   POST /v1/control/reset       X-Worker-Control-Key     {"seed": {"node_token", "values"}}
 *   POST /v1/control/mode        X-Worker-Control-Key     {"mode": "vulnerable" | "secure"}
 *   GET  /v1/control/info        X-Worker-Control-Key     isolation self-report
 * </pre>
 *
 * The supervisor never evaluates anything itself: every operation runs in the executor child JVM.
 */
public final class Supervisor {
    private static final int MAX_BODY = 512 * 1024;
    private static final Pattern TOKEN = Pattern.compile("[0-9a-fA-F]{16,64}");

    private final String worker;
    private final Lab lab;
    private final WorkerState state;
    private final ExecutorClient executor;
    private final byte[] serviceKey;
    private final byte[] controlKey;
    private final int port;
    private HttpServer server;
    private ExecutorService pool;

    public Supervisor(String worker, String labModule, Path stateDir, String serviceKey, String controlKey,
                      int port, Map<String, String> environment) {
        this.worker = worker;
        this.lab = Labs.create(labModule);   // metadata only (lab id, operations, budgets)
        this.state = new WorkerState(stateDir, lab.labId(), worker);
        this.serviceKey = bytes(serviceKey);
        this.controlKey = bytes(controlKey);
        this.port = port;
        Map<String, String> env = new LinkedHashMap<>(environment);
        env.put("WORKER_STATE_DIR", stateDir.toString());
        this.executor = new ExecutorClient(classpath(), labModule, env);
    }

    public static void main(String[] args) throws IOException {
        String module = System.getenv("LAB_MODULE");
        if (module == null || module.isBlank()) {
            System.err.println("LAB_MODULE is not set");
            System.exit(2);
        }
        String name = envOr("WORKER_NAME", "render-worker");
        Path dir = Path.of(envOr("WORKER_STATE_DIR", "/srv/worker"));
        int port = Integer.parseInt(envOr("WORKER_PORT", "8700"));
        Supervisor supervisor = new Supervisor(name, module, dir, System.getenv("SERVICE_KEY"),
                System.getenv("WORKER_CONTROL_KEY"), port, System.getenv());
        supervisor.start();
        System.err.println("worker " + name + " (" + supervisor.lab.labId() + ") listening on " + supervisor.port());
    }

    /** Start listening; returns the bound port (useful with port 0 in tests). */
    public int start() throws IOException {
        state.loadOrInit();
        executor.start();
        server = HttpServer.create(new InetSocketAddress(port), 64);
        pool = Executors.newFixedThreadPool(8);
        server.setExecutor(pool);
        server.createContext("/", this::handle);
        server.start();
        return port();
    }

    public int port() {
        return server.getAddress().getPort();
    }

    public void stop() {
        if (server != null) {
            server.stop(0);
        }
        if (pool != null) {
            pool.shutdownNow();
        }
        executor.close();
    }

    // ------------------------------------------------------------------ routing
    private void handle(HttpExchange ex) throws IOException {
        try {
            String path = ex.getRequestURI().getPath();
            String method = ex.getRequestMethod();
            if (path.equals("/healthz") && method.equals("GET")) {
                Map<String, Object> body = new LinkedHashMap<>();
                body.put("ok", true);
                body.put("worker", worker);
                body.put("lab_id", lab.labId());
                send(ex, 200, body);
            } else if (path.startsWith("/v1/ops/") && method.equals("POST")) {
                operation(ex, path.substring("/v1/ops/".length()));
            } else if (path.startsWith("/v1/control/")) {
                control(ex, path.substring("/v1/control/".length()), method);
            } else {
                send(ex, 404, error("Not found."));
            }
        } catch (RuntimeException e) {
            System.err.println("supervisor: " + e);
            send(ex, 500, error("The service could not complete the request."));
        } finally {
            ex.close();
        }
    }

    private void operation(HttpExchange ex, String operation) throws IOException {
        if (!authorised(ex, "X-NexaFlow-Service-Key", serviceKey)) {
            send(ex, 401, error("Unauthorized."));
            return;
        }
        Long budget = lab.budgets().get(operation);
        if (budget == null) {
            send(ex, 404, error("Unknown operation."));
            return;
        }
        Map<String, Object> request;
        try {
            request = readJson(ex);
        } catch (IllegalArgumentException e) {
            send(ex, 400, error("The request could not be processed."));
            return;
        } catch (BodyTooLarge e) {
            send(ex, 413, error("The request is too large."));
            return;
        }
        @SuppressWarnings("unchecked")
        Map<String, Object> params = request.get("params") instanceof Map<?, ?> m
                ? (Map<String, Object>) m : new LinkedHashMap<>();
        String mode;
        ExecutorClient.Outcome outcome;
        long elapsed;
        synchronized (executor) {   // one evaluation at a time; mode switches and resets wait for it
            mode = state.mode();
            long started = System.nanoTime();
            outcome = executor.call(operation, mode, params, budget);
            elapsed = (System.nanoTime() - started) / 1_000_000;
        }
        state.countOperation();
        Map<String, Object> body = new LinkedHashMap<>();
        switch (outcome.kind()) {
            case OK -> {
                body.put("ok", true);
                body.put("mode", mode);
                body.put("result", outcome.result());
                body.put("elapsed_ms", elapsed);
                send(ex, 200, body);
            }
            case USER_ERROR -> {
                body.put("ok", false);
                body.put("mode", mode);
                body.put("error", outcome.error());
                body.put("elapsed_ms", elapsed);
                send(ex, 422, body);
            }
            case TIMEOUT -> {
                body.put("ok", false);
                body.put("mode", mode);
                body.put("error", "The request took too long to process.");
                body.put("timeout", true);
                body.put("elapsed_ms", elapsed);
                send(ex, 504, body);
            }
            default -> {
                body.put("ok", false);
                body.put("mode", mode);
                body.put("error", "The service could not complete the request.");
                body.put("elapsed_ms", elapsed);
                send(ex, 500, body);
            }
        }
    }

    private void control(HttpExchange ex, String action, String method) throws IOException {
        if (!authorised(ex, "X-Worker-Control-Key", controlKey)) {
            send(ex, 401, error("Unauthorized."));
            return;
        }
        switch (action) {
            case "status" -> {
                if (!method.equals("GET")) {
                    send(ex, 405, error("Method not allowed."));
                    return;
                }
                send(ex, 200, state.status(executor.restarts()));
            }
            case "info" -> {
                if (!method.equals("GET")) {
                    send(ex, 405, error("Method not allowed."));
                    return;
                }
                send(ex, 200, IsolationInfo.collect(worker));
            }
            case "reset" -> {
                if (!method.equals("POST")) {
                    send(ex, 405, error("Method not allowed."));
                    return;
                }
                Map<String, Object> body = readControlBody(ex);
                if (body == null) {
                    return;
                }
                Object seed = body.get("seed");
                Map<?, ?> seedMap = seed instanceof Map<?, ?> m ? m : Map.of();
                String token = seedMap.get("node_token") == null ? WorkerState.randomToken()
                        : String.valueOf(seedMap.get("node_token"));
                if (!TOKEN.matcher(token).matches()) {
                    send(ex, 400, error("node_token must be 16-64 hexadecimal characters."));
                    return;
                }
                Map<String, Object> values = new LinkedHashMap<>();
                if (seedMap.get("values") instanceof Map<?, ?> v) {
                    v.forEach((k, val) -> values.put(String.valueOf(k), val));
                }
                synchronized (executor) {
                    state.wipeAndSeed(token.toLowerCase(), values, seed instanceof Map);
                    executor.respawn();
                }
                send(ex, 200, state.status(executor.restarts()));
            }
            case "mode" -> {
                if (!method.equals("POST")) {
                    send(ex, 405, error("Method not allowed."));
                    return;
                }
                Map<String, Object> body = readControlBody(ex);
                if (body == null) {
                    return;
                }
                Object mode = body.get("mode");
                if (!"vulnerable".equals(mode) && !"secure".equals(mode)) {
                    send(ex, 400, error("Mode must be 'vulnerable' or 'secure'."));
                    return;
                }
                synchronized (executor) {
                    state.setMode((String) mode);
                    executor.respawn();
                }
                send(ex, 200, state.status(executor.restarts()));
            }
            default -> send(ex, 404, error("Not found."));
        }
    }

    private Map<String, Object> readControlBody(HttpExchange ex) throws IOException {
        try {
            return readJson(ex);
        } catch (IllegalArgumentException | BodyTooLarge e) {
            send(ex, 400, error("The request could not be processed."));
            return null;
        }
    }

    // ------------------------------------------------------------------ helpers
    private static final class BodyTooLarge extends Exception {}

    private static Map<String, Object> readJson(HttpExchange ex) throws IOException, BodyTooLarge {
        try (InputStream in = ex.getRequestBody()) {
            byte[] data = in.readNBytes(MAX_BODY + 1);
            if (data.length > MAX_BODY) {
                throw new BodyTooLarge();
            }
            return Json.parseObject(new String(data, StandardCharsets.UTF_8));
        }
    }

    private static boolean authorised(HttpExchange ex, String header, byte[] expected) {
        String supplied = ex.getRequestHeaders().getFirst(header);
        return expected.length > 0 && supplied != null && MessageDigest.isEqual(expected, bytes(supplied));
    }

    private static Map<String, Object> error(String message) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("ok", false);
        body.put("error", message);
        return body;
    }

    private static void send(HttpExchange ex, int status, Map<String, Object> body) throws IOException {
        byte[] data = Json.write(body).getBytes(StandardCharsets.UTF_8);
        ex.getResponseHeaders().set("Content-Type", "application/json; charset=utf-8");
        ex.getResponseHeaders().set("Cache-Control", "no-store");
        ex.sendResponseHeaders(status, data.length);
        try (OutputStream out = ex.getResponseBody()) {
            out.write(data);
        }
    }

    private static byte[] bytes(String s) {
        return s == null ? new byte[0] : s.getBytes(StandardCharsets.UTF_8);
    }

    private static String envOr(String name, String fallback) {
        String v = System.getenv(name);
        return v == null || v.isBlank() ? fallback : v;
    }

    /** Classpath for the executor: WORKER_CLASSPATH, else the jar (or directory) this class was loaded from. */
    private static String classpath() {
        String override = System.getenv("WORKER_CLASSPATH");
        if (override != null && !override.isBlank()) {
            return override;
        }
        try {
            return Path.of(Supervisor.class.getProtectionDomain().getCodeSource().getLocation().toURI()).toString();
        } catch (URISyntaxException e) {
            throw new IllegalStateException(e);
        }
    }
}
