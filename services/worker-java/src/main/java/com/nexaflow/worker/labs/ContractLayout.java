package com.nexaflow.worker.labs;

import freemarker.template.Configuration;
import freemarker.template.DefaultObjectWrapperBuilder;
import freemarker.template.SimpleObjectWrapper;
import freemarker.template.Template;
import freemarker.template.TemplateException;
import freemarker.core.TemplateClassResolver;

import java.io.IOException;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * Contract layouts (render-contracts).
 *
 * <p>Document designers maintain the FreeMarker layouts NexaFlow uses for contracts (MSA, SOW, NDA). The
 * layout editor in Admin → Templates previews a layout against a sample customer and contract.
 */
public final class ContractLayout implements Lab {
    static final String OPERATION = "layout.preview";
    static final int MAX_SOURCE = 20_000;
    static final int MAX_OUTPUT = 64 * 1024;

    @Override
    public String labId() {
        return "ssti-adv-contract-layout";
    }

    @Override
    public Map<String, Long> budgets() {
        return Map.of(OPERATION, 5_000L);
    }

    @Override
    public Map<String, Object> execute(String operation, String mode, Map<String, Object> params) throws LabError {
        String source = Params.str(params, "source");
        if (source.isBlank()) {
            throw new LabError("Enter a layout to preview.");
        }
        if (source.length() > MAX_SOURCE) {
            throw new LabError("The layout is longer than the 20,000 character limit.");
        }
        Map<String, Object> sample = Params.map(params, "sample");
        Map<String, Object> model = new LinkedHashMap<>();
        model.put("customer", Params.plainMap(sample, "customer"));
        model.put("contract", Params.plainMap(sample, "contract"));
        model.put("org", Params.plainMap(sample, "org"));
        String html = SECURE.equals(mode) ? previewSecure(source, model) : previewVulnerable(source, model);
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("html", html);
        return result;
    }

    // @region vulnerable
    static String previewVulnerable(String source, Map<String, Object> model) throws LabError {
        Configuration cfg = FreeMarkerSupport.baseConfiguration();
        // Layouts are written by our own document designers, so the full engine is available to them.
        cfg.setNewBuiltinClassResolver(TemplateClassResolver.UNRESTRICTED_RESOLVER);
        cfg.setAPIBuiltinEnabled(true);
        cfg.setObjectWrapper(new DefaultObjectWrapperBuilder(FreeMarkerSupport.VERSION).build());
        try {
            Template layout = new Template("contract-layout", source, cfg);   // designer-supplied source
            LimitedWriter out = new LimitedWriter(MAX_OUTPUT, "The preview is larger than 64 KB.");
            layout.process(model, out);
            return out.toString();
        } catch (TemplateException | IOException e) {
            Params.rethrowFatal(e);
            throw new LabError("Template error: " + Params.engineMessage(e));
        }
    }
    // @endregion

    // @region secure
    static String previewSecure(String source, Map<String, Object> model) throws LabError {
        Configuration cfg = FreeMarkerSupport.baseConfiguration();
        // Layout authors get the template language and nothing else:
        //  - ?new cannot instantiate any class (no ObjectConstructor, Execute, JythonRuntime ...)
        //  - ?api cannot reach the Java API of the wrapped objects
        //  - SimpleObjectWrapper exposes maps, lists, strings, numbers, booleans and dates only:
        //    no Java object, method or class is reachable from the template.
        cfg.setNewBuiltinClassResolver(TemplateClassResolver.ALLOWS_NOTHING_RESOLVER);
        cfg.setAPIBuiltinEnabled(false);
        cfg.setObjectWrapper(new SimpleObjectWrapper(FreeMarkerSupport.VERSION));
        try {
            Template layout = new Template("contract-layout", source, cfg);
            LimitedWriter out = new LimitedWriter(MAX_OUTPUT, "The preview is larger than 64 KB.");
            layout.process(model, out);   // model: plain maps of display values only
            return out.toString();
        } catch (TemplateException | IOException e) {
            Params.rethrowFatal(e);
            int line = FreeMarkerSupport.line(e);
            throw new LabError(line > 0
                    ? "The layout could not be rendered (line " + line + ")."
                    : "The layout could not be rendered.");
        }
    }
    // @endregion

    @Override
    public void warmUp() {
        Map<String, Object> model = new LinkedHashMap<>();
        model.put("customer", Map.of("name", "Warm-up Ltd"));
        model.put("contract", Map.of("number", "W-1", "term_months", 24));
        model.put("org", Map.of("name", "NexaFlow"));
        String layout = "<h1>${customer.name?upper_case}</h1><#if contract.term_months gt 12>${contract.number}</#if>";
        for (int i = 0; i < 3; i++) {
            try {
                previewVulnerable(layout, model);
                previewSecure(layout, model);
            } catch (LabError ignored) {
                // warm-up only
            }
        }
    }
}
