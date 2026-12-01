package com.nexaflow.worker;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.attribute.PosixFilePermissions;
import java.security.SecureRandom;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Comparator;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.stream.Stream;

/** Mode, seed and counters of this worker, kept in WORKER_STATE_DIR (tmpfs in the container). */
final class WorkerState {
    private final Path dir;
    private final String labId;
    private final String worker;
    private String mode = "vulnerable";
    private boolean seeded;
    private Map<String, Object> values = new LinkedHashMap<>();
    private long operations;
    private String lastResetAt;

    WorkerState(Path dir, String labId, String worker) {
        this.dir = dir;
        this.labId = labId;
        this.worker = worker;
    }

    Path tokenFile() {
        return dir.resolve("secrets").resolve("node-token");
    }

    private Path stateFile() {
        return dir.resolve("state").resolve("state.json");
    }

    synchronized void loadOrInit() {
        try {
            if (Files.isRegularFile(stateFile()) && Files.isRegularFile(tokenFile())) {
                Map<String, Object> data = Json.parseObject(Files.readString(stateFile()));
                if (labId.equals(data.get("lab_id"))) {
                    mode = "secure".equals(data.get("mode")) ? "secure" : "vulnerable";
                    seeded = Boolean.TRUE.equals(data.get("seeded"));
                    Object v = data.get("values");
                    if (v instanceof Map<?, ?> m) {
                        values = new LinkedHashMap<>();
                        m.forEach((k, val) -> values.put(String.valueOf(k), val));
                    }
                    operations = data.get("operations") instanceof Number n ? n.longValue() : 0;
                    lastResetAt = data.get("last_reset_at") == null ? null : String.valueOf(data.get("last_reset_at"));
                    return;
                }
            }
        } catch (IOException | IllegalArgumentException e) {
            // fall through to a fresh state
        }
        wipeAndSeed(randomToken(), new LinkedHashMap<>(), false);
    }

    /** Wipe the state directory and write a new seed. The mode is kept. */
    synchronized void wipeAndSeed(String nodeToken, Map<String, Object> newValues, boolean fromValidator) {
        try {
            Files.createDirectories(dir);
            try (Stream<Path> children = Files.list(dir)) {
                for (Path child : children.toList()) {
                    deleteTree(child);
                }
            }
            Path secrets = dir.resolve("secrets");
            Files.createDirectories(secrets);
            setPermissions(secrets, "rwx------");
            Path token = tokenFile();
            Files.writeString(token, nodeToken, StandardCharsets.US_ASCII);
            setPermissions(token, "r--------");
            Files.createDirectories(dir.resolve("state"));
            Files.createDirectories(dir.resolve("work"));
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
        values = new LinkedHashMap<>(newValues);
        seeded = fromValidator;
        operations = 0;
        lastResetAt = Instant.now().truncatedTo(ChronoUnit.SECONDS).toString();
        save();
    }

    synchronized void setMode(String newMode) {
        mode = newMode;
        save();
    }

    synchronized String mode() {
        return mode;
    }

    synchronized void countOperation() {
        operations++;
        save();
    }

    synchronized Map<String, Object> status(int executorRestarts) {
        Map<String, Object> s = new LinkedHashMap<>();
        s.put("lab_id", labId);
        s.put("worker", worker);
        s.put("mode", mode);
        s.put("seeded", seeded);
        s.put("last_reset_at", lastResetAt);
        s.put("operations", operations);
        s.put("executor", Map.of("restarts", executorRestarts));
        return s;
    }

    private void save() {
        Map<String, Object> data = new LinkedHashMap<>();
        data.put("lab_id", labId);
        data.put("worker", worker);
        data.put("mode", mode);
        data.put("seeded", seeded);
        data.put("values", values);
        data.put("operations", operations);
        data.put("last_reset_at", lastResetAt);
        try {
            Files.createDirectories(stateFile().getParent());
            Path tmp = stateFile().resolveSibling("state.json.tmp");
            Files.writeString(tmp, Json.write(data), StandardCharsets.UTF_8);
            Files.move(tmp, stateFile(), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }

    static String randomToken() {
        byte[] bytes = new byte[16];
        new SecureRandom().nextBytes(bytes);
        return HexFormat.of().formatHex(bytes);
    }

    private static void deleteTree(Path root) throws IOException {
        if (!Files.exists(root, java.nio.file.LinkOption.NOFOLLOW_LINKS)) {
            return;
        }
        if (Files.isDirectory(root, java.nio.file.LinkOption.NOFOLLOW_LINKS)) {
            try (Stream<Path> walk = Files.walk(root)) {
                for (Path p : walk.sorted(Comparator.reverseOrder()).toList()) {
                    if (Files.isDirectory(p, java.nio.file.LinkOption.NOFOLLOW_LINKS)) {
                        setPermissions(p, "rwx------");
                    }
                    Files.deleteIfExists(p);
                }
            }
        } else {
            Files.deleteIfExists(root);
        }
    }

    private static void setPermissions(Path p, String perms) {
        try {
            Files.setPosixFilePermissions(p, PosixFilePermissions.fromString(perms));
        } catch (IOException | UnsupportedOperationException e) {
            // best effort
        }
    }
}
