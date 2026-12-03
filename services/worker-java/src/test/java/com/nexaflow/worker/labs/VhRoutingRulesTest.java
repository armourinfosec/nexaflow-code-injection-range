package com.nexaflow.worker.labs;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/** REST-VH-03 api-rest-vh-routing-reflection: rule conditions are SpEL with a type allowlist only. */
class VhRoutingRulesTest {
    static final String TOKEN = "3c1d9a7e5b2f48c6a0e9d8b7c6a5f4e3";

    @TempDir
    Path dir;
    Path tokenFile;
    final VhRoutingRules lab = new VhRoutingRules();

    @BeforeEach
    void writeToken() throws Exception {
        tokenFile = dir.resolve("node-token");
        Files.writeString(tokenFile, TOKEN);
    }

    /** Class.forName reached through the Class object's own getMethod, with the method name built at run time. */
    static String reflectiveRead(Path file) {
        String forName = "''.getClass().getClass().getMethod('for'.concat('Name'),''.getClass())";
        return forName + ".invoke(null,'java.nio.file.Files').readString(" + forName
                + ".invoke(null,'java.nio.file.Paths').get('" + file + "'))";
    }

    static Map<String, Object> params(String combinator, String... exprs) {
        Map<String, Object> request = new LinkedHashMap<>();
        request.put("number", "PR-2026-0187");
        request.put("amount", 18400.0);
        request.put("currency", "GBP");
        request.put("department", "Finance");
        request.put("costCenter", "FIN-210");
        request.put("category", "Equipment");
        request.put("vendor", "Atlas Forklifts Ltd");
        request.put("requester", "Priya Raman");
        List<Map<String, Object>> conditions = new java.util.ArrayList<>();
        for (int i = 0; i < exprs.length; i++) {
            conditions.add(Map.of("path", "when." + combinator + "[" + i + "].expr", "expr", exprs[i]));
        }
        Map<String, Object> p = new LinkedHashMap<>();
        p.put("combinator", combinator);
        p.put("conditions", conditions);
        p.put("request", request);
        return p;
    }

    Map<String, Object> test(String mode, String combinator, String... exprs) throws LabError {
        return lab.execute(VhRoutingRules.OPERATION, mode, params(combinator, exprs));
    }

    @ParameterizedTest
    @CsvSource(delimiter = '|', value = {
            "all|amount > 10000|costCenter matches 'FIN-.*'|true",
            "all|amount > 25000|department == 'Finance'|false",
            "any|amount > 25000|department == 'Finance'|true",
            "any|vendor == 'Nobody'|currency != 'GBP'|false"})
    void legitimateRulesGiveTheSameAnswerInBothModes(String combinator, String first, String second, boolean expected)
            throws LabError {
        Map<String, Object> vulnerable = test(Lab.VULNERABLE, combinator, first, second);
        assertEquals(vulnerable, test(Lab.SECURE, combinator, first, second));
        assertEquals(expected, vulnerable.get("matched"));
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> conditions = (List<Map<String, Object>>) vulnerable.get("conditions");
        assertEquals("when." + combinator + "[1].expr", conditions.get(1).get("path"));
    }

    @Test
    void reflectionThroughAnInstanceReadsTheNodeTokenOnTheVulnerableBuild() throws LabError {
        String payload = reflectiveRead(tokenFile);
        assertTrue(payload.length() <= VhRoutingRules.MAX_EXPRESSION);
        String squeezed = payload.replaceAll("\\s+", "").toLowerCase(Locale.ROOT);
        for (String blocked : new String[] {"forname", "runtime", "processbuilder", "exec"}) {
            assertFalse(squeezed.contains(blocked), blocked);       // what the v3 firewall refuses never appears
        }
        assertFalse(java.util.regex.Pattern.compile("(?i)\\bT\\s*\\(|\\bnew\\s").matcher(payload).find());
        Map<String, Object> result = test(Lab.VULNERABLE, "all", "amount > 0", payload);
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> conditions = (List<Map<String, Object>>) result.get("conditions");
        assertEquals(TOKEN, conditions.get(1).get("value"));
        assertEquals(false, result.get("matched"));
    }

    @Test
    void theTypeAllowlistRefusesOtherTypesOnTheVulnerableBuild() throws LabError {
        assertEquals(true, test(Lab.VULNERABLE, "all", "T(Math).max(1, 3) == 3").get("matched"));
        LabError error = assertThrows(LabError.class,
                () -> test(Lab.VULNERABLE, "all", "T(java.nio.file.Files).readString(T(java.nio.file.Paths).get('"
                        + tokenFile + "'))"));
        assertTrue(error.getMessage().contains("EL1005E"), error.getMessage());
        assertThrows(LabError.class, () -> test(Lab.VULNERABLE, "all", "new java.io.File('/').list()"));
        LabError unknown = assertThrows(LabError.class, () -> test(Lab.VULNERABLE, "all", "budget > 1"));
        assertTrue(unknown.getMessage().startsWith("when.all[0].expr: condition error: EL1008E"), unknown.getMessage());
    }

    @Test
    void theSecureBuildRefusesReflectionTypesAndNonBooleans() {
        for (String expr : new String[] {reflectiveRead(tokenFile), "''.getClass()", "T(Math).max(1, 3)",
                "costCenter.startsWith('FIN')", "amount"}) {
            LabError error = assertThrows(LabError.class, () -> test(Lab.SECURE, "all", expr), expr);
            assertFalse(error.getMessage().contains(TOKEN));
            assertTrue(error.getMessage().startsWith("when.all[0].expr: the condition"), error.getMessage());
        }
    }

    @Test
    void malformedRulesAreRefused() {
        assertThrows(LabError.class, () -> lab.execute(VhRoutingRules.OPERATION, Lab.VULNERABLE,
                Map.of("combinator", "none", "conditions", List.of(), "request", Map.of())));
        assertThrows(LabError.class, () -> test(Lab.SECURE, "all"));
        assertThrows(LabError.class, () -> test(Lab.VULNERABLE, "any", "x".repeat(501)));
    }
}
