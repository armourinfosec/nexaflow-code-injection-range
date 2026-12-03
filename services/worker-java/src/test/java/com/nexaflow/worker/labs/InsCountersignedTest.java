package com.nexaflow.worker.labs;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * SOAP-INS-01 api-soap-ins-countersigned: an approval condition with the countersign key in its root (blind),
 * then a countersigned layout rendered with FreeMarker's unrestricted class resolver (advanced).
 */
class InsCountersignedTest {
    static final String TOKEN = "7a1e3c5b9d2f40618e7c6b5a4d3e2f10";
    static final String HEX = "0123456789abcdef";
    static final String LEGIT_LAYOUT = """
            <h1>Master Services Agreement ${contract.number}</h1>
            <p>Between ${org.legal_name} ("${org.name}") and ${customer.name?upper_case}.</p>
            <p>Term: ${contract.term_months} months from ${contract.start_date}.</p>
            <#if contract.term_months gt 12><p>Renews annually.</p></#if>
            <p>Signed for the customer: ${signatory}. ${generated_on}</p>
            """;

    @TempDir
    Path dir;
    Path tokenFile;
    final InsCountersigned lab = new InsCountersigned();

    @BeforeEach
    void seed() throws Exception {
        ChainTest.useStateDir(dir, TOKEN);
        tokenFile = dir.resolve("secrets").resolve("node-token");
    }

    @AfterEach
    void clear() {
        System.clearProperty(Chain.STATE_DIR_PROPERTY);
    }

    static Map<String, Object> approval() {
        Map<String, Object> contract = new LinkedHashMap<>();
        contract.put("number", "MSA-10053-26");
        contract.put("value", 312000.0);
        contract.put("termMonths", 24);
        contract.put("currency", "GBP");
        contract.put("paymentDays", 30);
        contract.put("startDate", "17 Dec 2026");
        return Map.of("contract", contract,
                "customer", Map.of("name", "Holmfirth Building Supplies", "accountNumber", "KRD-10053", "segment", "Gold"),
                "requestedBy", "Tom Becker");
    }

    boolean check(String mode, String condition) throws LabError {
        return (Boolean) lab.execute(InsCountersigned.APPROVAL_CHECK, mode,
                Map.of("condition", condition, "approval", approval())).get("approved");
    }

    Map<String, Object> upload(String mode, String body, String countersignature) throws LabError {
        return lab.execute(InsCountersigned.UPLOAD, mode, Map.of("name", "MSA with countersignature", "body", body,
                "countersignature", countersignature, "uploaded_by", "Tom Becker"));
    }

    static Map<String, Object> renderParams(String id) {
        Map<String, Object> p = new LinkedHashMap<>();
        p.put("id", id);
        p.put("signatory", "Tom Becker");
        p.put("customer", Map.of("name", "Holmfirth Building Supplies", "account_number", "KRD-10053"));
        p.put("contract", Map.of("number", "MSA-10053-26", "start_date", "17 Dec 2026", "term_months", 24,
                "value", "312,000.00", "currency", "GBP", "payment_days", 30));
        p.put("org", Map.of("name", "Kestrel Ridge & Partners", "legal_name", "Kestrel Ridge Distribution Ltd"));
        p.put("generated_on", "3 Dec 2026");
        return p;
    }

    String render(String mode, String id) throws LabError {
        return (String) lab.execute(InsCountersigned.RENDER, mode, renderParams(id)).get("html");
    }

    /** The blind step as the walkthrough does it: a binary search per character with string comparisons. */
    String extractKey(String mode) throws LabError {
        StringBuilder known = new StringBuilder();
        while (!check(mode, "office.countersignKey == '" + known + "'")) {
            int low = 0, high = HEX.length() - 1;          // largest c with key >= known + c
            while (low < high) {
                int mid = (low + high + 1) / 2;
                if (check(mode, "office.countersignKey >= '" + known + HEX.charAt(mid) + "'")) {
                    low = mid;
                } else {
                    high = mid - 1;
                }
            }
            known.append(HEX.charAt(low));
            assertTrue(known.length() <= InsCountersigned.KEY_LENGTH, known.toString());
        }
        return known.toString();
    }

    @ParameterizedTest
    @CsvSource(delimiter = '|', value = {
            "contract.value > office.approvalLimit or contract.termMonths > 36|true",
            "contract.value > 400000|false",
            "customer.segment == 'Gold' and contract.paymentDays <= 30|true",
            "office.name == 'Kestrel Ridge Contracts Office' and requestedBy == 'Tom Becker'|true",
            "contract.currency != 'GBP'|false"})
    void legitimateConditionsGiveTheSameAnswerInBothModes(String condition, boolean expected) throws LabError {
        assertEquals(expected, check(Lab.VULNERABLE, condition));
        assertEquals(expected, check(Lab.SECURE, condition));
    }

    @Test
    void theApprovalAnswerIsABlindOracleForTheCountersignKeyOnTheVulnerableBuild() throws LabError {
        String key = Chain.derive(InsCountersigned.KEY_LABEL, InsCountersigned.KEY_LENGTH);
        assertTrue(check(Lab.VULNERABLE, "office.countersignKey >= ''"));
        assertTrue(check(Lab.VULNERABLE, "office.countersignKey >= '" + key.charAt(0) + "'"));
        assertFalse(check(Lab.VULNERABLE, "office.countersignKey > '" + key + "'"));
        assertEquals(key, extractKey(Lab.VULNERABLE));
    }

    @Test
    void errorsNeverEchoTheKey() {
        String key = Chain.derive(InsCountersigned.KEY_LABEL, InsCountersigned.KEY_LENGTH);
        for (String condition : new String[] {"office.countersignKey", "office.countersignKey > 1",
                "office.countersignKey * 2", "{office.countersignKey}", "'x' matches office.countersignKey + '('",
                "'x' matches office.countersignKey[0] + '('", "office.countersignKey.length() > 1",
                "T(java.lang.Runtime)", "new java.io.File('/')"}) {
            LabError e = assertThrows(LabError.class, () -> check(Lab.VULNERABLE, condition), condition);
            assertTrue(e.getMessage().startsWith("The condition could not be evaluated"), e.getMessage());
            assertFalse(e.getMessage().contains(key), condition);
            assertFalse(e.getMessage().contains(key.substring(0, 1) + "("), condition);
        }
    }

    @Test
    void theSecureBuildHasNoKeyInTheConditionRoot() {
        for (String condition : new String[] {"office.countersignKey >= ''", "office.countersignKey == ''"}) {
            LabError e = assertThrows(LabError.class, () -> check(Lab.SECURE, condition));
            assertTrue(e.getMessage().contains("EL1008E"), e.getMessage());
        }
    }

    @Test
    void conditionLimits() {
        assertThrows(LabError.class, () -> check(Lab.VULNERABLE, " "));
        assertThrows(LabError.class, () -> check(Lab.SECURE, "x".repeat(InsCountersigned.MAX_CONDITION + 1)));
        assertThrows(LabError.class, () -> check(Lab.VULNERABLE, "contract.number"));
    }

    @Test
    void uploadChecksTheCountersignatureInBothModes() throws LabError {
        String key = Chain.derive(InsCountersigned.KEY_LABEL, InsCountersigned.KEY_LENGTH);
        for (String mode : new String[] {Lab.VULNERABLE, Lab.SECURE}) {
            LabError wrong = assertThrows(LabError.class, () -> upload(mode, LEGIT_LAYOUT, "0".repeat(64)));
            assertEquals("The countersignature does not match this layout.", wrong.getMessage());
            assertThrows(LabError.class, () -> upload(mode, LEGIT_LAYOUT, "not-hex"));
            assertThrows(LabError.class, () -> upload(mode, " ", ""));
            Map<String, Object> signed = upload(mode, LEGIT_LAYOUT, Chain.sign(key, LEGIT_LAYOUT).toUpperCase());
            assertEquals(true, signed.get("countersigned"));
            assertTrue(String.valueOf(signed.get("id")).matches("cl_[0-9a-f]{8}"));
            assertEquals(false, upload(mode, LEGIT_LAYOUT, "").get("countersigned"));
        }
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> layouts = (List<Map<String, Object>>) lab.execute(InsCountersigned.LIST,
                Lab.SECURE, Map.of()).get("layouts");
        assertEquals(4, layouts.size());
        assertEquals("Tom Becker", layouts.get(0).get("uploaded_by"));
        assertFalse(layouts.get(0).containsKey("body"));
    }

    @Test
    void legitimateLayoutsRenderTheSameInBothModes() throws LabError {
        String key = Chain.derive(InsCountersigned.KEY_LABEL, InsCountersigned.KEY_LENGTH);
        String signed = (String) upload(Lab.VULNERABLE, LEGIT_LAYOUT, Chain.sign(key, LEGIT_LAYOUT)).get("id");
        String unsigned = (String) upload(Lab.VULNERABLE, LEGIT_LAYOUT, "").get("id");
        String expected = render(Lab.SECURE, signed);
        assertTrue(expected.contains("HOLMFIRTH BUILDING SUPPLIES") && expected.contains("Renews annually"), expected);
        assertTrue(expected.contains("(\"Kestrel Ridge &amp; Partners\")"));
        for (String id : new String[] {signed, unsigned}) {
            assertEquals(expected, render(Lab.VULNERABLE, id));
            assertEquals(expected, render(Lab.SECURE, id));
        }
        Map<String, Object> result = lab.execute(InsCountersigned.RENDER, Lab.VULNERABLE, renderParams(signed));
        assertEquals(true, result.get("countersigned"));
        assertEquals("MSA with countersignature", result.get("name"));
        LabError unknown = assertThrows(LabError.class, () -> render(Lab.VULNERABLE, "cl_00000000"));
        assertEquals("Unknown contract layout.", unknown.getMessage());
        assertThrows(LabError.class, () -> render(Lab.SECURE, "../etc"));
    }

    @Test
    void aCountersignedLayoutReadsTheNodeTokenOnTheVulnerableBuildOnly() throws LabError {
        String key = extractKey(Lab.VULNERABLE);
        String payload = Payloads.objectConstructor(tokenFile);
        String signed = (String) upload(Lab.VULNERABLE, payload, Chain.sign(key, payload)).get("id");
        String unsigned = (String) upload(Lab.VULNERABLE, payload, "").get("id");
        assertTrue(render(Lab.VULNERABLE, signed).contains(TOKEN));
        LabError safer = assertThrows(LabError.class, () -> render(Lab.VULNERABLE, unsigned));
        assertFalse(safer.getMessage().contains(TOKEN));
        for (String id : new String[] {signed, unsigned}) {
            LabError e = assertThrows(LabError.class, () -> render(Lab.SECURE, id));
            assertFalse(e.getMessage().contains(TOKEN));
            assertTrue(e.getMessage().startsWith("The layout could not be rendered"), e.getMessage());
        }
        LabError execute = assertThrows(LabError.class, () -> render(Lab.SECURE,
                (String) upload(Lab.SECURE, Payloads.execute(tokenFile), Chain.sign(key, Payloads.execute(tokenFile)))
                        .get("id")));
        assertFalse(execute.getMessage().contains(TOKEN));
    }
}
