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
import java.util.List;
import java.util.Map;

/**
 * Account statements for the SOAP DocumentService (api-soap-statement).
 *
 * <p>The credit-control agency's system asks DocumentService for a customer's account statement and can add a
 * remark (a payment arrangement, a dispute reference) that is printed in a box under the account details. The
 * operation was added with the SOAP 1.2 binding of the service.
 */
public final class SoapStatement implements Lab {
    static final String OPERATION = "api.soap.statement";
    static final int MAX_REMARK = 2_000;
    static final int MAX_OUTPUT = 64 * 1024;
    static final String LAYOUT = loadLayout();
    static final String REMARK_SLOT = "${remark}";

    @Override
    public String labId() {
        return "api-soap-statement-12";
    }

    @Override
    public Map<String, Long> budgets() {
        return Map.of(OPERATION, 5_000L);
    }

    @Override
    public Map<String, Object> execute(String operation, String mode, Map<String, Object> params) throws LabError {
        String remark = Params.str(params, "remark");
        if (remark.length() > MAX_REMARK) {
            throw new LabError("The remark is longer than 2,000 characters.");
        }
        Map<String, Object> model = LegacyStatement.model(Params.map(params, "statement"));
        model.put("remark", remark);
        String html = SECURE.equals(mode) ? renderSecure(remark, model) : renderVulnerable(remark, model);
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("html", html);
        return result;
    }

    // @region vulnerable
    static String renderVulnerable(String remark, Map<String, Object> model) throws LabError {
        // The remark is merged into the layout so that it can mention ${customer.name} or ${totals.balance}.
        String source = LAYOUT.replace(REMARK_SLOT, remark);
        Configuration cfg = FreeMarkerSupport.baseConfiguration();
        cfg.setObjectWrapper(new DefaultObjectWrapperBuilder(FreeMarkerSupport.VERSION).build());
        cfg.setNumberFormat("computer");
        try {
            Template statement = new Template("account-statement", source, cfg);   // SINK: remark is template code
            LimitedWriter out = new LimitedWriter(MAX_OUTPUT, "The statement is larger than 64 KB.");
            statement.process(model, out);
            return out.toString();
        } catch (TemplateException | IOException e) {
            Params.rethrowFatal(e);
            throw new LabError("Template error: " + Params.engineMessage(e));
        }
    }
    // @endregion

    // @region secure
    static String renderSecure(String remark, Map<String, Object> model) throws LabError {
        // The layout is fixed; the remark is data, printed (HTML-encoded) by ${remark}.
        Configuration cfg = FreeMarkerSupport.baseConfiguration();
        cfg.setNewBuiltinClassResolver(TemplateClassResolver.ALLOWS_NOTHING_RESOLVER);
        cfg.setAPIBuiltinEnabled(false);
        cfg.setObjectWrapper(new SimpleObjectWrapper(FreeMarkerSupport.VERSION));
        cfg.setNumberFormat("computer");
        Map<String, Object> data = new LinkedHashMap<>(model);
        data.put("remark", remark);
        try {
            Template statement = new Template("account-statement", LAYOUT, cfg);
            LimitedWriter out = new LimitedWriter(MAX_OUTPUT, "The statement is larger than 64 KB.");
            statement.process(data, out);
            return out.toString();
        } catch (TemplateException | IOException e) {
            Params.rethrowFatal(e);
            throw new LabError("The statement could not be rendered.");
        }
    }
    // @endregion

    @Override
    public void warmUp() {
        Map<String, Object> statement = new LinkedHashMap<>();
        statement.put("customer", Map.of("account_number", "KRD-00000", "name", "Warm-up Ltd"));
        statement.put("period", Map.of("from", "1 Jan 2026", "to", "31 Jan 2026"));
        statement.put("currency", "GBP");
        statement.put("invoices", List.of(Map.of("number", "INV-0", "total", "1.00", "paid", "0.00", "balance", "1.00")));
        statement.put("totals", Map.of("invoiced", "1.00", "paid", "0.00", "balance", "1.00"));
        statement.put("org", Map.of("name", "NexaFlow", "legal_name", "NexaFlow Ltd"));
        for (int i = 0; i < 3; i++) {
            try {
                Map<String, Object> model = LegacyStatement.model(statement);
                model.put("remark", "Payment plan agreed.");
                renderVulnerable("Payment plan agreed.", model);
                renderSecure("Payment plan agreed.", model);
            } catch (LabError ignored) {
                // warm-up only
            }
        }
    }

    private static String loadLayout() {
        try (InputStream in = SoapStatement.class.getResourceAsStream("/templates/account_statement.ftlh")) {
            if (in == null) {
                throw new IllegalStateException("account statement layout missing");
            }
            return new String(in.readAllBytes(), StandardCharsets.UTF_8);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }
}
