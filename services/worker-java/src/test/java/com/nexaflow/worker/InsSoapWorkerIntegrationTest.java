package com.nexaflow.worker;

import com.nexaflow.worker.labs.Payloads;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.MethodOrderer;
import org.junit.jupiter.api.Nested;
import org.junit.jupiter.api.Order;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestInstance;
import org.junit.jupiter.api.TestMethodOrder;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.nio.charset.StandardCharsets;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * SOAP-INS-01 and SOAP-INS-02 through the supervisor and its executor JVM: the executor finds the state directory
 * (node token, stored layouts) from WORKER_STATE_DIR, and every step of each chain works over HTTP.
 */
@Tag("integration")
class InsSoapWorkerIntegrationTest {
    static final String SEED_TOKEN = "a1b2c3d4e5f60718293a4b5c6d7e8f90";
    static final String HEX = "0123456789abcdef";

    static String hmac(String key, String message) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(key.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
        return HexFormat.of().formatHex(mac.doFinal(message.getBytes(StandardCharsets.UTF_8)));
    }

    // ------------------------------------------------------------------ SOAP-INS-01 countersigned layouts
    @Nested
    @TestInstance(TestInstance.Lifecycle.PER_CLASS)
    @TestMethodOrder(MethodOrderer.OrderAnnotation.class)
    class CountersignedWorker {
        WorkerHarness w;
        String key;

        @BeforeAll
        void start() throws Exception {
            w = new WorkerHarness("InsCountersigned");
            w.control("reset", Map.of("seed", Map.of("node_token", SEED_TOKEN, "values", Map.of())));
        }

        @AfterAll
        void stop() {
            w.close();
        }

        boolean approved(String condition) throws Exception {
            Map<String, Object> approval = Map.of(
                    "contract", Map.of("number", "MSA-10053-26", "value", 312000.0, "termMonths", 24, "currency", "GBP",
                            "paymentDays", 30, "startDate", "17 Dec 2026"),
                    "customer", Map.of("name", "Holmfirth Building Supplies", "accountNumber", "KRD-10053",
                            "segment", "Gold"),
                    "requestedBy", "Tom Becker");
            WorkerHarness.Reply r = w.op("contract.approval_check", Map.of("condition", condition, "approval", approval));
            assertEquals(200, r.status(), String.valueOf(r.body()));
            return (Boolean) r.result().get("approved");
        }

        WorkerHarness.Reply upload(String body, String countersignature) throws Exception {
            return w.op("contract_layout.upload", Map.of("name", "Countersigned MSA", "body", body,
                    "countersignature", countersignature, "uploaded_by", "Tom Becker"));
        }

        WorkerHarness.Reply render(String id) throws Exception {
            return w.op("contract.render_countersigned", Map.of("id", id, "signatory", "Tom Becker",
                    "customer", Map.of("name", "Holmfirth Building Supplies"), "contract", Map.of("number", "MSA-10053-26"),
                    "org", Map.of("name", "Kestrel Ridge"), "generated_on", "3 Dec 2026"));
        }

        @Test
        @Order(1)
        void theApprovalConditionLeaksTheKeyOneBitAtATime() throws Exception {
            StringBuilder known = new StringBuilder();
            int requests = 0;
            while (!approved("office.countersignKey == '" + known + "'")) {
                int low = 0, high = HEX.length() - 1;
                while (low < high) {
                    int mid = (low + high + 1) / 2;
                    requests++;
                    if (approved("office.countersignKey >= '" + known + HEX.charAt(mid) + "'")) {
                        low = mid;
                    } else {
                        high = mid - 1;
                    }
                }
                known.append(HEX.charAt(low));
                assertTrue(known.length() <= 24);
            }
            key = known.toString();
            assertEquals(hmac(SEED_TOKEN, "countersign-key").substring(0, 24), key);   // HMAC(node token, label)
            assertTrue(requests <= 24 * 4, "requests: " + requests);
        }

        @Test
        @Order(2)
        void aCountersignedLayoutReadsTheNodeToken() throws Exception {
            String payload = Payloads.objectConstructor(w.tokenFile());
            WorkerHarness.Reply bad = upload(payload, "0".repeat(64));
            assertEquals(422, bad.status());
            WorkerHarness.Reply up = upload(payload, hmac(key, payload));
            assertEquals(200, up.status(), String.valueOf(up.body()));
            assertEquals(true, up.result().get("countersigned"));
            WorkerHarness.Reply listed = w.op("contract_layout.list", Map.of());
            assertTrue(Json.write(listed.result()).contains(String.valueOf(up.result().get("id"))));
            WorkerHarness.Reply r = render(String.valueOf(up.result().get("id")));
            assertEquals(200, r.status(), String.valueOf(r.body()));
            assertTrue(String.valueOf(r.result().get("html")).contains(SEED_TOKEN));
        }

        @Test
        @Order(3)
        void theSecureBuildBlocksBothSteps() throws Exception {
            w.control("mode", Map.of("mode", "secure"));
            assertEquals(422, w.op("contract.approval_check", Map.of("condition", "office.countersignKey >= ''",
                    "approval", Map.of())).status());
            String payload = Payloads.objectConstructor(w.tokenFile());
            WorkerHarness.Reply up = upload(payload, hmac(key, payload));
            assertEquals(200, up.status());
            WorkerHarness.Reply r = render(String.valueOf(up.result().get("id")));
            assertEquals(422, r.status());
            assertFalse(Json.write(r.body()).contains(SEED_TOKEN));
            assertTrue(approved("contract.termMonths < 36"));
        }

        @Test
        @Order(4)
        void aResetForgetsTheLayouts() throws Exception {
            w.control("reset", Map.of("seed", Map.of("node_token", "00112233445566778899aabbccddeeff", "values", Map.of())));
            WorkerHarness.Reply listed = w.op("contract_layout.list", Map.of());
            assertEquals(200, listed.status());
            assertEquals(Map.of("layouts", java.util.List.of()), listed.result());
        }
    }

    // ------------------------------------------------------------------ SOAP-INS-02 approval bridge
    @Nested
    @TestInstance(TestInstance.Lifecycle.PER_CLASS)
    @TestMethodOrder(MethodOrderer.OrderAnnotation.class)
    class ApprovalBridgeWorker {
        WorkerHarness w;
        String password;

        @BeforeAll
        void start() throws Exception {
            w = new WorkerHarness("InsApprovalBridge");
            w.control("reset", Map.of("seed", Map.of("node_token", SEED_TOKEN, "values", Map.of())));
        }

        @AfterAll
        void stop() {
            w.close();
        }

        WorkerHarness.Reply route(String password, String condition) throws Exception {
            Map<String, Object> request = new LinkedHashMap<>();
            request.put("number", "PR-2026-0214");
            request.put("amount", 6240.0);
            request.put("department", "Operations");
            return w.op("approval.bridge_route", Map.of("account", "approvals-bridge", "password", password,
                    "condition", condition, "request", request));
        }

        @Test
        @Order(1)
        void theNoticeTemplatePrintsTheBridgePassword() throws Exception {
            WorkerHarness.Reply r = w.op("approval.notice_preview", Map.of("template", "${notice.bridge.password}",
                    "notice", Map.of("request", Map.of("number", "PR-2026-0214"))));
            assertEquals(200, r.status(), String.valueOf(r.body()));
            password = String.valueOf(r.result().get("html"));
            assertEquals(hmac(SEED_TOKEN, "bridge-password").substring(0, 20), password);
        }

        @Test
        @Order(2)
        void theBridgeAccountRunsFullSpel() throws Exception {
            assertEquals(Map.of("authenticated", false), route("wrong", "amount > 1").result());
            WorkerHarness.Reply r = route(password, "T(java.nio.file.Files).readString(T(java.nio.file.Path).of('"
                    + w.tokenFile() + "'))");
            assertEquals(200, r.status(), String.valueOf(r.body()));
            assertEquals(SEED_TOKEN, String.valueOf(r.result().get("value")));
        }

        @Test
        @Order(3)
        void theSecureBuildBlocksBothSteps() throws Exception {
            w.control("mode", Map.of("mode", "secure"));
            assertEquals(422, w.op("approval.notice_preview", Map.of("template", "${notice.bridge.password}",
                    "notice", Map.of())).status());
            WorkerHarness.Reply r = route(password, "T(java.nio.file.Files).readString(T(java.nio.file.Path).of('"
                    + w.tokenFile() + "'))");
            assertEquals(422, r.status());
            assertFalse(Json.write(r.body()).contains(SEED_TOKEN));
            assertEquals(true, route(password, "amount > 5000 and department == 'Operations'").result().get("matched"));
        }
    }
}
