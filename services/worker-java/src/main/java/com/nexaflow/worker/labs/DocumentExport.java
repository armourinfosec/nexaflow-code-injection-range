package com.nexaflow.worker.labs;

import freemarker.core.TemplateClassResolver;
import freemarker.template.Configuration;
import freemarker.template.SimpleObjectWrapper;
import freemarker.template.Template;
import freemarker.template.TemplateException;

import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;

/**
 * Customer document export (render-docs).
 *
 * <p>Account managers write cover letters with merge fields such as {@code ${customer.name}}. Exporting a
 * document renders it into the company letter layout and delivers it to the customer portal. NexaFlow
 * only records the size and page count of the delivered document; the rendered content is never returned.
 */
public final class DocumentExport implements Lab {
    static final String OPERATION = "document.export";
    static final int MAX_BODY = 20_000;
    static final int MAX_DOCUMENT = 4 * 1024 * 1024;
    static final String LAYOUT = loadLayout();
    static final String BODY_SLOT = "${body_html?no_esc}";

    @Override
    public String labId() {
        return "ssti-blind-document-export";
    }

    @Override
    public Map<String, Long> budgets() {
        return Map.of(OPERATION, 12_000L);
    }

    @Override
    public Map<String, Object> execute(String operation, String mode, Map<String, Object> params) throws LabError {
        String body = Params.str(params, "body");
        if (body.isBlank()) {
            throw new LabError("The document has no content to export.");
        }
        if (body.length() > MAX_BODY) {
            throw new LabError("The document is longer than the 20,000 character limit.");
        }
        String title = Params.str(params, "title").strip();
        if (title.isEmpty()) {
            title = "Cover letter";
        }
        if (title.length() > 200) {
            title = title.substring(0, 200);
        }
        Map<String, Object> model = new LinkedHashMap<>();
        model.put("title", title);
        model.put("today", LocalDate.now(ZoneOffset.UTC).format(DateTimeFormatter.ofPattern("d MMMM yyyy", Locale.UK)));
        model.put("customer", Params.plainMap(params, "customer"));
        model.put("sender", Params.plainMap(params, "sender"));
        String document = SECURE.equals(mode) ? renderSecure(body, model) : renderVulnerable(body, model);
        int size = document.getBytes(StandardCharsets.UTF_8).length;
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("size_bytes", size);
        result.put("page_count", Math.max(1, (int) Math.ceil(size / 3500.0)));
        return result;   // the document itself goes to the customer portal, not back to NexaFlow
    }

    // @region vulnerable
    static String renderVulnerable(String body, Map<String, Object> model) throws LabError {
        // Merge the letter into the company layout so ${customer.name} and the other fields resolve.
        String source = LAYOUT.replace(BODY_SLOT, body);
        Configuration cfg = FreeMarkerSupport.baseConfiguration();
        try {
            Template letter = new Template("cover-letter.ftlh", source, cfg);   // body is now template code
            LimitedWriter out = new LimitedWriter(MAX_DOCUMENT, "The document is larger than 4 MB.");
            letter.process(model, out);
            return out.toString();
        } catch (TemplateException | IOException e) {
            Params.rethrowFatal(e);
            throw new LabError("Template error: " + Params.engineMessage(e));
        }
    }
    // @endregion

    // @region secure
    static String renderSecure(String body, Map<String, Object> model) throws LabError {
        // The layout is fixed and version-controlled. The body is data: only allow-listed ${...} merge
        // fields are substituted (HTML-encoded) and everything else stays literal, encoded text.
        String bodyHtml = MergeTags.renderHtml(body, model, MergeTags.DOCUMENT_FIELDS);
        Configuration cfg = FreeMarkerSupport.baseConfiguration();
        cfg.setNewBuiltinClassResolver(TemplateClassResolver.ALLOWS_NOTHING_RESOLVER);
        cfg.setAPIBuiltinEnabled(false);
        cfg.setObjectWrapper(new SimpleObjectWrapper(FreeMarkerSupport.VERSION));
        Map<String, Object> data = new LinkedHashMap<>(model);
        data.put("body_html", bodyHtml);
        try {
            Template letter = new Template("cover-letter.ftlh", LAYOUT, cfg);
            LimitedWriter out = new LimitedWriter(MAX_DOCUMENT, "The document is larger than 4 MB.");
            letter.process(data, out);
            return out.toString();
        } catch (TemplateException | IOException e) {
            Params.rethrowFatal(e);
            throw new LabError("The document could not be exported.");
        }
    }
    // @endregion

    @Override
    public void warmUp() {
        Map<String, Object> model = new LinkedHashMap<>();
        model.put("title", "Warm-up");
        model.put("today", "1 January 2026");
        model.put("customer", Map.of("name", "Warm-up Ltd", "contact_name", "A. Person", "address_line1", "1 Road",
                "city", "Leeds", "postcode", "LS1 1AA", "country", "United Kingdom"));
        model.put("sender", Map.of("full_name", "A. Sender", "title", "Manager", "company", "Kestrel Ridge",
                "email", "a@kestrelridge.example"));
        String body = "Dear ${customer.contact_name},\n\nThank you.\n\nKind regards,\n${sender.full_name}";
        for (int i = 0; i < 5; i++) {
            try {
                renderVulnerable(body, model);
                renderSecure(body, model);
            } catch (LabError ignored) {
                // warm-up only
            }
        }
    }

    private static String loadLayout() {
        try (InputStream in = DocumentExport.class.getResourceAsStream("/templates/cover_letter.ftlh")) {
            if (in == null) {
                throw new IllegalStateException("cover letter layout missing");
            }
            return new String(in.readAllBytes(), StandardCharsets.UTF_8);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }
}
