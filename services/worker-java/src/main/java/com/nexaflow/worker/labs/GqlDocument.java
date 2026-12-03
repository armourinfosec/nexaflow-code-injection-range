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
 * Customer document previews in the report builder's GraphQL API (api-gql-nested-layout).
 *
 * <p>A client of the report builder's GraphQL API previews a customer's documents with
 * {@code customer(account) { documents { preview(layout) } }}. The client can bring its own page layout, written
 * in the document layout language (FreeMarker), for example a partner portal that shows documents in its own
 * branding. Without a layout the built-in preview layout is used. The document text is merged with its merge
 * fields and placed in the layout as paragraphs.
 */
public final class GqlDocument implements Lab {
    static final String OPERATION = "api.gql.document";
    static final int MAX_LAYOUT = 20_000;
    static final int MAX_OUTPUT = 64 * 1024;
    static final String LAYOUT = loadLayout();

    @Override
    public String labId() {
        return "api-gql-nested-layout";
    }

    @Override
    public Map<String, Long> budgets() {
        return Map.of(OPERATION, 5_000L);
    }

    @Override
    public Map<String, Object> execute(String operation, String mode, Map<String, Object> params) throws LabError {
        String layout = Params.str(params, "layout");
        if (layout.length() > MAX_LAYOUT) {
            throw new LabError("The layout is longer than 20,000 characters.");
        }
        if (layout.isBlank()) {
            layout = LAYOUT;
        }
        Map<String, Object> source = Params.map(params, "document");
        String title = Params.str(source, "title");
        String today = Params.str(params, "today");
        Map<String, Object> customer = Params.plainMap(params, "customer");
        Map<String, Object> sender = Params.plainMap(params, "sender");
        Map<String, Object> fields = new LinkedHashMap<>();
        fields.put("title", title);
        fields.put("today", today);
        fields.put("customer", customer);
        fields.put("sender", sender);
        Map<String, Object> document = new LinkedHashMap<>();
        document.put("id", Params.plain(source.get("id")));
        document.put("title", title);
        document.put("status", Params.plain(source.get("status")));
        document.put("body_html", bodyHtml(Params.str(source, "body"), fields));
        Map<String, Object> model = new LinkedHashMap<>();
        model.put("document", document);
        model.put("customer", customer);
        model.put("sender", sender);
        model.put("org", Params.plainMap(params, "org"));
        model.put("today", today);
        String html = SECURE.equals(mode) ? renderSecure(layout, model) : renderVulnerable(layout, model);
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("title", title);
        result.put("html", html);
        return result;
    }

    /**
     * The stored document text as HTML: allow-listed merge fields filled in (HTML-encoded), everything else kept as
     * literal, encoded text, one {@code <p>} per paragraph. The text is data in both modes.
     */
    static String bodyHtml(String body, Map<String, Object> fields) {
        String merged = MergeTags.renderHtml(body.replace("\r\n", "\n"), fields, MergeTags.DOCUMENT_FIELDS);
        List<String> paragraphs = new ArrayList<>();
        for (String block : merged.split("\\n\\s*\\n")) {
            String text = block.strip();
            if (!text.isEmpty()) {
                paragraphs.add("<p>" + text.replace("\n", "<br>") + "</p>");
            }
        }
        return String.join("\n", paragraphs);
    }

    // @region vulnerable
    static String renderVulnerable(String layout, Map<String, Object> model) throws LabError {
        Configuration cfg = FreeMarkerSupport.baseConfiguration();
        // Layouts come from the API clients we integrate with, so they get the same engine as our own designers.
        cfg.setNewBuiltinClassResolver(TemplateClassResolver.UNRESTRICTED_RESOLVER);
        cfg.setAPIBuiltinEnabled(true);
        cfg.setObjectWrapper(new DefaultObjectWrapperBuilder(FreeMarkerSupport.VERSION).build());
        cfg.setNumberFormat("computer");
        try {
            Template preview = new Template("document-preview", layout, cfg);   // SINK: the GraphQL argument is template code
            LimitedWriter out = new LimitedWriter(MAX_OUTPUT, "The document is larger than 64 KB.");
            preview.process(model, out);
            return out.toString();
        } catch (TemplateException | IOException e) {
            Params.rethrowFatal(e);
            throw new LabError("Template error: " + Params.engineMessage(e));
        }
    }
    // @endregion

    // @region secure
    static String renderSecure(String layout, Map<String, Object> model) throws LabError {
        // The client's layout is still rendered (writing layouts is the feature), on a locked-down engine:
        // ?new instantiates nothing, ?api is off and the layout sees plain maps, lists and strings only.
        Configuration cfg = FreeMarkerSupport.baseConfiguration();
        cfg.setNewBuiltinClassResolver(TemplateClassResolver.ALLOWS_NOTHING_RESOLVER);
        cfg.setAPIBuiltinEnabled(false);
        cfg.setObjectWrapper(new SimpleObjectWrapper(FreeMarkerSupport.VERSION));
        cfg.setNumberFormat("computer");
        try {
            Template preview = new Template("document-preview", layout, cfg);
            LimitedWriter out = new LimitedWriter(MAX_OUTPUT, "The document is larger than 64 KB.");
            preview.process(model, out);   // model: plain maps of display values only
            return out.toString();
        } catch (TemplateException | IOException e) {
            Params.rethrowFatal(e);
            throw new LabError("The layout could not be rendered.");
        }
    }
    // @endregion

    @Override
    public void warmUp() {
        Map<String, Object> params = new LinkedHashMap<>();
        params.put("document", Map.of("id", "DOC-00000", "title", "Warm-up", "status", "Draft",
                "body", "Dear ${customer.contact_name},\n\nThank you.\n\nKind regards,\n${sender.full_name}"));
        params.put("customer", Map.of("name", "Warm-up Ltd", "account_number", "KRD-00000", "contact_name", "A. Person",
                "address_line1", "1 Road", "city", "Leeds", "postcode", "LS1 1AA", "country", "United Kingdom"));
        params.put("sender", Map.of("full_name", "A. Sender", "title", "Manager", "company", "NexaFlow",
                "email", "a.sender@nexaflow.example"));
        params.put("org", Map.of("name", "NexaFlow", "legal_name", "NexaFlow Ltd", "address", "1 Road, Leeds"));
        params.put("today", "1 January 2026");
        params.put("layout", "");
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
        try (InputStream in = GqlDocument.class.getResourceAsStream("/templates/document_preview.ftlh")) {
            if (in == null) {
                throw new IllegalStateException("document preview layout missing");
            }
            return new String(in.readAllBytes(), StandardCharsets.UTF_8);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }
}
