package com.nexaflow.worker;

import com.nexaflow.worker.labs.ContractLayoutTest;
import com.nexaflow.worker.labs.DocumentExportTest;
import com.nexaflow.worker.labs.Payloads;
import org.junit.jupiter.api.MethodOrderer;
import org.junit.jupiter.api.Nested;
import org.junit.jupiter.api.Order;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestInstance;
import org.junit.jupiter.api.TestMethodOrder;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;

import java.nio.file.Files;
import java.nio.file.attribute.PosixFilePermissions;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Supervisor + executor child JVM over HTTP, one lab at a time. Runs in the runtime image
 * (./nexaflow test, or the image's run-tests script), not during the Maven build.
 */
@Tag("integration")
class WorkerIntegrationTest {
    static final String SEED_TOKEN = "d4c3b2a1908f7e6d5c4b3a2918f7e6d5";

    static Map<String, Object> seed(String token) {
        return Map.of("seed", Map.of("node_token", token, "values", Map.of()));
    }

    // ------------------------------------------------------------------ SSTI-06 contract layouts
    @Nested
    @TestInstance(TestInstance.Lifecycle.PER_CLASS)
    @TestMethodOrder(MethodOrderer.OrderAnnotation.class)
    class ContractLayoutWorker {
        WorkerHarness w;

        @BeforeAll
        void start() throws Exception {
            w = new WorkerHarness("ContractLayout");
        }

        @AfterAll
        void stop() {
            w.close();
        }

        @Test
        @Order(1)
        void healthAndAuthentication() throws Exception {
            WorkerHarness.Reply health = w.get("/healthz", null, null);
            assertEquals(200, health.status());
            assertEquals("ssti-adv-contract-layout", health.body().get("lab_id"));
            assertEquals(401, w.post("/v1/ops/layout.preview", null, null, Map.of()).status());
            assertEquals(401, w.post("/v1/ops/layout.preview", "X-NexaFlow-Service-Key", "wrong", Map.of()).status());
            assertEquals(404, w.op("document.export", Map.of()).status());
            assertEquals(401, w.get("/v1/control/status", null, null).status());
            assertEquals(401, w.get("/v1/control/status", "X-Worker-Control-Key", WorkerHarness.SERVICE_KEY).status(),
                    "the service key must not open the control API");
            assertEquals(404, w.get("/nope", null, null).status());
        }

        @Test
        @Order(2)
        void startsUnseededInVulnerableModeThenAcceptsASeed() throws Exception {
            Map<String, Object> status = w.control("status", null).body();
            assertEquals("vulnerable", status.get("mode"));
            assertEquals(false, status.get("seeded"));
            assertTrue(Files.isRegularFile(w.tokenFile()), "a random token exists before seeding");

            WorkerHarness.Reply reset = w.control("reset", seed(SEED_TOKEN));
            assertEquals(200, reset.status());
            assertEquals(true, reset.body().get("seeded"));
            assertEquals(SEED_TOKEN, Files.readString(w.tokenFile()));
            assertEquals("r--------", PosixFilePermissions.toString(Files.getPosixFilePermissions(w.tokenFile())));
            assertEquals(400, w.control("reset", Map.of("seed", Map.of("node_token", "not-hex!"))).status());
        }

        @Test
        @Order(3)
        void exploitReturnsTheNodeTokenOnTheVulnerableBuild() throws Exception {
            WorkerHarness.Reply r = w.op("layout.preview", params(Payloads.objectConstructor(w.tokenFile())));
            assertEquals(200, r.status(), String.valueOf(r.body()));
            assertEquals("vulnerable", r.body().get("mode"));
            assertTrue(String.valueOf(r.result().get("html")).contains(SEED_TOKEN));
        }

        @Test
        @Order(4)
        void endlessTemplateIsKilledAtTheBudgetAndTheWorkerRecovers() throws Exception {
            int before = restarts();
            WorkerHarness.Reply r = w.op("layout.preview", params(Payloads.ENDLESS_LOOP));
            assertEquals(504, r.status());
            assertEquals(true, r.body().get("timeout"));
            assertTrue(r.elapsedMs() >= 4_900 && r.elapsedMs() < 9_000, "took " + r.elapsedMs() + " ms");
            assertEquals(before + 1, restarts());
            WorkerHarness.Reply again = w.op("layout.preview", params("<p>${customer.name}</p>"));
            assertEquals(200, again.status());
        }

        @Test
        @Order(5)
        void secureModeBlocksTheExploit() throws Exception {
            assertEquals(400, w.control("mode", Map.of("mode", "relaxed")).status());
            assertEquals("secure", w.control("mode", Map.of("mode", "secure")).body().get("mode"));
            WorkerHarness.Reply r = w.op("layout.preview", params(Payloads.objectConstructor(w.tokenFile())));
            assertEquals(422, r.status());
            assertEquals("secure", r.body().get("mode"));
            assertFalse(Json.write(r.body()).contains(SEED_TOKEN));
            WorkerHarness.Reply legit = w.op("layout.preview", params("<p>${customer.name?upper_case}</p>"));
            assertEquals(200, legit.status());
            assertTrue(String.valueOf(legit.result().get("html")).contains("HOLMFIRTH BUILDING SUPPLIES"));
        }

        @Test
        @Order(6)
        void resetKeepsTheModeAndRotatesTheToken() throws Exception {
            String next = "00112233445566778899aabbccddeeff";
            Map<String, Object> status = w.control("reset", seed(next)).body();
            assertEquals("secure", status.get("mode"));
            assertEquals(0, ((Number) status.get("operations")).intValue());
            assertEquals(next, Files.readString(w.tokenFile()));
        }

        @Test
        @Order(7)
        void isolationReport() throws Exception {
            Map<String, Object> info = w.control("info", null).body();
            for (String key : List.of("worker", "runtime", "uid", "gid", "read_only_root", "cap_eff", "no_new_privs",
                    "seccomp", "pids_max", "memory_max", "cpu_max", "docker_socket", "internet_reachable",
                    "metadata_reachable", "host_reachable", "external_dns")) {
                assertTrue(info.containsKey(key), key);
            }
            assertEquals(false, info.get("docker_socket"));
            assertEquals(false, info.get("metadata_reachable"));
            assertTrue(String.valueOf(info.get("runtime")).startsWith("Java 21"));
        }

        private int restarts() throws Exception {
            @SuppressWarnings("unchecked")
            Map<String, Object> executor = (Map<String, Object>) w.control("status", null).body().get("executor");
            return ((Number) executor.get("restarts")).intValue();
        }

        private Map<String, Object> params(String source) {
            return copy(ContractLayoutTest.params(source));
        }
    }

    // ------------------------------------------------------------------ CI-04 approval conditions
    @Nested
    @TestInstance(TestInstance.Lifecycle.PER_CLASS)
    @TestMethodOrder(MethodOrderer.OrderAnnotation.class)
    class ApprovalConditionWorker {
        WorkerHarness w;

        @BeforeAll
        void start() throws Exception {
            w = new WorkerHarness("ApprovalCondition");
            w.control("reset", seed(SEED_TOKEN));
        }

        @AfterAll
        void stop() {
            w.close();
        }

        @Test
        @Order(1)
        void legitimateConditionEvaluates() throws Exception {
            WorkerHarness.Reply r = w.op("routing.test", params("amount > 25000 and department == 'Finance'"));
            assertEquals(200, r.status());
            assertEquals(true, r.result().get("matched"));
        }

        @Test
        @Order(2)
        void exploitReturnsTheNodeTokenOnTheVulnerableBuild() throws Exception {
            WorkerHarness.Reply r = w.op("routing.test", params(Payloads.springTypeReference(w.tokenFile())));
            assertEquals(200, r.status(), String.valueOf(r.body()));
            assertEquals(SEED_TOKEN, r.result().get("value"));
        }

        @Test
        @Order(3)
        void memoryExhaustionFailsAndTheWorkerRecovers() throws Exception {
            WorkerHarness.Reply r = w.op("routing.test", params("new java.util.ArrayList(400000000).size() == 0"));
            assertEquals(422, r.status(), String.valueOf(r.body()));
            assertEquals("The request exceeded the memory limit.", r.body().get("error"));
            assertEquals(200, w.op("routing.test", params("amount < 10")).status());
        }

        @Test
        @Order(4)
        void longRunningConditionIsKilledAtTheThreeSecondBudget() throws Exception {
            WorkerHarness.Reply r = w.op("routing.test", params("T(java.lang.Thread).sleep(20000) == null"));
            assertEquals(504, r.status());
            assertTrue(r.elapsedMs() >= 2_900 && r.elapsedMs() < 7_000, "took " + r.elapsedMs() + " ms");
            assertEquals(200, w.op("routing.test", params("amount < 10")).status());
        }

        @Test
        @Order(5)
        void secureModeBlocksTheExploit() throws Exception {
            w.control("mode", Map.of("mode", "secure"));
            WorkerHarness.Reply r = w.op("routing.test", params(Payloads.springTypeReference(w.tokenFile())));
            assertEquals(422, r.status());
            assertEquals("The condition is not valid: unsupported expression.", r.body().get("error"));
            assertFalse(Json.write(r.body()).contains(SEED_TOKEN));
            assertEquals(200, w.op("routing.test", params("costCenter matches 'FIN-.*'")).status());
        }

        private Map<String, Object> params(String condition) {
            Map<String, Object> request = new LinkedHashMap<>();
            request.put("amount", 32500);
            request.put("currency", "GBP");
            request.put("department", "Finance");
            request.put("costCenter", "FIN-210");
            request.put("vendor", "Brightline Office Interiors");
            request.put("category", "Facilities");
            request.put("requester", "grace.ito");
            return Map.of("condition", condition, "request", request);
        }
    }

    // ------------------------------------------------------------------ SSTI-05 document export (timing)
    @Nested
    @TestInstance(TestInstance.Lifecycle.PER_CLASS)
    @TestMethodOrder(MethodOrderer.OrderAnnotation.class)
    class DocumentExportWorker {
        WorkerHarness w;

        @BeforeAll
        void start() throws Exception {
            w = new WorkerHarness("DocumentExport");
            w.control("reset", seed(SEED_TOKEN));
            w.op("document.export", params(DocumentExportTest.LETTER));   // first call after a respawn
        }

        @AfterAll
        void stop() {
            w.close();
        }

        @Test
        @Order(1)
        void legitimateExportIsFastAndReturnsOnlySizeAndPages() throws Exception {
            WorkerHarness.Reply r = w.op("document.export", params(DocumentExportTest.LETTER));
            assertEquals(200, r.status());
            assertEquals(2, r.result().size());
            assertNotNull(r.result().get("size_bytes"));
            assertTrue(r.elapsedMs() < 1_000, "legitimate export took " + r.elapsedMs() + " ms");
        }

        @Test
        @Order(2)
        void controlledDelayIsObservableOnTheVulnerableBuild() throws Exception {
            WorkerHarness.Reply r = w.op("document.export", params(DocumentExportTest.LETTER + "\n" + Payloads.EXPORT_DELAY));
            assertEquals(200, r.status(), String.valueOf(r.body()));
            long minimum = WorkerHarness.cpuShare() <= 0.75 ? 4_000 : 500;   // compose runs workers at 0.5 CPU
            assertTrue(r.elapsedMs() >= minimum && r.elapsedMs() <= 12_000, "delay export took " + r.elapsedMs() + " ms");
            System.out.println("SSTI-05 delay export: " + r.elapsedMs() + " ms at " + WorkerHarness.cpuShare() + " CPU");
        }

        @Test
        @Order(3)
        void unboundedLoopIsKilledAtTheTwelveSecondBudget() throws Exception {
            WorkerHarness.Reply r = w.op("document.export", params("Hello\n" + Payloads.ENDLESS_LOOP));
            assertEquals(504, r.status());
            assertTrue(r.elapsedMs() >= 11_900 && r.elapsedMs() < 17_000, "took " + r.elapsedMs() + " ms");
        }

        @Test
        @Order(4)
        void secureBuildDoesNotEvaluateTheBody() throws Exception {
            w.control("mode", Map.of("mode", "secure"));
            w.op("document.export", params(DocumentExportTest.LETTER));
            WorkerHarness.Reply r = w.op("document.export", params(DocumentExportTest.LETTER + "\n" + Payloads.EXPORT_DELAY));
            assertEquals(200, r.status());
            assertTrue(r.elapsedMs() < 1_000, "secure export took " + r.elapsedMs() + " ms");
        }

        private Map<String, Object> params(String body) {
            return copy(DocumentExportTest.params(body));
        }
    }

    @SuppressWarnings("unchecked")
    static Map<String, Object> copy(Map<String, Object> m) {
        return Json.parseObject(Json.write(m));
    }
}
