package com.nexaflow.worker.labs;

import org.junit.jupiter.api.Test;

import java.util.LinkedHashMap;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

public class DocumentExportTest {
    public static final String LETTER = """
            Dear ${customer.contact_name},

            Thank you for renewing your supply agreement with ${sender.company}. Your account team in ${customer.city} \
            will contact you this week to confirm delivery windows for the coming quarter.

            Kind regards,
            ${sender.full_name}
            ${sender.title}""";

    final DocumentExport lab = new DocumentExport();

    static Map<String, Object> model() {
        Map<String, Object> model = new LinkedHashMap<>();
        model.put("title", "Supply agreement renewal");
        model.put("today", "1 December 2026");
        model.put("customer", Map.of("name", "Holmfirth Building Supplies", "contact_name", "Joanne Pryce",
                "address_line1", "14 Mill Lane", "city", "Huddersfield", "postcode", "HD9 3AA",
                "country", "United Kingdom"));
        model.put("sender", Map.of("full_name", "Aisha Khan", "title", "Customer Success Manager",
                "company", "Kestrel Ridge Distribution Ltd", "email", "aisha.khan@kestrelridge.example"));
        return model;
    }

    public static Map<String, Object> params(String body) {
        Map<String, Object> p = new LinkedHashMap<>(model());
        p.remove("today");
        p.put("body", body);
        return p;
    }

    static long timeMs(Runnable r) {
        long t = System.nanoTime();
        r.run();
        return (System.nanoTime() - t) / 1_000_000;
    }

    @Test
    void legitimateLetterExportsIdenticallyInBothModes() throws LabError {
        String vulnerable = DocumentExport.renderVulnerable(LETTER, model());
        String secure = DocumentExport.renderSecure(LETTER, model());
        assertEquals(vulnerable, secure);
        assertTrue(secure.contains("Dear Joanne Pryce,"));
        assertTrue(secure.contains("in Huddersfield will contact you"));
        Map<String, Object> a = lab.execute(DocumentExport.OPERATION, Lab.VULNERABLE, params(LETTER));
        Map<String, Object> b = lab.execute(DocumentExport.OPERATION, Lab.SECURE, params(LETTER));
        assertEquals(a, b);
        assertTrue((Integer) a.get("size_bytes") > 1000);
        assertEquals(1, a.get("page_count"));
        assertEquals(2, a.size(), "only size and page count are returned, never the content");
    }

    @Test
    void bodyIsEvaluatedAsTemplateCodeOnTheVulnerableBuildOnly() throws LabError {
        String body = "Reference: <#list 1..3 as i>[${i}]</#list>";
        assertTrue(DocumentExport.renderVulnerable(body, model()).contains("Reference: [1][2][3]"));
        String secure = DocumentExport.renderSecure(body, model());
        assertTrue(secure.contains("Reference: &lt;#list 1..3 as i&gt;[${i}]&lt;/#list&gt;"), secure);
    }

    @Test
    void unknownMergeFieldsStayLiteralOnTheSecureBuild() throws LabError {
        String secure = DocumentExport.renderSecure("Key: ${customer.api_key} ${7*7}", model());
        assertTrue(secure.contains("Key: ${customer.api_key} ${7*7}"));
    }

    @Test
    void controlledDelayIsObservableOnTheVulnerableBuildAndAbsentOnTheSecureBuild() throws LabError {
        Map<String, Object> legit = params(LETTER);
        Map<String, Object> delay = params(LETTER + "\n" + Payloads.EXPORT_DELAY);
        for (int i = 0; i < 3; i++) {   // warm up like the executor does
            lab.execute(DocumentExport.OPERATION, Lab.VULNERABLE, legit);
        }
        long baseline = timeMs(() -> run(Lab.VULNERABLE, legit));
        long slow = timeMs(() -> run(Lab.VULNERABLE, delay));
        long secure = timeMs(() -> run(Lab.SECURE, delay));
        assertTrue(baseline < 500, "legitimate export took " + baseline + " ms");
        assertTrue(slow >= 500 && slow >= 10 * Math.max(baseline, 20), "delay export took " + slow + " ms");
        assertTrue(secure < 500, "secure export of the delay payload took " + secure + " ms");
    }

    @Test
    void limitsAndEmptyBodies() {
        assertThrows(LabError.class, () -> lab.execute(DocumentExport.OPERATION, Lab.SECURE, params(" ")));
        String huge = "x".repeat(DocumentExport.MAX_BODY + 1);
        assertThrows(LabError.class, () -> lab.execute(DocumentExport.OPERATION, Lab.VULNERABLE, params(huge)));
        LabError e = assertThrows(LabError.class,
                () -> lab.execute(DocumentExport.OPERATION, Lab.VULNERABLE, params("${customer.name")));
        assertTrue(e.getMessage().startsWith("Template error: "));
        LabError f = assertThrows(LabError.class, () -> lab.execute(DocumentExport.OPERATION, Lab.VULNERABLE,
                params("<#list 1..2000000 as i>0123456789</#list>")));
        assertTrue(f.getMessage().contains("4 MB"));
        assertFalse(f.getMessage().isBlank());
    }

    private void run(String mode, Map<String, Object> p) {
        try {
            lab.execute(DocumentExport.OPERATION, mode, p);
        } catch (LabError e) {
            throw new AssertionError(e.getMessage());
        }
    }
}
