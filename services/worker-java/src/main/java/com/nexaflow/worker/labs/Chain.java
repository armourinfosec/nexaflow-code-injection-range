package com.nexaflow.worker.labs;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.channels.FileChannel;
import java.nio.channels.FileLock;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.UnaryOperator;

/**
 * Per-reset credentials and stored records for the services that issue their own secrets.
 *
 * <p>Some NexaFlow services hold credentials of their own (a countersign key, a service account password). They are
 * derived from the worker's node token, so they change at every reset and nobody can work them out from outside:
 * HMAC-SHA256(node token, label), shown as hex. Knowing one never reveals the node token or another credential.
 * Records a service keeps between requests (uploaded layouts) live in the worker's state directory, which is wiped
 * at every reset.
 */
public final class Chain {
    /** System property that points the helpers at another state directory (tests). */
    public static final String STATE_DIR_PROPERTY = "nexaflow.worker.stateDir";
    private static final ObjectMapper MAPPER = new ObjectMapper();
    private static final TypeReference<List<Map<String, Object>>> RECORDS = new TypeReference<>() {};
    private static final SecureRandom RANDOM = new SecureRandom();

    private Chain() {}

    static Path stateDir() {
        String override = System.getProperty(STATE_DIR_PROPERTY);
        if (override != null && !override.isBlank()) {
            return Path.of(override);
        }
        String env = System.getenv("WORKER_STATE_DIR");
        return Path.of(env == null || env.isBlank() ? "/srv/worker" : env);
    }

    static String nodeToken() {
        try {
            return Files.readString(stateDir().resolve("secrets").resolve("node-token"), StandardCharsets.US_ASCII).strip();
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }

    private static String hmac(byte[] key, String message) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(key, "HmacSHA256"));
            return HexFormat.of().formatHex(mac.doFinal(message.getBytes(StandardCharsets.UTF_8)));
        } catch (GeneralSecurityException e) {
            throw new IllegalStateException(e);
        }
    }

    /** A credential of this service for the current reset (hex, {@code length} characters). */
    static String derive(String label, int length) {
        return hmac(nodeToken().getBytes(StandardCharsets.US_ASCII), label).substring(0, length);
    }

    /** Constant-time comparison of a presented credential with the expected one. */
    static boolean same(Object supplied, String expected) {
        if (!(supplied instanceof String s) || expected == null || expected.isEmpty()) {
            return false;
        }
        return MessageDigest.isEqual(s.strip().getBytes(StandardCharsets.UTF_8), expected.getBytes(StandardCharsets.UTF_8));
    }

    /** HMAC-SHA256 of a body, keyed with a credential of this service (lowercase hex). */
    static String sign(String key, String body) {
        return hmac(key.getBytes(StandardCharsets.UTF_8), body);
    }

    /** A small JSON list of records in the worker's state directory. */
    static final class RecordStore {
        private final Path path;
        private final String prefix;
        private final int limit;

        RecordStore(String name, String prefix) {
            this(name, prefix, 50);
        }

        RecordStore(String name, String prefix, int limit) {
            this.path = stateDir().resolve("records").resolve(name + ".json");
            this.prefix = prefix;
            this.limit = limit;
        }

        private List<Map<String, Object>> locked(UnaryOperator<List<Map<String, Object>>> change) {
            try {
                Files.createDirectories(path.getParent());
                Path lock = path.resolveSibling(path.getFileName() + ".lock");
                try (FileChannel channel = FileChannel.open(lock, StandardOpenOption.CREATE, StandardOpenOption.WRITE);
                     FileLock ignored = channel.lock()) {
                    List<Map<String, Object>> records = read();
                    List<Map<String, Object>> next = change.apply(new ArrayList<>(records));
                    if (next != null) {
                        Path tmp = path.resolveSibling(path.getFileName() + ".tmp");
                        Files.writeString(tmp, MAPPER.writeValueAsString(next), StandardCharsets.UTF_8);
                        Files.move(tmp, path, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
                        return next;
                    }
                    return records;
                }
            } catch (IOException e) {
                throw new UncheckedIOException(e);
            }
        }

        private List<Map<String, Object>> read() {
            try {
                if (!Files.isRegularFile(path)) {
                    return new ArrayList<>();
                }
                List<Map<String, Object>> data = MAPPER.readValue(Files.readString(path, StandardCharsets.UTF_8), RECORDS);
                return data == null ? new ArrayList<>() : new ArrayList<>(data);
            } catch (IOException e) {
                return new ArrayList<>();
            }
        }

        List<Map<String, Object>> all() {
            return locked(records -> null);
        }

        Map<String, Object> get(String id) {
            return all().stream().filter(r -> id != null && id.equals(r.get("id"))).findFirst().orElse(null);
        }

        Map<String, Object> add(Map<String, Object> fields) {
            byte[] bytes = new byte[4];
            RANDOM.nextBytes(bytes);
            Map<String, Object> record = new LinkedHashMap<>();
            record.put("id", prefix + HexFormat.of().formatHex(bytes));
            record.putAll(fields);
            locked(records -> {
                records.add(record);
                return new ArrayList<>(records.subList(Math.max(0, records.size() - limit), records.size()));
            });
            return record;
        }
    }
}
