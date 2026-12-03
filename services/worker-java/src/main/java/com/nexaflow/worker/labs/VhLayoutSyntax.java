package com.nexaflow.worker.labs;

import freemarker.core.HTMLOutputFormat;
import freemarker.core.TemplateClassResolver;
import freemarker.template.Configuration;
import freemarker.template.SimpleObjectWrapper;
import freemarker.template.Template;
import freemarker.template.TemplateException;

import java.io.IOException;
import java.math.BigDecimal;
import java.math.BigInteger;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Document layout previews (api-gql-vh-square-syntax).
 *
 * <p>The layout designer previews a document layout (an HTML letter or statement body with merge fields in braces,
 * {@code {customer.name}}) against a sample customer. Layouts imported from the previous document system use its
 * square-bracket field syntax, {@code [=document.title]}; the preview accepts both.
 */
public final class VhLayoutSyntax implements Lab {
    static final String OPERATION = "layout_preview.render";
    static final String STANDARD = "standard";
    static final String SQUARE_BRACKET = "square_bracket";
    static final int MAX_BODY = 4_000;
    static final int MAX_OUTPUT = 64 * 1024;
    static final String[] SECTIONS = {"customer", "document", "sender", "org"};
    private static final String PATH = "[a-z_][a-z0-9_]*(?:\\.[a-z_][a-z0-9_]*)*";
    /** A merge field: {customer.name}. */
    static final Pattern MERGE_FIELD = Pattern.compile("\\{(" + PATH + ")}");
    /** Merge fields of a square-bracket layout: {customer.name} or [=document.title] / [= document.title ]. */
    static final Pattern SQUARE_FIELD = Pattern.compile("\\{(" + PATH + ")}|\\[=\\s*(" + PATH + ")\\s*]");

    @Override
    public String labId() {
        return "api-gql-vh-square-syntax";
    }

    @Override
    public Map<String, Long> budgets() {
        return Map.of(OPERATION, 4_000L);
    }

    @Override
    public Map<String, Object> execute(String operation, String mode, Map<String, Object> params) throws LabError {
        if (!OPERATION.equals(operation)) {
            throw new LabError("Unknown operation.");
        }
        String body = Params.str(params, "body");
        if (body.isBlank()) {
            throw new LabError("Enter a layout body.");
        }
        if (body.length() > MAX_BODY) {
            throw new LabError("The layout body is longer than 4,000 characters.");
        }
        String syntax = Params.str(params, "syntax");
        if (!STANDARD.equals(syntax) && !SQUARE_BRACKET.equals(syntax)) {
            throw new LabError("Unknown layout syntax.");
        }
        boolean square = SQUARE_BRACKET.equals(syntax);
        Map<String, Object> model = model(params);
        String rendered = SECURE.equals(mode) ? renderSecure(body, square, model) : renderVulnerable(body, square, model);
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("syntax", syntax);
        result.put("html", "<div class=\"nf-layout-preview\">" + rendered + "</div>");
        return result;
    }

    /** The sample customer and document: plain maps of display values. */
    static Map<String, Object> model(Map<String, Object> params) {
        Map<String, Object> model = new LinkedHashMap<>();
        for (String section : SECTIONS) {
            model.put(section, Params.plainMap(params, section));
        }
        return model;
    }

    // @region vulnerable
    static String renderVulnerable(String body, boolean square, Map<String, Object> model) throws LabError {
        // Merge fields become interpolations in the layout's own syntax, then the whole layout is rendered.
        Matcher fields = MERGE_FIELD.matcher(body);
        String source = fields.replaceAll(field -> Matcher.quoteReplacement(
                square ? "[=" + field.group(1) + "]" : "${" + field.group(1) + "}"));
        Configuration cfg = FreeMarkerSupport.baseConfiguration();
        cfg.setNewBuiltinClassResolver(TemplateClassResolver.SAFER_RESOLVER);
        cfg.setAPIBuiltinEnabled(false);
        cfg.setObjectWrapper(new SimpleObjectWrapper(FreeMarkerSupport.VERSION));
        cfg.setNumberFormat("computer");
        if (square) {
            // Imported layouts: [=field] interpolations and [#...] directives.
            cfg.setInterpolationSyntax(Configuration.SQUARE_BRACKET_INTERPOLATION_SYNTAX);
            cfg.setTagSyntax(Configuration.SQUARE_BRACKET_TAG_SYNTAX);
        }
        try {
            Template layout = new Template("document-layout", source, cfg);   // SINK: the layout body is template code
            LimitedWriter out = new LimitedWriter(MAX_OUTPUT, "The layout preview is larger than 64 KB.");
            layout.process(model, out);
            return out.toString();
        } catch (TemplateException | IOException e) {
            Params.rethrowFatal(e);
            throw new LabError("Template error: " + Params.engineMessage(e));
        }
    }
    // @endregion

    // @region secure
    static String renderSecure(String body, boolean square, Map<String, Object> model) throws LabError {
        // No template engine on the layout: merge fields are looked up and HTML-encoded, everything else is copied.
        Matcher fields = (square ? SQUARE_FIELD : MERGE_FIELD).matcher(body);
        StringBuilder out = new StringBuilder(body.length() + 256);
        int last = 0;
        while (fields.find()) {
            out.append(body, last, fields.start());
            String path = fields.group(1) != null ? fields.group(1) : fields.group(2);
            String value = lookup(model, path);
            if (value == null) {
                throw new LabError("The layout uses an unknown field: " + path + ".");
            }
            out.append(HTMLOutputFormat.INSTANCE.escapePlainText(value));
            last = fields.end();
        }
        out.append(body, last, body.length());
        return out.toString();
    }

    /** A text or number value at a dotted path of the model, formatted like the layout prints it; else null. */
    static String lookup(Map<String, Object> model, String path) {
        Object current = model;
        for (String part : path.split("\\.")) {
            if (!(current instanceof Map<?, ?> map)) {
                return null;
            }
            current = map.get(part);
        }
        if (current instanceof String s) {
            return s;
        }
        if (current instanceof Integer || current instanceof Long || current instanceof Short
                || current instanceof Byte || current instanceof BigInteger) {
            return current.toString();
        }
        if (current instanceof Number n) {
            try {
                return new BigDecimal(n.toString()).stripTrailingZeros().toPlainString();
            } catch (NumberFormatException e) {
                return null;
            }
        }
        return null;
    }
    // @endregion

    @Override
    public void warmUp() {
        Map<String, Object> params = new LinkedHashMap<>();
        params.put("customer", Map.of("name", "Warm-up Ltd", "contact_name", "Warm-up"));
        params.put("document", Map.of("title", "Statement", "reference", "ST-0"));
        params.put("org", Map.of("name", "NexaFlow", "legal_name", "NexaFlow Ltd"));
        Map<String, Object> model = model(params);
        for (int i = 0; i < 3; i++) {
            try {
                renderVulnerable("<h1>{document.title}</h1><p>{customer.name}</p>", false, model);
                renderVulnerable("<h1>[=document.title]</h1><p>{customer.name}</p>", true, model);
                renderSecure("<h1>{document.title}</h1><p>{customer.name}</p>", false, model);
                renderSecure("<h1>[=document.title]</h1><p>{customer.name}</p>", true, model);
            } catch (LabError ignored) {
                // warm-up only
            }
        }
    }
}
