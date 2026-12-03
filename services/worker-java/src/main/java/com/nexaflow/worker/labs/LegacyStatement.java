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
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Customer account statements (api-legacy-statement).
 *
 * <p>The partner API returns a customer's statement for a period, rendered into the company statement layout.
 * Version 1 of the API let partners add their own footer text (contact details, payment instructions) under
 * the totals; version 2 always uses the standard statement.
 */
public final class LegacyStatement implements Lab {
    static final String OPERATION = "statement.render";
    static final int MAX_FOOTER = 2_000;
    static final int MAX_INVOICES = 500;
    static final int MAX_OUTPUT = 64 * 1024;
    static final String LAYOUT = loadLayout();
    static final String FOOTER_SLOT = "${footer}";

    @Override
    public String labId() {
        return "api-rest-legacy-statement";
    }

    @Override
    public Map<String, Long> budgets() {
        return Map.of(OPERATION, 5_000L);
    }

    @Override
    public Map<String, Object> execute(String operation, String mode, Map<String, Object> params) throws LabError {
        String footer = Params.str(params, "footer");
        if (footer.length() > MAX_FOOTER) {
            throw new LabError("The footer is longer than 2,000 characters.");
        }
        Map<String, Object> model = model(Params.map(params, "statement"));
        model.put("footer", footer);
        String html = SECURE.equals(mode) ? renderSecure(footer, model) : renderVulnerable(footer, model);
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("html", html);
        return result;
    }

    /** Plain maps and lists of display values only: what the statement layout prints. */
    static Map<String, Object> model(Map<String, Object> statement) {
        Map<String, Object> model = new LinkedHashMap<>();
        for (String key : new String[] {"customer", "period", "totals", "org"}) {
            model.put(key, Params.plainMap(statement, key));
        }
        model.put("currency", Params.str(statement, "currency"));
        List<Object> invoices = new ArrayList<>();
        if (statement.get("invoices") instanceof List<?> list) {
            for (Object entry : list) {
                if (invoices.size() >= MAX_INVOICES) {
                    break;
                }
                if (entry instanceof Map<?, ?>) {
                    invoices.add(Params.plain(entry));
                }
            }
        }
        model.put("invoices", invoices);
        return model;
    }

    // @region vulnerable
    static String renderVulnerable(String footer, Map<String, Object> model) throws LabError {
        // v1 partners send their own footer; it is merged into the layout so it can use ${customer.name}.
        String source = LAYOUT.replace(FOOTER_SLOT, footer);
        Configuration cfg = FreeMarkerSupport.baseConfiguration();
        cfg.setObjectWrapper(new DefaultObjectWrapperBuilder(FreeMarkerSupport.VERSION).build());
        cfg.setNumberFormat("computer");
        try {
            Template statement = new Template("customer-statement", source, cfg);   // SINK: footer is template code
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
    static String renderSecure(String footer, Map<String, Object> model) throws LabError {
        // The layout is fixed and version-controlled; the footer is data, printed (HTML-encoded) by ${footer}.
        Configuration cfg = FreeMarkerSupport.baseConfiguration();
        cfg.setNewBuiltinClassResolver(TemplateClassResolver.ALLOWS_NOTHING_RESOLVER);
        cfg.setAPIBuiltinEnabled(false);
        cfg.setObjectWrapper(new SimpleObjectWrapper(FreeMarkerSupport.VERSION));
        cfg.setNumberFormat("computer");
        Map<String, Object> data = new LinkedHashMap<>(model);
        data.put("footer", footer);
        try {
            Template statement = new Template("customer-statement", LAYOUT, cfg);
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
                Map<String, Object> model = model(statement);
                model.put("footer", "Thank you.");
                renderVulnerable("Thank you.", model);
                renderSecure("Thank you.", model);
            } catch (LabError ignored) {
                // warm-up only
            }
        }
    }

    private static String loadLayout() {
        try (InputStream in = LegacyStatement.class.getResourceAsStream("/templates/customer_statement.ftlh")) {
            if (in == null) {
                throw new IllegalStateException("statement layout missing");
            }
            return new String(in.readAllBytes(), StandardCharsets.UTF_8);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }
}
