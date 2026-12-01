package com.nexaflow.worker;

import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;

/**
 * Runs every evaluation in a separate, warm child JVM (the executor). The supervisor kills the executor
 * and its descendants when an evaluation exceeds its wall-clock budget, crashes, or when the mode or the
 * seed changes, then starts a fresh one.
 */
final class ExecutorClient implements AutoCloseable {
    private static final String EOF = "\u0000EOF";
    private static final long READY_TIMEOUT_MS = 45_000;

    enum Kind { OK, USER_ERROR, TIMEOUT, CRASH }

    record Outcome(Kind kind, Map<String, Object> result, String error) {}

    private final List<String> command;
    private final Map<String, String> environment;
    private Process process;
    private BufferedWriter writer;
    private BlockingQueue<String> lines;
    private boolean ready;
    private long sequence;
    private int restarts;

    ExecutorClient(String classpath, String labModule, Map<String, String> baseEnvironment) {
        String java = Path.of(System.getProperty("java.home"), "bin", "java").toString();
        command = new ArrayList<>(List.of(java,
                "-Xmx128m", "-XX:MaxMetaspaceSize=96m", "-Xss512k", "-XX:+UseSerialGC", "-XX:-UsePerfData",
                "-XX:TieredStopAtLevel=1", "-XX:ReservedCodeCacheSize=32m", "-Xshare:auto",
                "-Dorg.freemarker.loggerLibrary=none", "-Djava.io.tmpdir=/tmp",
                "-cp", classpath, "com.nexaflow.worker.ExecutorMain"));
        environment = new LinkedHashMap<>(baseEnvironment);
        // The executor needs no credentials: keep the service and control keys out of its environment.
        environment.remove("SERVICE_KEY");
        environment.remove("WORKER_CONTROL_KEY");
        environment.put("LAB_MODULE", labModule);
    }

    synchronized int restarts() {
        return restarts;
    }

    /** Start the executor now so it is warm before the first request. */
    synchronized void start() {
        if (process == null || !process.isAlive()) {
            spawn();
        }
    }

    synchronized Outcome call(String operation, String mode, Map<String, Object> params, long budgetMs) {
        if (process == null || !process.isAlive()) {
            spawn();
        }
        if (!awaitReady()) {
            kill();
            restarts++;
            spawn();
            return new Outcome(Kind.CRASH, null, "executor unavailable");
        }
        long id = ++sequence;
        Map<String, Object> request = new LinkedHashMap<>();
        request.put("id", id);
        request.put("op", operation);
        request.put("mode", mode);
        request.put("params", params);
        try {
            writer.write(Json.write(request));
            writer.write('\n');
            writer.flush();
        } catch (IOException e) {
            kill();
            restarts++;
            spawn();
            return new Outcome(Kind.CRASH, null, "executor unavailable");
        }
        String line;
        try {
            line = lines.poll(budgetMs, TimeUnit.MILLISECONDS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            line = null;
        }
        if (line == null) {
            kill();
            restarts++;
            spawn();
            return new Outcome(Kind.TIMEOUT, null, "timeout");
        }
        if (EOF.equals(line)) {
            kill();
            restarts++;
            spawn();
            return new Outcome(Kind.CRASH, null, "executor exited");
        }
        Map<String, Object> response;
        try {
            response = Json.parseObject(line);
        } catch (IllegalArgumentException e) {
            kill();
            restarts++;
            spawn();
            return new Outcome(Kind.CRASH, null, "invalid executor response");
        }
        if (Boolean.TRUE.equals(response.get("ok"))) {
            Object result = response.get("result");
            @SuppressWarnings("unchecked")
            Map<String, Object> map = result instanceof Map<?, ?> m ? (Map<String, Object>) m : new LinkedHashMap<>();
            return new Outcome(Kind.OK, map, null);
        }
        if ("user".equals(response.get("kind"))) {
            return new Outcome(Kind.USER_ERROR, null, String.valueOf(response.get("error")));
        }
        return new Outcome(Kind.CRASH, null, String.valueOf(response.get("error")));
    }

    /** Replace the executor with a fresh process (mode switch, reset). */
    synchronized void respawn() {
        kill();
        spawn();
    }

    @Override
    public synchronized void close() {
        kill();
    }

    private void spawn() {
        ProcessBuilder builder = new ProcessBuilder(command);
        builder.environment().clear();
        builder.environment().putAll(environment);
        builder.redirectError(ProcessBuilder.Redirect.INHERIT);
        try {
            process = builder.start();
        } catch (IOException e) {
            throw new IllegalStateException("cannot start the executor", e);
        }
        writer = new BufferedWriter(new OutputStreamWriter(process.getOutputStream(), StandardCharsets.UTF_8));
        BlockingQueue<String> queue = new LinkedBlockingQueue<>();
        lines = queue;
        ready = false;
        Process p = process;
        Thread reader = new Thread(() -> {
            try (BufferedReader in = new BufferedReader(new InputStreamReader(p.getInputStream(), StandardCharsets.UTF_8))) {
                String l;
                while ((l = in.readLine()) != null) {
                    queue.offer(l);
                }
            } catch (IOException ignored) {
                // process gone
            }
            queue.offer(EOF);
        }, "executor-reader");
        reader.setDaemon(true);
        reader.start();
    }

    private boolean awaitReady() {
        if (ready) {
            return true;
        }
        try {
            String first = lines.poll(READY_TIMEOUT_MS, TimeUnit.MILLISECONDS);
            ready = first != null && first.contains("\"ready\"");
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            ready = false;
        }
        return ready;
    }

    private void kill() {
        if (process == null) {
            return;
        }
        Process p = process;
        process = null;
        ready = false;
        p.toHandle().descendants().forEach(ProcessHandle::destroyForcibly);
        p.destroyForcibly();
        try {
            p.waitFor(5, TimeUnit.SECONDS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
        try {
            writer.close();
        } catch (IOException ignored) {
            // already closed
        }
    }
}
