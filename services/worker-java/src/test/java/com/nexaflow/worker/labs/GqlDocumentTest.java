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

/** GQL-06 api-gql-nested-layout: the preview's layout argument is rendered by an unrestricted FreeMarker engine. */
class GqlDocumentTest {
    static final String TOKEN = "c4d5e6f708192a3b4c5d6e7f8091a2b3";
    static final String BODY = """
            Dear ${customer.contact_name},

            Thank you for renewing your supply agreement with ${sender.company}. Your account team in ${customer.city}
            will confirm the delivery windows for the coming quarter.

            Kind regards,
            ${sender.full_name}""";
    static final String CUSTOM = "<h1>${document.title}</h1>${document.body_html?no_esc}<p>${customer.name}</p>"
            + "<ul><#list [customer.city, customer.postcode, customer.country] as line><li>${line?upper_case}</li></#list></ul>"
            + "<small>${document.id}</small>";

    @TempDir
    Path dir;
    Path tokenFile;
    final GqlDocument lab = new GqlDocument();

    @BeforeEach
    void writeToken() throws Exception {
        tokenFile = dir.resolve("node-token");
        Files.writeString(tokenFile, TOKEN);
    }

    static Map<String, Object> params(Object id, String body, String layout) {
        Map<String, Object> document = new LinkedHashMap<>();
        document.put("id", id);
        document.put("title", "Supply agreement renewal");
        document.put("status", "Sent");
        document.put("body", body);
        Map<String, Object> p = new LinkedHashMap<>();
        p.put("document", document);
        p.put("customer", Map.of("name", "Alder & Finch Engineering", "account_number", "KRD-10053",
                "contact_name", "Joanne Pryce", "address_line1", "63 Albion Street", "city", "Edinburgh",
                "postcode", "EH24 1DB", "country", "United Kingdom"));
        p.put("sender", Map.of("full_name", "Aisha Khan", "title", "Customer Success Manager",
                "company", "Kestrel Ridge Distribution Ltd", "email", "aisha.khan@kestrelridge.example"));
        p.put("org", Map.of("name", "Kestrel Ridge Distribution", "legal_name", "Kestrel Ridge Distribution Ltd",
                "address", "Unit 7, Harrowgate Business Park, Leeds LS12 6DP"));
        p.put("today", "3 December 2026");
        if (layout != null) {
            p.put("layout", layout);
        }
        return p;
    }

    /** The inline form: a single expression, so it fits in a GraphQL string argument as it is. */
    static String inlineObjectConstructor(Path file) {
        return "${\"freemarker.template.utility.ObjectConstructor\"?new()(\"java.util.Scanner\", "
                + "\"freemarker.template.utility.ObjectConstructor\"?new()(\"java.io.File\", \"" + file + "\")).next()}";
    }

    Map<String, Object> preview(String mode, String body, String layout) throws LabError {
        return lab.execute(GqlDocument.OPERATION, mode, params("DOC-2026-0187", body, layout));
    }

    String html(String mode, String layout) throws LabError {
        return (String) preview(mode, BODY, layout).get("html");
    }

    @Test
    void theBuiltInLayoutIsIdenticalInBothModes() throws LabError {
        for (String layout : new String[] {null, "", "  \n "}) {
            Map<String, Object> vulnerable = preview(Lab.VULNERABLE, BODY, layout);
            Map<String, Object> secure = preview(Lab.SECURE, BODY, layout);
            assertEquals(vulnerable, secure, String.valueOf(layout));
            assertEquals("Supply agreement renewal", secure.get("title"));
            String html = (String) secure.get("html");
            assertTrue(html.contains("<p>Dear Joanne Pryce,</p>\n<p>Thank you for renewing your supply agreement with "
                    + "Kestrel Ridge Distribution Ltd. Your account team in Edinburgh<br>will confirm"), html);
            assertTrue(html.contains("<p>Kind regards,<br>Aisha Khan</p>"), html);
            assertTrue(html.contains("Alder &amp; Finch Engineering") && html.contains("KRD-10053"), html);
            assertTrue(html.contains("DOC-2026-0187") && html.contains("3 December 2026"), html);
            assertTrue(html.contains("Unit 7, Harrowgate Business Park, Leeds LS12 6DP"), html);
        }
    }

    @Test
    void aCustomLayoutIsIdenticalInBothModes() throws LabError {
        Map<String, Object> p = params(18764, BODY, CUSTOM);
        String vulnerable = (String) lab.execute(GqlDocument.OPERATION, Lab.VULNERABLE, p).get("html");
        String secure = (String) lab.execute(GqlDocument.OPERATION, Lab.SECURE, p).get("html");
        assertEquals(vulnerable, secure);
        assertTrue(secure.startsWith("<h1>Supply agreement renewal</h1><p>Dear Joanne Pryce,</p>\n<p>Thank you"), secure);
        assertTrue(secure.contains("<p>Alder &amp; Finch Engineering</p>"), "output is HTML-escaped in both modes");
        assertTrue(secure.contains("<li>EDINBURGH</li><li>EH24 1DB</li><li>UNITED KINGDOM</li>"), secure);
        assertTrue(secure.endsWith("<small>18764</small>"), secure);
    }

    @Test
    void theDocumentTextIsNeverTemplateCode() throws LabError {
        String body = "Reference ${7*7} <#assign x=1>${\"a\"?upper_case} ${customer.api_key} for ${customer.name}\n\n"
                + inlineObjectConstructor(tokenFile) + "\n\n" + Payloads.objectConstructor(tokenFile);
        for (String layout : new String[] {"", CUSTOM}) {
            String vulnerable = (String) preview(Lab.VULNERABLE, body, layout).get("html");
            String secure = (String) preview(Lab.SECURE, body, layout).get("html");
            assertEquals(vulnerable, secure);
            for (String html : new String[] {vulnerable, secure}) {
                assertTrue(html.contains("<p>Reference ${7*7} &lt;#assign x=1&gt;${\"a\"?upper_case} ${customer.api_key} "
                        + "for Alder &amp; Finch Engineering</p>"), html);
                assertTrue(html.contains("&lt;#assign oc=\"freemarker.template.utility.ObjectConstructor\"?new()&gt;"), html);
                assertFalse(html.contains("Reference 49"), html);
                assertFalse(html.contains(TOKEN), html);
            }
        }
    }

    @Test
    void theLayoutIsTemplateCodeOnTheVulnerableBuild() throws LabError {
        assertTrue(html(Lab.VULNERABLE, "<p>${7*7}</p>").contains("<p>49</p>"));
        String inline = html(Lab.VULNERABLE, inlineObjectConstructor(tokenFile));
        assertEquals(TOKEN, inline);
        assertTrue(html(Lab.VULNERABLE, Payloads.objectConstructor(tokenFile)).contains(TOKEN));
        assertTrue(html(Lab.VULNERABLE, Payloads.execute(tokenFile)).contains(TOKEN));
        assertTrue(html(Lab.VULNERABLE, Payloads.API_PROBE).contains("java.util.LinkedHashMap"));
        LabError e = assertThrows(LabError.class, () -> html(Lab.VULNERABLE, "${"));
        assertTrue(e.getMessage().startsWith("Template error: "), e.getMessage());
    }

    @Test
    void theLayoutIsRenderedOnALockedDownEngineOnTheSecureBuild() throws LabError {
        assertTrue(html(Lab.SECURE, "<p>${7*7}</p>").contains("<p>49</p>"), "writing layouts is still the feature");
        for (String payload : new String[] {inlineObjectConstructor(tokenFile), Payloads.objectConstructor(tokenFile),
                Payloads.execute(tokenFile), Payloads.API_PROBE, "${"}) {
            LabError e = assertThrows(LabError.class, () -> html(Lab.SECURE, payload), payload);
            assertEquals("The layout could not be rendered.", e.getMessage());
            assertFalse(e.getMessage().contains(TOKEN));
        }
    }

    @Test
    void limitsApplyInBothModes() throws LabError {
        for (String mode : new String[] {Lab.VULNERABLE, Lab.SECURE}) {
            LabError e = assertThrows(LabError.class, () -> html(mode, "x".repeat(GqlDocument.MAX_LAYOUT + 1)));
            assertEquals("The layout is longer than 20,000 characters.", e.getMessage());
            assertEquals("x".repeat(GqlDocument.MAX_LAYOUT), html(mode, "x".repeat(GqlDocument.MAX_LAYOUT)));
        }
        String flood = "<#list 1..20000 as i>0123456789</#list>";
        LabError vulnerable = assertThrows(LabError.class, () -> html(Lab.VULNERABLE, flood));
        assertTrue(vulnerable.getMessage().contains("The document is larger than 64 KB."), vulnerable.getMessage());
        LabError secure = assertThrows(LabError.class, () -> html(Lab.SECURE, flood));
        assertEquals("The layout could not be rendered.", secure.getMessage());
    }
}
