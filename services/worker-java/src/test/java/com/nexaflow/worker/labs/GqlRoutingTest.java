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

/** GQL-07 api-gql-approval-mutation: the simulateRoute condition is evaluated with SpEL. */
class GqlRoutingTest {
    static final String TOKEN = "8f9e0d1c2b3a49586776a5b4c3d2e1f0";

    @TempDir
    Path dir;
    Path tokenFile;
    final GqlRouting lab = new GqlRouting();

    @BeforeEach
    void writeToken() throws Exception {
        tokenFile = dir.resolve("node-token");
        Files.writeString(tokenFile, TOKEN);
    }

    static Map<String, Object> params(String condition) {
        Map<String, Object> request = new LinkedHashMap<>();
        request.put("number", "PR-SIM-0318");
        request.put("amount", 32000);
        request.put("currency", "GBP");
        request.put("department", "Finance");
        request.put("category", "Professional services");
        request.put("requester", "Priya Raman");
        Map<String, Object> p = new LinkedHashMap<>();
        p.put("condition", condition);
        p.put("request", request);
        return p;
    }

    Map<String, Object> simulate(String mode, String condition) throws LabError {
        return lab.execute(GqlRouting.OPERATION, mode, params(condition));
    }

    @ParameterizedTest
    @CsvSource(delimiter = '|', value = {
            "amount > 25000 and department == 'Finance'|true",
            "category == 'IT Hardware' or amount >= 100000|false",
            "currency == 'GBP' and requester matches 'Priya .*'|true",
            "number != null and amount < 5000|false"})
    void legitimateConditionsGiveTheSameAnswerInBothModes(String condition, boolean expected) throws LabError {
        Map<String, Object> vulnerable = simulate(Lab.VULNERABLE, condition);
        Map<String, Object> secure = simulate(Lab.SECURE, condition);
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
        for (String mode : new String[] {Lab.VULNERABLE, Lab.SECURE}) {
            assertEquals(true, lab.execute(GqlRouting.OPERATION, mode, p).get("matched"));
        }
    }

    @Test
    void typeReferencesReadTheNodeTokenOnTheVulnerableBuild() throws LabError {
        Map<String, Object> result = simulate(Lab.VULNERABLE, Payloads.springTypeReference(tokenFile));
        assertEquals(TOKEN, result.get("value"));
        assertEquals(false, result.get("matched"));
        assertEquals(TOKEN, simulate(Lab.VULNERABLE, Payloads.springConstructor(tokenFile)).get("value"));
    }

    @Test
    void typeReferencesAndConstructorsAreRefusedOnTheSecureBuild() {
        for (String payload : new String[] {Payloads.springTypeReference(tokenFile), Payloads.springConstructor(tokenFile),
                "T(java.lang.System).getenv()", "#this.getClass().forName('java.lang.Runtime')"}) {
            LabError e = assertThrows(LabError.class, () -> simulate(Lab.SECURE, payload), payload);
            assertEquals("The condition is not valid: unsupported expression.", e.getMessage());
            assertFalse(e.getMessage().contains(TOKEN));
        }
    }

    @Test
    void nonBooleanResultsAreRefusedOnTheSecureBuild() throws LabError {
        Map<String, Object> vulnerable = simulate(Lab.VULNERABLE, "department");
        assertEquals("Finance", vulnerable.get("value"));
        assertEquals(false, vulnerable.get("matched"));
        LabError e = assertThrows(LabError.class, () -> simulate(Lab.SECURE, "department"));
        assertTrue(e.getMessage().startsWith("The condition is not valid"), e.getMessage());
        assertEquals("The condition is not valid: it must evaluate to true or false.",
                assertThrows(LabError.class, () -> simulate(Lab.SECURE, "null")).getMessage());
    }

    @Test
    void engineErrorsAreShownOnTheVulnerableBuildOnly() {
        LabError vulnerable = assertThrows(LabError.class, () -> simulate(Lab.VULNERABLE, "amount >"));
        assertTrue(vulnerable.getMessage().startsWith("Condition error: "), vulnerable.getMessage());
        LabError secure = assertThrows(LabError.class, () -> simulate(Lab.SECURE, "amount >"));
        assertEquals("The condition is not valid: unsupported expression.", secure.getMessage());
    }

    @Test
    void emptyAndOversizedConditionsAreRefused() throws LabError {
        for (String mode : new String[] {Lab.VULNERABLE, Lab.SECURE}) {
            assertEquals("Enter a condition to evaluate.",
                    assertThrows(LabError.class, () -> simulate(mode, "   ")).getMessage());
        }
        String longCondition = "amount > 1 and " + "true and ".repeat(60) + "true";
        assertTrue(longCondition.length() > GqlRouting.MAX_CONDITION);
        assertEquals("The condition is longer than 500 characters.",
                assertThrows(LabError.class, () -> simulate(Lab.VULNERABLE, longCondition)).getMessage());
        assertEquals("The condition is too long (300 characters at most).",
                assertThrows(LabError.class, () -> simulate(Lab.SECURE, longCondition)).getMessage());
        String secureCap = "amount > 1 and " + "true and ".repeat(53) + "true";
        assertTrue(secureCap.length() > GqlRouting.MAX_SECURE_CONDITION && secureCap.length() <= GqlRouting.MAX_CONDITION);
        assertEquals(true, simulate(Lab.VULNERABLE, secureCap).get("matched"));
        assertEquals("The condition is too long (300 characters at most).",
                assertThrows(LabError.class, () -> simulate(Lab.SECURE, secureCap)).getMessage());
    }
}
