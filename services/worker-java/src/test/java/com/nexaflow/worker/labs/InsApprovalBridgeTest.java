package com.nexaflow.worker.labs;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * SOAP-INS-02 api-soap-ins-approval-bridge: a notice template prints the bridge account's password (context), then
 * the bridge's routing conditions run with StandardEvaluationContext (expression).
 */
class InsApprovalBridgeTest {
    static final String TOKEN = "c0ffee00d15ea5e0babe0123456789ab";
    static final String LEGIT_NOTICE = "<p>${notice.request.number}: ${notice.request.amount} ${notice.request.currency} "
            + "for ${notice.request.department}, requested by ${notice.request.requester}.</p>"
            + "<p>${notice.approver.full_name}, please review it (${notice.channel}).</p>";

    @TempDir
    Path dir;
    Path tokenFile;
    final InsApprovalBridge lab = new InsApprovalBridge();

    @BeforeEach
    void seed() throws Exception {
        ChainTest.useStateDir(dir, TOKEN);
        tokenFile = dir.resolve("secrets").resolve("node-token");
    }

    @AfterEach
    void clear() {
        System.clearProperty(Chain.STATE_DIR_PROPERTY);
    }

    static String password() {
        return Chain.derive(InsApprovalBridge.PASSWORD_LABEL, InsApprovalBridge.PASSWORD_LENGTH);
    }

    String preview(String mode, String template) throws LabError {
        Map<String, Object> request = new LinkedHashMap<>();
        request.put("number", "PR-2026-0214");
        request.put("amount", "6,240.00");
        request.put("currency", "GBP");
        request.put("department", "Operations");
        request.put("cost_center", "OPS-110");
        request.put("vendor", "Atlas Forklifts Ltd");
        request.put("description", "Pallet racking");
        request.put("requester", "Priya Raman");
        Map<String, Object> notice = Map.of("request", request,
                "approver", Map.of("full_name", "Priya Raman", "email", "priya.raman@kestrelridge.example"),
                "channel", "email");
        return (String) lab.execute(InsApprovalBridge.NOTICE_PREVIEW, mode,
                Map.of("template", template, "notice", notice)).get("html");
    }

    Map<String, Object> route(String mode, String account, String password, String condition) throws LabError {
        Map<String, Object> request = new LinkedHashMap<>();
        request.put("number", "PR-2026-0214");
        request.put("amount", 6240.0);
        request.put("currency", "GBP");
        request.put("department", "Operations");
        request.put("costCenter", "OPS-110");
        request.put("vendor", "Atlas Forklifts Ltd");
        request.put("category", "Equipment");
        request.put("requester", "Priya Raman");
        Map<String, Object> p = new LinkedHashMap<>();
        p.put("account", account);
        p.put("password", password);
        p.put("condition", condition);
        p.put("request", request);
        return lab.execute(InsApprovalBridge.BRIDGE_ROUTE, mode, p);
    }

    @Test
    void legitimateNoticesRenderTheSameInBothModes() throws LabError {
        String vulnerable = preview(Lab.VULNERABLE, LEGIT_NOTICE);
        assertEquals(vulnerable, preview(Lab.SECURE, LEGIT_NOTICE));
        assertTrue(vulnerable.contains("PR-2026-0214: 6,240.00 GBP for Operations, requested by Priya Raman."), vulnerable);
        assertEquals(preview(Lab.VULNERABLE, "${notice.bridge.account} ${notice.bridge.endpoint}"),
                preview(Lab.SECURE, "${notice.bridge.account} ${notice.bridge.endpoint}"));
    }

    @Test
    void theNoticePrintsTheBridgePasswordOnTheVulnerableBuildOnly() throws LabError {
        String keys = preview(Lab.VULNERABLE, "<#list notice.bridge?keys as k>${k} </#list>");
        assertTrue(keys.contains("password"), keys);
        assertEquals(password(), preview(Lab.VULNERABLE, "${notice.bridge.password}"));
        LabError e = assertThrows(LabError.class, () -> preview(Lab.SECURE, "${notice.bridge.password}"));
        assertEquals("The notice could not be rendered (line 1).", e.getMessage());
        assertFalse(preview(Lab.SECURE, "<#list notice.bridge?keys as k>${k} </#list>").contains("password"));
    }

    @Test
    void noticeTemplatesCannotReachJavaInEitherBuild() {
        for (String mode : new String[] {Lab.VULNERABLE, Lab.SECURE}) {
            for (String template : new String[] {Payloads.objectConstructor(tokenFile), Payloads.execute(tokenFile),
                    "${notice?api.getClass().getName()}"}) {
                LabError e = assertThrows(LabError.class, () -> preview(mode, template), mode + " " + template);
                assertFalse(e.getMessage().contains(TOKEN));
            }
        }
        assertThrows(LabError.class, () -> preview(Lab.VULNERABLE, " "));
        assertThrows(LabError.class, () -> preview(Lab.VULNERABLE, "x".repeat(InsApprovalBridge.MAX_TEMPLATE + 1)));
        LabError vulnerable = assertThrows(LabError.class, () -> preview(Lab.VULNERABLE, "${notice.request.number"));
        assertTrue(vulnerable.getMessage().startsWith("Template error: "), vulnerable.getMessage());
    }

    @Test
    void theBridgeAccountIsCheckedInBothBuilds() throws LabError {
        for (String mode : new String[] {Lab.VULNERABLE, Lab.SECURE}) {
            assertEquals(Map.of("authenticated", false), route(mode, "approvals-bridge", "wrong", "amount > 1"));
            assertEquals(Map.of("authenticated", false), route(mode, "priya.raman", password(), "amount > 1"));
            assertEquals(Map.of("authenticated", false), route(mode, "approvals-bridge", "", "amount > 1"));
        }
    }

    @ParameterizedTest
    @CsvSource(delimiter = '|', value = {
            "amount > 5000 and department == 'Operations'|true",
            "amount > 10000|false",
            "costCenter matches 'OPS-.*' and category == 'Equipment'|true",
            "vendor == 'Nobody' or currency != 'GBP'|false"})
    void legitimateRoutingConditionsGiveTheSameAnswerInBothModes(String condition, boolean expected) throws LabError {
        Map<String, Object> vulnerable = route(Lab.VULNERABLE, "approvals-bridge", password(), condition);
        assertEquals(vulnerable, route(Lab.SECURE, "approvals-bridge", " " + password() + " ", condition));
        assertEquals(true, vulnerable.get("authenticated"));
        assertEquals(expected, vulnerable.get("matched"));
        assertEquals(String.valueOf(expected), vulnerable.get("value"));
    }

    @Test
    void typeReferencesReadTheNodeTokenOnTheVulnerableBuildOnly() throws LabError {
        String payload = "T(java.nio.file.Files).readString(T(java.nio.file.Path).of('" + tokenFile + "'))";
        Map<String, Object> result = route(Lab.VULNERABLE, "approvals-bridge", password(), payload);
        assertEquals(TOKEN, String.valueOf(result.get("value")).strip());
        assertEquals(false, result.get("matched"));
        for (String condition : new String[] {payload, Payloads.springConstructor(tokenFile), "''.getClass()",
                "amount"}) {
            LabError e = assertThrows(LabError.class,
                    () -> route(Lab.SECURE, "approvals-bridge", password(), condition), condition);
            assertFalse(e.getMessage().contains(TOKEN));
            assertTrue(e.getMessage().startsWith("The routing condition"), e.getMessage());
        }
    }

    @Test
    void routingLimits() {
        assertThrows(LabError.class, () -> route(Lab.VULNERABLE, "approvals-bridge", password(), " "));
        assertThrows(LabError.class, () -> route(Lab.SECURE, "approvals-bridge", password(),
                "x".repeat(InsApprovalBridge.MAX_CONDITION + 1)));
        LabError e = assertThrows(LabError.class, () -> route(Lab.VULNERABLE, "approvals-bridge", password(), "budget > 1"));
        assertTrue(e.getMessage().startsWith("The routing condition could not be evaluated: EL1008E"), e.getMessage());
    }
}
