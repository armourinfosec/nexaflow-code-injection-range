package com.nexaflow.worker.labs;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/** REST-03 api-rest-legacy-statement: the v1 footer is spliced into the FreeMarker statement layout. */
class LegacyStatementTest {
    static final String TOKEN = "9c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f";
    static final String LEGIT_FOOTER = "Questions about this statement? Call accounts on +44 113 496 0712.";
    static final String DESIGNATED = "${4817*2903}";
    static final String PRODUCT = "13983751";

    @TempDir
    Path dir;
    Path tokenFile;
    final LegacyStatement lab = new LegacyStatement();

    @BeforeEach
    void writeToken() throws Exception {
        tokenFile = dir.resolve("node-token");
        Files.writeString(tokenFile, TOKEN);
    }

    static Map<String, Object> params(String footer) {
        Map<String, Object> statement = new LinkedHashMap<>();
        statement.put("customer", Map.of("account_number", "KRD-10053", "name", "Alder & Finch Engineering",
                "address_line1", "63 Albion Street", "city", "Edinburgh", "postcode", "EH24 1DB", "country", "GB",
                "billing_email", "accounts@alderfinchengineering.example"));
        statement.put("period", Map.of("from", "01 Jun 2026", "to", "30 Nov 2026"));
        statement.put("currency", "GBP");
        statement.put("invoices", List.of(
                Map.of("number", "INV-2026-0101", "issue_date", "01 Sep 2026", "due_date", "16 Oct 2026",
                        "status", "overdue", "total", "4,120.00", "paid", "1,000.00", "balance", "3,120.00"),
                Map.of("number", "INV-2026-0142", "issue_date", "03 Nov 2026", "due_date", "18 Dec 2026",
                        "status", "sent", "total", "980.50", "paid", "0.00", "balance", "980.50")));
        statement.put("totals", Map.of("invoiced", "5,100.50", "paid", "1,000.00", "balance", "4,100.50"));
        statement.put("org", Map.of("name", "Kestrel Ridge Distribution", "legal_name", "Kestrel Ridge Distribution Ltd",
                "address", "Unit 7, Harrowgate Business Park, Leeds LS12 6DP", "vat_number", "GB 284 6631 09",
                "support_email", "support@kestrelridge.example"));
        Map<String, Object> p = new LinkedHashMap<>();
        p.put("statement", statement);
        p.put("footer", footer);
        return p;
    }

    String render(String mode, String footer) throws LabError {
        return (String) lab.execute(LegacyStatement.OPERATION, mode, params(footer)).get("html");
    }

    @Test
    void legitimateStatementIsIdenticalInBothModes() throws LabError {
        for (String footer : new String[] {LEGIT_FOOTER, ""}) {
            String vulnerable = render(Lab.VULNERABLE, footer);
            String secure = render(Lab.SECURE, footer);
            assertEquals(vulnerable, secure);
            assertTrue(secure.contains("Alder &amp; Finch Engineering"), secure);
            assertTrue(secure.contains("INV-2026-0142") && secure.contains("4,100.50"));
            assertTrue(secure.contains("GB 284 6631 09"));
            assertEquals(!footer.isEmpty(), secure.contains("statement-footer"));
        }
        assertTrue(render(Lab.SECURE, LEGIT_FOOTER).contains(LEGIT_FOOTER));
    }

    @Test
    void theFooterIsEvaluatedOnTheVulnerableBuild() throws LabError {
        String html = render(Lab.VULNERABLE, DESIGNATED);
        assertTrue(html.contains(PRODUCT), html);
        assertFalse(html.contains(DESIGNATED));
        assertTrue(render(Lab.VULNERABLE, "Dear ${customer.name}").contains("Dear Alder &amp; Finch Engineering"));
    }

    @Test
    void theFooterIsDataOnTheSecureBuild() throws LabError {
        String html = render(Lab.SECURE, DESIGNATED);
        assertTrue(html.contains(DESIGNATED), html);
        assertFalse(html.contains(PRODUCT));
        String markup = render(Lab.SECURE, "<#assign x=7*7>${x}<b>bold</b>");
        assertTrue(markup.contains("&lt;#assign x=7*7&gt;${x}&lt;b&gt;bold&lt;/b&gt;"), markup);
        assertFalse(markup.contains("49"));
    }

    @Test
    void objectConstructionIsInertOnTheSecureBuild() throws LabError {
        String payload = Payloads.objectConstructor(tokenFile);
        String html = render(Lab.SECURE, payload);
        assertFalse(html.contains(TOKEN), html);
        assertTrue(html.contains("ObjectConstructor"), html);
    }

    @Test
    void engineErrorsAreShownOnTheVulnerableBuildOnly() throws LabError {
        LabError e = assertThrows(LabError.class, () -> render(Lab.VULNERABLE, "${customer.nope.name}"));
        assertTrue(e.getMessage().startsWith("Template error: "), e.getMessage());
        assertTrue(render(Lab.SECURE, "${customer.nope.name}").contains("${customer.nope.name}"));
    }

    @Test
    void longFootersAreRefused() {
        String footer = "x".repeat(LegacyStatement.MAX_FOOTER + 1);
        for (String mode : new String[] {Lab.VULNERABLE, Lab.SECURE}) {
            LabError e = assertThrows(LabError.class, () -> render(mode, footer));
            assertEquals("The footer is longer than 2,000 characters.", e.getMessage());
        }
    }

    @Test
    void aMissingStatementStillRenders() throws LabError {
        for (String mode : new String[] {Lab.VULNERABLE, Lab.SECURE}) {
            String html = (String) lab.execute(LegacyStatement.OPERATION, mode, Map.of("footer", "Thanks")).get("html");
            assertTrue(html.contains("No invoices in this period.") && html.contains("Thanks"), mode);
        }
    }
}
