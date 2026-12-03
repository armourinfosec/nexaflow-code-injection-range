package com.nexaflow.worker.labs;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/** REST-08 api-rest-internal-rules: routing conditions evaluated with SpEL. */
class InternalRulesTest {
    static final String TOKEN = "3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b";

    @TempDir
    Path dir;
    Path tokenFile;
    final InternalRules lab = new InternalRules();

    @BeforeEach
    void writeToken() throws Exception {
        tokenFile = dir.resolve("node-token");
        Files.writeString(tokenFile, TOKEN);
    }

    static Map<String, Object> params(String condition) {
        Map<String, Object> request = new LinkedHashMap<>();
        request.put("number", "PR-2026-0042");
        request.put("amount", 32000);
        request.put("currency", "GBP");
        request.put("department", "Finance");
        request.put("costCenter", "FIN-110");
        request.put("category", "Professional services");
        request.put("vendor", "Northgate Audit LLP");
        request.put("requester", "Priya Raman");
        Map<String, Object> p = new LinkedHashMap<>();
        p.put("condition", condition);
        p.put("request", request);
        return p;
    }

    Map<String, Object> evaluate(String mode, String condition) throws LabError {
        return lab.execute(InternalRules.OPERATION, mode, params(condition));
    }

    @ParameterizedTest
    @CsvSource(delimiter = '|', value = {
            "amount > 25000 and department == 'Finance'|true",
            "category == 'IT Hardware' or amount >= 100000|false",
            "costCenter matches 'FIN-.*' and number != null|true",
            "vendor == 'Northgate Audit LLP' and amount < 5000|false"})
    void legitimateConditionsGiveTheSameAnswerInBothModes(String condition, boolean expected) throws LabError {
        Map<String, Object> vulnerable = evaluate(Lab.VULNERABLE, condition);
        Map<String, Object> secure = evaluate(Lab.SECURE, condition);
        assertEquals(vulnerable, secure);
        assertEquals(expected, secure.get("matched"));
        assertEquals(expected, secure.get("value"));
    }

    @Test
    void numericStringAmountsAreAccepted() throws LabError {
        Map<String, Object> p = params("amount > 25000");
        @SuppressWarnings("unchecked")
        Map<String, Object> request = (Map<String, Object>) p.get("request");
        request.put("amount", "32000.00");
        assertEquals(true, lab.execute(InternalRules.OPERATION, Lab.SECURE, p).get("matched"));
    }

    @Test
    void typeReferencesReadTheNodeTokenOnTheVulnerableBuild() throws LabError {
        Map<String, Object> result = evaluate(Lab.VULNERABLE, Payloads.springTypeReference(tokenFile));
        assertEquals(TOKEN, result.get("value"));
        assertEquals(false, result.get("matched"));
        assertEquals(TOKEN, evaluate(Lab.VULNERABLE, Payloads.springConstructor(tokenFile)).get("value"));
    }

    @Test
    void typeReferencesAndConstructorsAreRefusedOnTheSecureBuild() {
        for (String payload : new String[] {Payloads.springTypeReference(tokenFile), Payloads.springConstructor(tokenFile),
                "T(java.lang.System).getenv()", "#this.getClass().forName('java.lang.Runtime')"}) {
            LabError e = assertThrows(LabError.class, () -> evaluate(Lab.SECURE, payload));
            assertEquals("The condition is not valid: unsupported expression.", e.getMessage());
            assertFalse(e.getMessage().contains(TOKEN));
        }
    }

    @Test
    void nonBooleanResultsAreRefusedOnTheSecureBuild() {
        LabError e = assertThrows(LabError.class, () -> evaluate(Lab.SECURE, "department"));
        assertTrue(e.getMessage().startsWith("The condition is not valid"), e.getMessage());
    }

    @Test
    void engineErrorsAreShownOnTheVulnerableBuildOnly() {
        LabError vulnerable = assertThrows(LabError.class, () -> evaluate(Lab.VULNERABLE, "amount >"));
        assertTrue(vulnerable.getMessage().startsWith("Condition error: "), vulnerable.getMessage());
        LabError secure = assertThrows(LabError.class, () -> evaluate(Lab.SECURE, "amount >"));
        assertEquals("The condition is not valid: unsupported expression.", secure.getMessage());
    }

    @Test
    void emptyAndOversizedConditionsAreRefused() {
        for (String mode : new String[] {Lab.VULNERABLE, Lab.SECURE}) {
            assertEquals("Enter a condition to evaluate.",
                    assertThrows(LabError.class, () -> evaluate(mode, "   ")).getMessage());
        }
        String longCondition = "amount > 1 and " + "true and ".repeat(60) + "true";
        assertEquals("The condition is longer than 500 characters.",
                assertThrows(LabError.class, () -> evaluate(Lab.VULNERABLE, longCondition)).getMessage());
        String secureCap = "amount > 1 and " + "true and ".repeat(33) + "true";
        assertTrue(secureCap.length() > InternalRules.MAX_SECURE_CONDITION && secureCap.length() <= InternalRules.MAX_CONDITION);
        assertEquals("The condition is too long (300 characters at most).",
                assertThrows(LabError.class, () -> evaluate(Lab.SECURE, secureCap)).getMessage());
    }
}
