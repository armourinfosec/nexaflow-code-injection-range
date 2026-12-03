package com.nexaflow.worker.labs;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * GQL-INS-04 api-gql-ins-delegated-routing: a template check that only answers "renders or not" leaks the desk's
 * delegate code one bit at a time (blind context), the code grants a delegation, and the delegated legacy router
 * evaluates SpEL with StandardEvaluationContext (expression).
 */
class InsDelegatedRoutingTest {
    static final String TOKEN = "9b8a7c6d5e4f30211a2b3c4d5e6f7081";
    static final String HEX = "0123456789abcdef";
    static final String LEGIT_TEMPLATE = "<p>${approval.request.number} for ${approval.request.amount}</p>";
    static final String ACCOUNT = "dana.okafor";

    @TempDir
    Path dir;
    Path tokenFile;
    final InsDelegatedRouting lab = new InsDelegatedRouting();

    @BeforeEach
    void seed() throws Exception {
        ChainTest.useStateDir(dir, TOKEN);
        tokenFile = dir.resolve("secrets").resolve("node-token");
    }

    @AfterEach
    void clear() {
        System.clearProperty(Chain.STATE_DIR_PROPERTY);
    }

    static String code() {
        return Chain.derive(InsDelegatedRouting.CODE_LABEL, InsDelegatedRouting.CODE_LENGTH);
    }

    boolean renders(String mode, String layout) throws LabError {
        Map<String, Object> request = new LinkedHashMap<>();
        request.put("number", "PR-2026-0233");
        request.put("amount", "28,400.00");
        request.put("currency", "GBP");
        request.put("department", "Finance");
        request.put("cost_center", "FIN-210");
        request.put("vendor", "Northgate Audit LLP");
        request.put("requester", "Dana Okafor");
        Map<String, Object> approval = Map.of("request", request,
                "approver", Map.of("full_name", "Dana Okafor", "email", "dana.okafor@kestrelridge.example"));
        Map<String, Object> result = lab.execute(InsDelegatedRouting.TEMPLATE_CHECK, mode,
                Map.of("layout", layout, "approval", approval));
        assertEquals(1, result.size());
        return (Boolean) result.get("renders");
    }

    Map<String, Object> grant(String mode, String account, String code) throws LabError {
        Map<String, Object> p = new LinkedHashMap<>();
        p.put("account", account);
        p.put("code", code);
        return lab.execute(InsDelegatedRouting.DELEGATION_GRANT, mode, p);
    }

    boolean delegated(String mode, String account) throws LabError {
        return (Boolean) lab.execute(InsDelegatedRouting.DELEGATION_STATUS, mode, Map.of("account", account))
                .get("delegated");
    }

    Map<String, Object> simulate(String mode, String account, String condition) throws LabError {
        Map<String, Object> request = new LinkedHashMap<>();
        request.put("number", "PR-2026-0233");
        request.put("amount", 28400.0);
        request.put("currency", "GBP");
        request.put("department", "Finance");
        request.put("costCenter", "FIN-210");
        request.put("category", "Professional services");
        request.put("requester", "Dana Okafor");
        Map<String, Object> p = new LinkedHashMap<>();
        p.put("account", account);
        p.put("condition", condition);
        p.put("request", request);
        return lab.execute(InsDelegatedRouting.LEGACY_ROUTE, mode, p);
    }

    /** What the walkthrough does: one request per guess, a prefix that renders "x" is a hit. */
    String extractCode(String mode) throws LabError {
        StringBuilder known = new StringBuilder();
        while (known.length() < InsDelegatedRouting.CODE_LENGTH) {
            boolean found = false;
            for (char c : HEX.toCharArray()) {
                String guess = known.toString() + c;
                if (renders(mode, "<#if approval.delegation.code?starts_with(\"" + guess + "\")>x</#if>")) {
                    known.append(c);
                    found = true;
                    break;
                }
            }
            if (!found) {
                break;
            }
        }
        return known.toString();
    }

    @Test
    void legitimateTemplatesGetTheSameAnswerInBothModes() throws LabError {
        for (String mode : new String[] {Lab.VULNERABLE, Lab.SECURE}) {
            assertTrue(renders(mode, LEGIT_TEMPLATE), mode);
            assertTrue(renders(mode, "<p>${approval.approver.full_name}: ${approval.delegation.delegate} until "
                    + "${approval.delegation.expires}</p>"), mode);
            assertFalse(renders(mode, "<#if false>x</#if>"), mode);
            assertFalse(renders(mode, "   <#if approval.request.amount == \"0\">x</#if>\n"), mode);
            // Failures are not reported, only that the template does not render.
            assertFalse(renders(mode, "<p>${approval.request.number</p>"), mode);
            assertFalse(renders(mode, "<p>${approval.request.nope}</p>"), mode);
            assertFalse(renders(mode, "<#list 1..100000 as i>${\"x\"?left_pad(1000)}</#list>"), mode);
        }
    }

    @Test
    void theDelegateCodeLeaksOneBitAtATimeOnTheVulnerableBuildOnly() throws LabError {
        assertTrue(renders(Lab.VULNERABLE, "<#if approval.delegation.code??>x</#if>"));
        assertEquals(code(), extractCode(Lab.VULNERABLE));
        assertFalse(renders(Lab.SECURE, "<#if approval.delegation.code??>x</#if>"));
        assertFalse(renders(Lab.SECURE, "<#if approval.delegation.code?starts_with(\"\")>x</#if>"));
        assertEquals("", extractCode(Lab.SECURE));
    }

    @Test
    void documentTemplatesCannotReachJavaInEitherBuild() throws LabError {
        for (String mode : new String[] {Lab.VULNERABLE, Lab.SECURE}) {
            for (String template : new String[] {Payloads.objectConstructor(tokenFile), Payloads.execute(tokenFile),
                    "${approval?api.getClass().getName()}"}) {
                assertFalse(renders(mode, template), mode + " " + template);
            }
            LabError empty = assertThrows(LabError.class, () -> renders(mode, " "));
            assertEquals("Enter a document template.", empty.getMessage());
            assertThrows(LabError.class, () -> renders(mode, "x".repeat(InsDelegatedRouting.MAX_LAYOUT + 1)));
        }
    }

    @Test
    void delegationsNeedTheCurrentCodeInBothBuilds() throws LabError {
        for (String mode : new String[] {Lab.VULNERABLE, Lab.SECURE}) {
            String account = ACCOUNT + "." + mode;
            assertFalse(delegated(mode, account));
            for (String wrong : new String[] {"", "0000000000000000", code().substring(0, 15), code() + "0"}) {
                LabError e = assertThrows(LabError.class, () -> grant(mode, account, wrong), wrong);
                assertEquals("The delegate code is not valid.", e.getMessage());
            }
            assertFalse(delegated(mode, account));
            LabError refused = assertThrows(LabError.class, () -> simulate(mode, account, "amount > 1"));
            assertEquals("Legacy routing needs an approval delegation.", refused.getMessage());

            Map<String, Object> granted = grant(mode, account, " " + code() + " ");
            assertEquals(Map.of("granted", true, "account", account, "scope", "legacy-routing", "expires_in", 28800L),
                    granted);
            assertTrue(delegated(mode, account));
            assertTrue(delegated(mode, " " + account + " "));
            assertFalse(delegated(mode, "someone.else"));
            assertFalse(delegated(mode, ""));
            assertThrows(LabError.class, () -> simulate(mode, "someone.else", "amount > 1"));
        }
        assertThrows(LabError.class, () -> grant(Lab.VULNERABLE, " ", code()));
    }

    @Test
    void delegationsExpireAndAreWipedWithTheState() throws Exception {
        new Chain.RecordStore(InsDelegatedRouting.GRANTS, "dg_").add(Map.of("account", ACCOUNT, "scope",
                "legacy-routing", "granted_at", Instant.now().getEpochSecond() - InsDelegatedRouting.DELEGATION_SECONDS));
        assertFalse(delegated(Lab.VULNERABLE, ACCOUNT));
        grant(Lab.VULNERABLE, ACCOUNT, code());
        assertTrue(delegated(Lab.VULNERABLE, ACCOUNT));
        Path records = dir.resolve("records");
        try (var files = Files.list(records)) {
            for (Path file : files.toList()) {
                Files.delete(file);
            }
        }
        Files.delete(records);
        assertFalse(delegated(Lab.VULNERABLE, ACCOUNT));
    }

    @ParameterizedTest
    @CsvSource(delimiter = '|', value = {
            "amount > 25000 and department == 'Finance'|true",
            "amount > 50000|false",
            "costCenter matches 'FIN-.*' and category == 'Professional services'|true",
            "requester == 'Nobody' or currency != 'GBP'|false"})
    void legitimateRoutingConditionsGiveTheSameAnswerInBothModes(String condition, boolean expected) throws LabError {
        grant(Lab.VULNERABLE, ACCOUNT, code());
        Map<String, Object> vulnerable = simulate(Lab.VULNERABLE, ACCOUNT, condition);
        assertEquals(vulnerable, simulate(Lab.SECURE, ACCOUNT, condition));
        assertEquals(Map.of("matched", expected, "value", String.valueOf(expected)), vulnerable);
    }

    @Test
    void typeReferencesReadTheNodeTokenOnTheVulnerableBuildOnly() throws LabError {
        grant(Lab.VULNERABLE, ACCOUNT, code());
        String payload = Payloads.springTypeReference(tokenFile);
        Map<String, Object> result = simulate(Lab.VULNERABLE, ACCOUNT, payload);
        assertEquals(TOKEN, String.valueOf(result.get("value")).strip());
        assertEquals(false, result.get("matched"));
        for (String condition : new String[] {payload, Payloads.springConstructor(tokenFile), "''.getClass()",
                "amount", "null", "budget > 1", "amount >"}) {
            LabError e = assertThrows(LabError.class, () -> simulate(Lab.SECURE, ACCOUNT, condition), condition);
            assertEquals("The routing condition is not valid: unsupported expression.", e.getMessage(), condition);
        }
    }

    @Test
    void routingLimits() throws LabError {
        grant(Lab.SECURE, ACCOUNT, code());
        assertThrows(LabError.class, () -> simulate(Lab.VULNERABLE, ACCOUNT, " "));
        assertThrows(LabError.class, () -> simulate(Lab.SECURE, ACCOUNT,
                "x".repeat(InsDelegatedRouting.MAX_CONDITION + 1)));
        LabError e = assertThrows(LabError.class, () -> simulate(Lab.VULNERABLE, ACCOUNT, "budget > 1"));
        assertTrue(e.getMessage().startsWith("The routing condition could not be evaluated: EL1008E"), e.getMessage());
        assertThrows(LabError.class, () -> lab.execute("delegation.revoke", Lab.VULNERABLE, Map.of()));
    }
}
