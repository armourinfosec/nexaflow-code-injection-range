package com.nexaflow.worker.labs;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/** Per-reset credentials (the same derivation as the Python, PHP and Node workers) and the record store. */
class ChainTest {
    static final String TOKEN = "0123456789abcdef0123456789abcdef";

    @TempDir
    Path dir;

    /** Point the helpers at a state directory with a node token; returns the directory. */
    static Path useStateDir(Path dir, String token) throws Exception {
        Files.createDirectories(dir.resolve("secrets"));
        Files.writeString(dir.resolve("secrets").resolve("node-token"), token + "\n");
        System.setProperty(Chain.STATE_DIR_PROPERTY, dir.toString());
        return dir;
    }

    @BeforeEach
    void seed() throws Exception {
        useStateDir(dir, TOKEN);
    }

    @AfterEach
    void clear() {
        System.clearProperty(Chain.STATE_DIR_PROPERTY);
    }

    @Test
    void derivedCredentialsMatchTheOtherWorkers() {
        // python: hmac.new(TOKEN.encode(), b"countersign-key", hashlib.sha256).hexdigest()[:24]
        assertEquals("a400a64c3d326e520e4b213d", Chain.derive("countersign-key", 24));
        assertEquals("2f24de5100eee9baf333", Chain.derive("bridge-password", 20));
        assertEquals(TOKEN, Chain.nodeToken());
    }

    @Test
    void signAndCompare() {
        assertEquals("e26cb2797a784cc15cd26fbe0e2b8c70beb2cb81171f042cf1d63aaf062d6813", Chain.sign("k3y", "<p>body</p>"));
        assertTrue(Chain.same(" abc ", "abc"));
        assertFalse(Chain.same("abd", "abc"));
        assertFalse(Chain.same(null, "abc"));
        assertFalse(Chain.same(12, "12"));
        assertFalse(Chain.same("", ""));
    }

    @Test
    void recordStoreKeepsTheLastRecords() {
        Chain.RecordStore store = new Chain.RecordStore("things", "th_", 3);
        assertTrue(store.all().isEmpty());
        String first = null;
        for (int i = 0; i < 5; i++) {
            Map<String, Object> r = store.add(Map.of("n", i));
            assertTrue(String.valueOf(r.get("id")).matches("th_[0-9a-f]{8}"));
            if (i == 0) {
                first = (String) r.get("id");
            }
        }
        List<Map<String, Object>> all = store.all();
        assertEquals(3, all.size());
        assertEquals(List.of(2, 3, 4), all.stream().map(r -> r.get("n")).toList());
        assertNull(store.get(first));
        assertEquals(4, store.get((String) all.get(2).get("id")).get("n"));
        assertTrue(Files.isRegularFile(dir.resolve("records").resolve("things.json")));
    }
}
