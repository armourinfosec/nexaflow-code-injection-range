package com.nexaflow.worker.labs;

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

/**
 * GQL-VH-01 api-gql-vh-square-syntax: a layout imported with the square-bracket syntax is rendered as a FreeMarker
 * template with [=...] interpolations, which a filter for ${ and <# never sees.
 */
class VhLayoutSyntaxTest {
    static final String TOKEN = "5e0f2b7c9d1a4e8f6b3c0a2d4f6e8b1c";
    static final String WRAP_OPEN = "<div class=\"nf-layout-preview\">";
    static final String STANDARD_BODY = "<h1>{document.title}</h1><p>Dear {customer.contact_name},</p>"
            + "<p>{customer.name} · {org.legal_name}</p>";
    static final String SQUARE_BODY = "<h1>[=document.title]</h1><p>{customer.name}</p>";
    static final String SQUARE_PRODUCT = "[= 4817 * 2903 ]";

    @TempDir
    Path dir;
    final VhLayoutSyntax lab = new VhLayoutSyntax();

    static Map<String, Object> params(String syntax, String body) {
        Map<String, Object> customer = new LinkedHashMap<>();
        customer.put("name", "Hart & Sons <Logistics> Ltd");
        customer.put("account_number", "KRD-10442");
        customer.put("contact_name", "Dana O'Neill");
        customer.put("city", "Leeds");
        customer.put("country", "United Kingdom");
        Map<String, Object> p = new LinkedHashMap<>();
        p.put("body", body);
        p.put("syntax", syntax);
        p.put("customer", customer);
        p.put("document", Map.of("title", "Account statement \"March\"", "reference", "ST-2026-0311",
                "date", "31 March 2026"));
        p.put("sender", Map.of("full_name", "Priya Raman", "title", "Credit controller", "company", "Kestrel Ridge"));
        p.put("org", Map.of("name", "Kestrel Ridge", "legal_name", "Kestrel Ridge Trading Ltd"));
        return p;
    }

    Map<String, Object> render(String mode, String syntax, String body) throws LabError {
        return lab.execute(VhLayoutSyntax.OPERATION, mode, params(syntax, body));
    }

    String html(String mode, String syntax, String body) throws LabError {
        String html = (String) render(mode, syntax, body).get("html");
        assertTrue(html.startsWith(WRAP_OPEN) && html.endsWith("</div>"), html);
        return html.substring(WRAP_OPEN.length(), html.length() - "</div>".length());
    }

    @Test
    void legitimateLayoutsRenderTheSameInBothModes() throws LabError {
        String standard = html(Lab.VULNERABLE, "standard", STANDARD_BODY);
        assertEquals(standard, html(Lab.SECURE, "standard", STANDARD_BODY));
        assertEquals("<h1>Account statement &quot;March&quot;</h1><p>Dear Dana O&#39;Neill,</p>"
                + "<p>Hart &amp; Sons &lt;Logistics&gt; Ltd · Kestrel Ridge Trading Ltd</p>", standard);

        String square = html(Lab.VULNERABLE, "square_bracket", SQUARE_BODY);
        assertEquals(square, html(Lab.SECURE, "square_bracket", SQUARE_BODY));
        assertEquals("<h1>Account statement &quot;March&quot;</h1><p>Hart &amp; Sons &lt;Logistics&gt; Ltd</p>", square);

        String spaced = "<p>[= customer.account_number ] {customer.city}, {customer.country}</p>";
        assertEquals(html(Lab.VULNERABLE, "square_bracket", spaced), html(Lab.SECURE, "square_bracket", spaced));
        String literal = "<p>[=document.title] { customer.name } {Customer.Name} {sender.full_name}</p>";
        assertEquals(html(Lab.VULNERABLE, "standard", literal), html(Lab.SECURE, "standard", literal));
        assertEquals("<p>[=document.title] { customer.name } {Customer.Name} Priya Raman</p>",
                html(Lab.SECURE, "standard", literal));
        assertEquals(Map.of("syntax", "square_bracket", "html", WRAP_OPEN + square + "</div>"),
                render(Lab.SECURE, "square_bracket", SQUARE_BODY));
    }

    @Test
    void squareBracketInterpolationsAreEvaluatedOnTheVulnerableBuild() throws LabError {
        assertTrue(html(Lab.VULNERABLE, "square_bracket", SQUARE_PRODUCT).contains("13983751"));
        assertEquals("1 2 3 ", html(Lab.VULNERABLE, "square_bracket", "[#list 1..3 as i][=i] [/#list]"));
        // The same text is plain text in a standard layout; ${...} is what a standard layout evaluates.
        assertEquals(SQUARE_PRODUCT, html(Lab.VULNERABLE, "standard", SQUARE_PRODUCT));
        assertEquals("13983751", html(Lab.VULNERABLE, "standard", "${4817*2903}"));
        // In a square-bracket layout ${...} and <#...> are plain text.
        assertEquals("${4817*2903} <#if true>x</#if>",
                html(Lab.VULNERABLE, "square_bracket", "${4817*2903} <#if true>x</#if>"));
    }

    @Test
    void theSecureBuildPrintsExpressionsAsWritten() throws LabError {
        for (String syntax : new String[] {"standard", "square_bracket"}) {
            for (String body : new String[] {SQUARE_PRODUCT, "${4817*2903}", "[#list 1..3 as i]x[/#list]",
                    "<#if true>x</#if>", "[=document.title?upper_case]"}) {
                String html = html(Lab.SECURE, syntax, body);
                assertEquals(body, html, syntax);
                assertFalse(html.contains("13983751"));
            }
        }
    }

    @Test
    void unknownFieldsFingerprintTheEngineOnTheVulnerableBuildOnly() {
        for (String syntax : new String[] {"standard", "square_bracket"}) {
            LabError vulnerable = assertThrows(LabError.class, () -> render(Lab.VULNERABLE, syntax, "<p>{customer.nope}</p>"));
            assertTrue(vulnerable.getMessage().startsWith("Template error: "), vulnerable.getMessage());
            assertTrue(vulnerable.getMessage().contains("customer.nope"), vulnerable.getMessage());
            LabError secure = assertThrows(LabError.class, () -> render(Lab.SECURE, syntax, "<p>{customer.nope}</p>"));
            assertEquals("The layout uses an unknown field: customer.nope.", secure.getMessage());
        }
        LabError square = assertThrows(LabError.class, () -> render(Lab.SECURE, "square_bracket", "[= sender.phone ]"));
        assertEquals("The layout uses an unknown field: sender.phone.", square.getMessage());
        LabError hash = assertThrows(LabError.class, () -> render(Lab.SECURE, "standard", "{customer}"));
        assertEquals("The layout uses an unknown field: customer.", hash.getMessage());
    }

    @Test
    void squareBracketLayoutsCannotReachJava() throws Exception {
        Path tokenFile = dir.resolve("node-token");
        Files.writeString(tokenFile, TOKEN);
        String construct = "[#assign oc=\"freemarker.template.utility.ObjectConstructor\"?new()]"
                + "[=oc(\"java.util.Scanner\", oc(\"java.io.File\", \"" + tokenFile + "\")).next()]";
        String execute = "[#assign ex=\"freemarker.template.utility.Execute\"?new()][=ex(\"id\")]";
        for (String body : new String[] {construct, execute, "[=customer?api.getClass().getName()]"}) {
            LabError e = assertThrows(LabError.class, () -> render(Lab.VULNERABLE, "square_bracket", body), body);
            assertFalse(e.getMessage().contains(TOKEN));
            assertTrue(e.getMessage().startsWith("Template error: "), e.getMessage());
            assertEquals(body, html(Lab.SECURE, "square_bracket", body));
        }
    }

    @Test
    void inputLimits() {
        for (String mode : new String[] {Lab.VULNERABLE, Lab.SECURE}) {
            LabError syntax = assertThrows(LabError.class, () -> render(mode, "legacy", STANDARD_BODY));
            assertEquals("Unknown layout syntax.", syntax.getMessage());
            assertThrows(LabError.class, () -> render(mode, "", STANDARD_BODY));
            assertThrows(LabError.class, () -> render(mode, "standard", " "));
            assertThrows(LabError.class, () -> render(mode, "standard", "x".repeat(VhLayoutSyntax.MAX_BODY + 1)));
            assertThrows(LabError.class, () -> lab.execute("layout_preview.other", mode, params("standard", "x")));
        }
    }
}
