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

class ApprovalConditionTest {
    static final String TOKEN = "0a1b2c3d4e5f60718293a4b5c6d7e8f9";

    @TempDir
    Path dir;
    Path tokenFile;
    final ApprovalCondition lab = new ApprovalCondition();

    @BeforeEach
    void writeToken() throws Exception {
        tokenFile = dir.resolve("node-token");
        Files.writeString(tokenFile, TOKEN);
    }

    static Map<String, Object> params(String condition) {
        Map<String, Object> request = new LinkedHashMap<>();
        request.put("amount", 32500);
        request.put("currency", "GBP");
        request.put("department", "Finance");
        request.put("costCenter", "FIN-210");
        request.put("vendor", "Brightline Office Interiors");
        request.put("category", "Facilities");
        request.put("requester", "grace.ito");
        Map<String, Object> p = new LinkedHashMap<>();
        p.put("condition", condition);
        p.put("request", request);
        return p;
    }

    Map<String, Object> test(String mode, String condition) throws LabError {
        return lab.execute(ApprovalCondition.OPERATION, mode, params(condition));
    }

    @ParameterizedTest
    @CsvSource(delimiter = '|', value = {
            "amount > 25000 and department == 'Finance'|true",
            "category == 'IT Hardware' or amount >= 100000|false",
            "costCenter matches 'FIN-.*'|true",
            "vendor != null and amount < 5000|false"})
    void legitimateConditionsGiveTheSameAnswerInBothModes(String condition, boolean expected) throws LabError {
        Map<String, Object> vulnerable = test(Lab.VULNERABLE, condition);
        Map<String, Object> secure = test(Lab.SECURE, condition);
        assertEquals(vulnerable, secure);
        assertEquals(expected, secure.get("matched"));
        assertEquals(expected, secure.get("value"));
    }

    @Test
    void typeReferencesReadTheNodeTokenOnTheVulnerableBuild() throws LabError {
        Map<String, Object> result = test(Lab.VULNERABLE, Payloads.springTypeReference(tokenFile));
        assertEquals(TOKEN, result.get("value"));
        assertEquals(false, result.get("matched"));
        assertEquals(TOKEN, test(Lab.VULNERABLE, Payloads.springConstructor(tokenFile)).get("value"));
    }

    @Test
    void typeReferencesAndConstructorsAreRefusedOnTheSecureBuild() {
        for (String payload : new String[] {Payloads.springTypeReference(tokenFile), Payloads.springConstructor(tokenFile)}) {
            LabError e = assertThrows(LabError.class, () -> test(Lab.SECURE, payload));
            assertEquals("The condition is not valid: unsupported expression.", e.getMessage());
            assertFalse(e.getMessage().contains(TOKEN));
        }
    }

    @Test
    void secureBuildOnlyAcceptsBooleanConditionsOfLimitedLength() {
        assertThrows(LabError.class, () -> test(Lab.SECURE, "department"));
        assertThrows(LabError.class, () -> test(Lab.SECURE, "amount > 1 and " + "amount > 1 and ".repeat(25) + "true"));
        assertThrows(LabError.class, () -> test(Lab.SECURE, "department = 'IT'"), "no assignment");
    }

    @Test
    void vulnerableErrorsShowTheEngineMessage() {
        LabError e = assertThrows(LabError.class, () -> test(Lab.VULNERABLE, "amount >"));
        assertTrue(e.getMessage().startsWith("Condition error: "), e.getMessage());
        assertThrows(LabError.class, () -> test(Lab.VULNERABLE, "x".repeat(501)));
    }
}
