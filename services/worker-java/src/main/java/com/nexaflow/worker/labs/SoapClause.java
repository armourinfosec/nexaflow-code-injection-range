package com.nexaflow.worker.labs;

import freemarker.core.TemplateClassResolver;
import freemarker.template.Configuration;
import freemarker.template.DefaultObjectWrapperBuilder;
import freemarker.template.SimpleObjectWrapper;
import freemarker.template.Template;
import freemarker.template.TemplateException;

import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * Contract clauses for the SOAP ContractService (api-soap-clause).
 *
 * <p>The legal team's contract-assembly tool asks ContractService for a clause of the clause library, filled in
 * for a customer's contract. The service authenticates with a WS-Security UsernameToken; the token's username is
 * the person the draft is prepared by, printed in the clause's signature block.
 */
public final class SoapClause implements Lab {
    static final String OPERATION = "api.soap.clause";
    static final int MAX_SIGNATORY = 500;
    static final int MAX_OUTPUT = 64 * 1024;
    static final String LAYOUT = loadLayout();
    static final String BODY_SLOT = "<!--clause-body-->";
    static final String SIGNATORY_SLOT = "${signatory}";

    /** The clause library: key → {number, title, FreeMarker body}. Written and reviewed by the legal team. */
    static final Map<String, String[]> CLAUSES = new LinkedHashMap<>();

    static {
        CLAUSES.put("payment-terms", new String[] {"7", "Payment terms",
            "  <p>${customer.name!} shall pay each undisputed invoice within ${contract.payment_days!} days of the date of "
                + "the invoice, in ${contract.currency!}, to the account stated on the invoice.</p>\n"
                + "  <p>Late payments carry interest at 4% a year above the Bank of England base rate.</p>\n"});
        CLAUSES.put("limitation-of-liability", new String[] {"12", "Limitation of liability",
            "  <p>Each party's total liability under contract ${contract.number!} in any contract year is limited to "
                + "${contract.currency!} ${contract.value!}.</p>\n"
                + "  <p>Nothing in this clause limits liability for death or personal injury caused by negligence, or "
                + "for fraud.</p>\n"});
        CLAUSES.put("confidentiality", new String[] {"14", "Confidentiality",
            "  <p>Each party keeps the other's confidential information confidential during the ${contract.term_months!} "
                + "months of this contract and for three years after it ends.</p>\n"});
        CLAUSES.put("data-protection", new String[] {"15", "Data protection",
            "  <p>${org.legal_name!} processes personal data of ${customer.name!} only on documented instructions and "
                + "in line with the UK GDPR and the Data Protection Act 2018.</p>\n"});
    }

    @Override
    public String labId() {
        return "api-soap-clause-wsse";
    }

    @Override
    public Map<String, Long> budgets() {
        return Map.of(OPERATION, 5_000L);
    }

    @Override
    public Map<String, Object> execute(String operation, String mode, Map<String, Object> params) throws LabError {
        String key = Params.str(params, "clause");
        String[] clause = CLAUSES.get(key);
        if (clause == null) {
            throw new LabError("Unknown clause.");
        }
        String signatory = Params.str(params, "signatory").strip();
        if (signatory.isEmpty()) {
            throw new LabError("The clause needs the name of the person who prepared it.");
        }
        if (signatory.length() > MAX_SIGNATORY) {
            throw new LabError("The name is longer than 500 characters.");
        }
        Map<String, Object> model = new LinkedHashMap<>();
        model.put("customer", Params.plainMap(params, "customer"));
        model.put("contract", Params.plainMap(params, "contract"));
        model.put("org", Params.plainMap(params, "org"));
        model.put("clause", Map.of("key", key, "number", clause[0], "title", clause[1]));
        model.put("generated_on", Params.str(params, "generated_on"));
        String source = LAYOUT.replace(BODY_SLOT, clause[2]);   // developer-owned clause text
        String html = SECURE.equals(mode) ? renderSecure(source, signatory, model)
                : renderVulnerable(source, signatory, model);
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("clause", key);
        result.put("title", clause[1]);
        result.put("html", html);
        return result;
    }

    // @region vulnerable
    static String renderVulnerable(String layout, String signatory, Map<String, Object> model) throws LabError {
        // The signature block is assembled into the clause before rendering.
        String source = layout.replace(SIGNATORY_SLOT, signatory);
        Configuration cfg = FreeMarkerSupport.baseConfiguration();
        // Clause templates are maintained by the legal team, so the whole engine is available to them.
        cfg.setNewBuiltinClassResolver(TemplateClassResolver.UNRESTRICTED_RESOLVER);
        cfg.setAPIBuiltinEnabled(true);
        cfg.setObjectWrapper(new DefaultObjectWrapperBuilder(FreeMarkerSupport.VERSION).build());
        cfg.setNumberFormat("computer");
        try {
            Template clause = new Template("contract-clause", source, cfg);   // SINK: the username is template code
            LimitedWriter out = new LimitedWriter(MAX_OUTPUT, "The clause is larger than 64 KB.");
            clause.process(model, out);
            return out.toString();
        } catch (TemplateException | IOException e) {
            Params.rethrowFatal(e);
            throw new LabError("Template error: " + Params.engineMessage(e));
        }
    }
    // @endregion

    // @region secure
    static String renderSecure(String layout, String signatory, Map<String, Object> model) throws LabError {
        // The username is data, printed (HTML-encoded) by ${signatory}. The engine is locked down as well:
        // ?new instantiates nothing, ?api is off and templates see plain maps, lists and strings only.
        Configuration cfg = FreeMarkerSupport.baseConfiguration();
        cfg.setNewBuiltinClassResolver(TemplateClassResolver.ALLOWS_NOTHING_RESOLVER);
        cfg.setAPIBuiltinEnabled(false);
        cfg.setObjectWrapper(new SimpleObjectWrapper(FreeMarkerSupport.VERSION));
        cfg.setNumberFormat("computer");
        Map<String, Object> data = new LinkedHashMap<>(model);
        data.put("signatory", signatory);
        try {
            Template clause = new Template("contract-clause", layout, cfg);
            LimitedWriter out = new LimitedWriter(MAX_OUTPUT, "The clause is larger than 64 KB.");
            clause.process(data, out);
            return out.toString();
        } catch (TemplateException | IOException e) {
            Params.rethrowFatal(e);
            throw new LabError("The clause could not be rendered.");
        }
    }
    // @endregion

    @Override
    public void warmUp() {
        Map<String, Object> params = new LinkedHashMap<>();
        params.put("clause", "payment-terms");
        params.put("signatory", "Warm-up");
        params.put("customer", Map.of("name", "Warm-up Ltd", "account_number", "KRD-00000"));
        params.put("contract", Map.of("number", "MSA-00000-26", "term_months", 24, "payment_days", 30, "currency", "GBP"));
        params.put("org", Map.of("name", "NexaFlow", "legal_name", "NexaFlow Ltd"));
        for (int i = 0; i < 3; i++) {
            for (String mode : new String[] {VULNERABLE, SECURE}) {
                try {
                    execute(OPERATION, mode, params);
                } catch (LabError ignored) {
                    // warm-up only
                }
            }
        }
    }

    private static String loadLayout() {
        try (InputStream in = SoapClause.class.getResourceAsStream("/templates/contract_clause.ftlh")) {
            if (in == null) {
                throw new IllegalStateException("clause layout missing");
            }
            return new String(in.readAllBytes(), StandardCharsets.UTF_8);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }
}
