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

/** SOAP-07 api-soap-clause-wsse: the WS-Security username is spliced into the FreeMarker clause. */
class SoapClauseTest {
    static final String TOKEN = "f0e1d2c3b4a5968778695a4b3c2d1e0f";
    static final String NAME = "Tom Becker";

    @TempDir
    Path dir;
    Path tokenFile;
    final SoapClause lab = new SoapClause();

    @BeforeEach
    void writeToken() throws Exception {
        tokenFile = dir.resolve("node-token");
        Files.writeString(tokenFile, TOKEN);
    }

    static Map<String, Object> params(String clause, String signatory) {
        Map<String, Object> p = new LinkedHashMap<>();
        p.put("clause", clause);
        p.put("signatory", signatory);
        p.put("customer", Map.of("name", "Alder & Finch Engineering", "account_number", "KRD-10053",
                "address_line1", "63 Albion Street", "city", "Edinburgh", "postcode", "EH24 1DB"));
        p.put("contract", Map.of("number", "MSA-10053-26", "start_date", "17 Dec 2026", "term_months", 24,
                "value", "144,000.00", "currency", "GBP", "payment_days", 45));
        p.put("org", Map.of("name", "Kestrel Ridge Distribution", "legal_name", "Kestrel Ridge Distribution Ltd",
                "address", "Unit 7, Harrowgate Business Park, Leeds LS12 6DP"));
        p.put("generated_on", "03 Dec 2026");
        return p;
    }

    /** The inline form: no markup, so it fits in a WS-Security Username element as it is. */
    static String inlineObjectConstructor(Path file) {
        return "${\"freemarker.template.utility.ObjectConstructor\"?new()(\"java.util.Scanner\", "
                + "\"freemarker.template.utility.ObjectConstructor\"?new()(\"java.io.File\", \"" + file + "\")).next()}";
    }

    String render(String mode, String clause, String signatory) throws LabError {
        return (String) lab.execute(SoapClause.OPERATION, mode, params(clause, signatory)).get("html");
    }

    @Test
    void everyClauseIsIdenticalInBothModes() throws LabError {
        for (String key : SoapClause.CLAUSES.keySet()) {
            String vulnerable = render(Lab.VULNERABLE, key, NAME);
            String secure = render(Lab.SECURE, key, NAME);
            assertEquals(vulnerable, secure, key);
            assertTrue(secure.contains("Prepared by Tom Becker"), secure);
            assertTrue(secure.contains("MSA-10053-26") && secure.contains("Alder &amp; Finch Engineering"), key);
        }
        String terms = render(Lab.SECURE, "payment-terms", NAME);
        assertTrue(terms.contains("7. Payment terms") && terms.contains("within 45 days"), terms);
        assertTrue(render(Lab.SECURE, "limitation-of-liability", NAME).contains("GBP 144,000.00"));
    }

    @Test
    void theUsernameIsTemplateCodeOnTheVulnerableBuild() throws LabError {
        assertTrue(render(Lab.VULNERABLE, "payment-terms", "${7*7}").contains("Prepared by 49"));
        assertTrue(render(Lab.VULNERABLE, "payment-terms", "${customer.name?upper_case}")
                .contains("Prepared by ALDER &amp; FINCH ENGINEERING"));
        String inline = render(Lab.VULNERABLE, "payment-terms", inlineObjectConstructor(tokenFile));
        assertTrue(inline.contains("Prepared by " + TOKEN), inline);
        assertTrue(render(Lab.VULNERABLE, "confidentiality", Payloads.objectConstructor(tokenFile)).contains(TOKEN));
        LabError e = assertThrows(LabError.class, () -> render(Lab.VULNERABLE, "payment-terms", "${"));
        assertTrue(e.getMessage().startsWith("Template error: "), e.getMessage());
    }

    @Test
    void theUsernameIsDataOnTheSecureBuild() throws LabError {
        for (String payload : new String[] {inlineObjectConstructor(tokenFile), Payloads.objectConstructor(tokenFile),
                Payloads.execute(tokenFile), "${7*7}", "${"}) {
            String html = render(Lab.SECURE, "payment-terms", payload);
            assertFalse(html.contains(TOKEN), html);
            assertFalse(html.contains("Prepared by 49"));
        }
        assertTrue(render(Lab.SECURE, "payment-terms", "${7*7}").contains("Prepared by ${7*7}"));
        assertTrue(render(Lab.SECURE, "payment-terms", "<b>Tom</b>").contains("Prepared by &lt;b&gt;Tom&lt;/b&gt;"));
    }

    @Test
    void unknownClausesAndBadNamesAreRefused() {
        for (String mode : new String[] {Lab.VULNERABLE, Lab.SECURE}) {
            assertEquals("Unknown clause.", assertThrows(LabError.class, () -> render(mode, "indemnity", NAME)).getMessage());
            assertEquals("The clause needs the name of the person who prepared it.",
                    assertThrows(LabError.class, () -> render(mode, "payment-terms", "  ")).getMessage());
            assertEquals("The name is longer than 500 characters.",
                    assertThrows(LabError.class, () -> render(mode, "payment-terms", "x".repeat(501))).getMessage());
        }
    }
}
