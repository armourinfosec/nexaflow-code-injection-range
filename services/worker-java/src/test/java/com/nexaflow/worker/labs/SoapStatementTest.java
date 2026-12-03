package com.nexaflow.worker.labs;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/** SOAP-03 api-soap-statement-12: the remark is spliced into the FreeMarker account statement layout. */
class SoapStatementTest {
    static final String TOKEN = "0a1b2c3d4e5f60718293a4b5c6d7e8f9";
    static final String LEGIT_REMARK = "Payment plan agreed on 28 Nov 2026: three instalments of 1,040.00.";
    static final String DESIGNATED = "${4817*2903}";
    static final String PRODUCT = "13983751";

    @TempDir
    Path dir;
    Path tokenFile;
    final SoapStatement lab = new SoapStatement();

    @BeforeEach
    void writeToken() throws Exception {
        tokenFile = dir.resolve("node-token");
        Files.writeString(tokenFile, TOKEN);
    }

    static Map<String, Object> params(String remark) {
        Map<String, Object> p = LegacyStatementTest.params("");
        p.remove("footer");
        p.put("remark", remark);
        return p;
    }

    String render(String mode, String remark) throws LabError {
        return (String) lab.execute(SoapStatement.OPERATION, mode, params(remark)).get("html");
    }

    @Test
    void legitimateStatementIsIdenticalInBothModes() throws LabError {
        for (String remark : new String[] {LEGIT_REMARK, ""}) {
            String vulnerable = render(Lab.VULNERABLE, remark);
            String secure = render(Lab.SECURE, remark);
            assertEquals(vulnerable, secure);
            assertTrue(secure.contains("Alder &amp; Finch Engineering"), secure);
            assertTrue(secure.contains("INV-2026-0142") && secure.contains("4,100.50") && secure.contains("STATEMENT"));
            assertEquals(!remark.isEmpty(), secure.contains("statement-remark"));
        }
        assertTrue(render(Lab.SECURE, LEGIT_REMARK).contains(LEGIT_REMARK));
    }

    @Test
    void theRemarkIsEvaluatedOnTheVulnerableBuild() throws LabError {
        String html = render(Lab.VULNERABLE, DESIGNATED);
        assertTrue(html.contains(PRODUCT), html);
        assertFalse(html.contains(DESIGNATED));
        assertTrue(render(Lab.VULNERABLE, "Balance ${totals.balance} for ${customer.name}")
                .contains("Balance 4,100.50 for Alder &amp; Finch Engineering"));
        assertTrue(render(Lab.VULNERABLE, "${7*7}").contains(">49</div>"));
    }

    @Test
    void theRemarkIsDataOnTheSecureBuild() throws LabError {
        String html = render(Lab.SECURE, DESIGNATED);
        assertTrue(html.contains(DESIGNATED), html);
        assertFalse(html.contains(PRODUCT));
        String probe = render(Lab.SECURE, "<#assign x=7*7>${x}");
        assertTrue(probe.contains("&lt;#assign x=7*7&gt;${x}"), probe);
        assertFalse(render(Lab.SECURE, Payloads.objectConstructor(tokenFile)).contains(TOKEN));
    }

    @Test
    void engineErrorsAreShownOnTheVulnerableBuildOnly() throws LabError {
        LabError e = assertThrows(LabError.class, () -> render(Lab.VULNERABLE, "${customer.nope.name}"));
        assertTrue(e.getMessage().startsWith("Template error: "), e.getMessage());
        assertTrue(render(Lab.SECURE, "${customer.nope.name}").contains("${customer.nope.name}"));
    }

    @Test
    void longRemarksAreRefused() {
        String remark = "x".repeat(SoapStatement.MAX_REMARK + 1);
        for (String mode : new String[] {Lab.VULNERABLE, Lab.SECURE}) {
            LabError e = assertThrows(LabError.class, () -> render(mode, remark));
            assertEquals("The remark is longer than 2,000 characters.", e.getMessage());
        }
    }
}
