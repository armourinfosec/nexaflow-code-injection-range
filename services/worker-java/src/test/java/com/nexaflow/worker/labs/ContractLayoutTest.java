package com.nexaflow.worker.labs;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

public class ContractLayoutTest {
    static final String TOKEN = "5f2c0c9e8a7b4d3e9f1a2b3c4d5e6f70";
    static final String LEGIT = """
            <h1>Master Services Agreement ${contract.number}</h1>
            <p>Between ${org.legal_name} ("${org.name}") and ${customer.name?upper_case}.</p>
            <p>Start date: ${contract.start_date}. Term: ${contract.term_months} months.</p>
            <p>Contract value: ${contract.value} ${contract.currency}</p>
            <#if contract.term_months gt 12><p>This agreement renews annually unless terminated.</p></#if>
            """;

    @TempDir
    Path dir;
    Path tokenFile;
    final ContractLayout lab = new ContractLayout();

    @BeforeEach
    void writeToken() throws Exception {
        tokenFile = dir.resolve("node-token");
        Files.writeString(tokenFile, TOKEN);
    }

    public static Map<String, Object> params(String source) {
        Map<String, Object> sample = new LinkedHashMap<>();
        sample.put("customer", Map.of("name", "Holmfirth Building Supplies", "account_number", "KR-10042"));
        sample.put("contract", Map.of("number", "MSA-2026-0107", "start_date", "1 February 2026",
                "term_months", 24, "value", 120000, "currency", "GBP"));
        sample.put("org", Map.of("name", "Kestrel Ridge & Partners", "legal_name", "Kestrel Ridge Distribution Ltd"));
        Map<String, Object> p = new LinkedHashMap<>();
        p.put("source", source);
        p.put("sample", sample);
        return p;
    }

    String preview(String mode, String source) throws LabError {
        return (String) lab.execute(ContractLayout.OPERATION, mode, params(source)).get("html");
    }

    @Test
    void legitimateLayoutRendersTheSameInBothModes() throws LabError {
        String vulnerable = preview(Lab.VULNERABLE, LEGIT);
        String secure = preview(Lab.SECURE, LEGIT);
        assertEquals(vulnerable, secure);
        assertTrue(secure.contains("HOLMFIRTH BUILDING SUPPLIES"));
        assertTrue(secure.contains("MSA-2026-0107"));
        assertTrue(secure.contains("120,000 GBP"));
        assertTrue(secure.contains("renews annually"));
        assertTrue(secure.contains("(\"Kestrel Ridge &amp; Partners\")"), "output is HTML-escaped in both modes");
    }

    @Test
    void objectConstructorReadsTheNodeTokenOnTheVulnerableBuild() throws LabError {
        assertTrue(preview(Lab.VULNERABLE, Payloads.objectConstructor(tokenFile)).contains(TOKEN));
    }

    @Test
    void objectConstructorIsRefusedOnTheSecureBuild() {
        LabError e = assertThrows(LabError.class, () -> preview(Lab.SECURE, Payloads.objectConstructor(tokenFile)));
        assertFalse(e.getMessage().contains(TOKEN));
        assertTrue(e.getMessage().startsWith("The layout could not be rendered"));
    }

    @Test
    void executeRouteAlsoWorksOnTheVulnerableBuildOnly() throws LabError {
        assertTrue(preview(Lab.VULNERABLE, Payloads.execute(tokenFile)).contains(TOKEN));
        assertThrows(LabError.class, () -> preview(Lab.SECURE, Payloads.execute(tokenFile)));
    }

    @Test
    void apiBuiltInExposesJavaObjectsOnTheVulnerableBuildOnly() throws LabError {
        assertTrue(preview(Lab.VULNERABLE, Payloads.API_PROBE).contains("java.util.LinkedHashMap"));
        assertThrows(LabError.class, () -> preview(Lab.SECURE, Payloads.API_PROBE));
    }

    @Test
    void vulnerableErrorsShowTheEngineMessageAndSecureErrorsAreGeneric() {
        LabError vulnerable = assertThrows(LabError.class, () -> preview(Lab.VULNERABLE, "${customer.name"));
        assertTrue(vulnerable.getMessage().startsWith("Template error: "), vulnerable.getMessage());
        LabError secure = assertThrows(LabError.class, () -> preview(Lab.SECURE, "<p>\n${customer.missing_field}</p>"));
        assertEquals("The layout could not be rendered (line 2).", secure.getMessage());
    }

    @Test
    void limitsApplyInBothModes() {
        String huge = "x".repeat(ContractLayout.MAX_SOURCE + 1);
        assertThrows(LabError.class, () -> preview(Lab.VULNERABLE, huge));
        assertThrows(LabError.class, () -> preview(Lab.SECURE, huge));
        String flood = "<#list 1..20000 as i>0123456789</#list>";
        LabError e = assertThrows(LabError.class, () -> preview(Lab.VULNERABLE, flood));
        assertTrue(e.getMessage().contains("64 KB"));
        assertThrows(LabError.class, () -> preview(Lab.SECURE, flood));
    }
}
