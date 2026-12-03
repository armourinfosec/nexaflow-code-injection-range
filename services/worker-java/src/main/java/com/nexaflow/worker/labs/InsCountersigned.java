package com.nexaflow.worker.labs;

import freemarker.core.TemplateClassResolver;
import freemarker.template.Configuration;
import freemarker.template.DefaultObjectWrapperBuilder;
import freemarker.template.SimpleObjectWrapper;
import freemarker.template.Template;
import freemarker.template.TemplateException;
import org.springframework.expression.EvaluationContext;
import org.springframework.expression.EvaluationException;
import org.springframework.expression.Expression;
import org.springframework.expression.ExpressionParser;
import org.springframework.expression.ParseException;
import org.springframework.expression.spel.SpelEvaluationException;
import org.springframework.expression.spel.SpelMessage;
import org.springframework.expression.spel.standard.SpelExpressionParser;
import org.springframework.expression.spel.support.SimpleEvaluationContext;

import java.io.IOException;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;

/**
 * Contract approvals and countersigned layouts (api-soap-ins-countersigned).
 *
 * <p>ContractService's CheckApprovalCondition tests an approval condition, for example
 * {@code contract.value > office.approvalLimit or contract.termMonths > 36}, against a draft agreement before the
 * condition joins the contracts office's policy. Contract layouts are uploaded on the Contract layouts page; the
 * contracts office countersigns the layouts it has reviewed (HMAC-SHA256 of the body with the office's countersign
 * key), and RenderCountersigned prints an agreement with a stored layout.
 */
public final class InsCountersigned implements Lab {
    static final String APPROVAL_CHECK = "contract.approval_check";
    static final String UPLOAD = "contract_layout.upload";
    static final String LIST = "contract_layout.list";
    static final String RENDER = "contract.render_countersigned";
    static final String KEY_LABEL = "countersign-key";
    static final int KEY_LENGTH = 24;
    static final int MAX_CONDITION = 500;
    static final int MAX_NAME = 120;
    static final int MAX_LAYOUT = 20_000;
    static final int MAX_OUTPUT = 64 * 1024;
    static final Pattern SIGNATURE = Pattern.compile("^[0-9a-f]{64}$");
    static final Pattern LAYOUT_ID = Pattern.compile("^cl_[0-9a-f]{8}$");
    private static final ExpressionParser PARSER = new SpelExpressionParser();

    @Override
    public String labId() {
        return "api-soap-ins-countersigned";
    }

    @Override
    public Map<String, Long> budgets() {
        return Map.of(APPROVAL_CHECK, 4_000L, UPLOAD, 3_000L, LIST, 3_000L, RENDER, 5_000L);
    }

    @Override
    public Map<String, Object> execute(String operation, String mode, Map<String, Object> params) throws LabError {
        boolean secure = SECURE.equals(mode);
        return switch (operation) {
            case APPROVAL_CHECK -> secure ? secureApprovalCheck(params) : vulnerableApprovalCheck(params);
            case UPLOAD -> upload(params);
            case LIST -> list();
            case RENDER -> secure ? secureRender(params) : vulnerableRender(params);
            default -> throw new LabError("Unknown operation.");
        };
    }

    static String countersignKey() {
        return Chain.derive(KEY_LABEL, KEY_LENGTH);
    }

    static Chain.RecordStore layouts() {
        return new Chain.RecordStore("contract-layouts", "cl_");
    }

    // @region vulnerable
    /** The approval request a condition is checked against; office is the contracts office's policy. */
    static Map<String, Object> vulnerableApprovalCheck(Map<String, Object> params) throws LabError {
        String condition = condition(params);
        Office office = new Office(countersignKey());     // the office record, as the contract service holds it
        ApprovalRequest root = ApprovalRequest.from(Params.map(params, "approval"), office);
        // Read-only data binding: properties and operators only, no types, constructors or methods.
        return Map.of("approved", evaluate(condition, root));   // SINK (blind): one bit per request
    }

    /** Countersigned layouts were reviewed by the contracts office, so they get the full template engine. */
    static Map<String, Object> vulnerableRender(Map<String, Object> params) throws LabError {
        Map<String, Object> layout = storedLayout(params);
        boolean countersigned = Boolean.TRUE.equals(layout.get("countersigned"));
        Configuration cfg = FreeMarkerSupport.baseConfiguration();
        if (countersigned) {
            cfg.setNewBuiltinClassResolver(TemplateClassResolver.UNRESTRICTED_RESOLVER);    // "trusted" layouts
            cfg.setObjectWrapper(new DefaultObjectWrapperBuilder(FreeMarkerSupport.VERSION).build());
        } else {
            cfg.setNewBuiltinClassResolver(TemplateClassResolver.SAFER_RESOLVER);
            cfg.setObjectWrapper(new SimpleObjectWrapper(FreeMarkerSupport.VERSION));
        }
        cfg.setAPIBuiltinEnabled(false);
        try {
            String html = render(cfg, String.valueOf(layout.get("body")), model(params));   // SINK: stored layout source
            return renderResult(layout, html);
        } catch (TemplateException | IOException e) {
            Params.rethrowFatal(e);
            throw new LabError("Template error: " + Params.engineMessage(e));
        }
    }
    // @endregion

    // @region secure
    static Map<String, Object> secureApprovalCheck(Map<String, Object> params) throws LabError {
        String condition = condition(params);
        // The office's credentials stay with the contract service: conditions see its policy values only.
        ApprovalRequest root = ApprovalRequest.from(Params.map(params, "approval"), new PolicyOffice());
        return Map.of("approved", evaluate(condition, root));
    }

    static Map<String, Object> secureRender(Map<String, Object> params) throws LabError {
        Map<String, Object> layout = storedLayout(params);
        Configuration cfg = FreeMarkerSupport.baseConfiguration();
        // A countersignature records a review; it does not widen what a layout can do. Every layout gets the
        // template language only: no class instantiation, no ?api, plain maps of display values.
        cfg.setNewBuiltinClassResolver(TemplateClassResolver.ALLOWS_NOTHING_RESOLVER);
        cfg.setAPIBuiltinEnabled(false);
        cfg.setObjectWrapper(new SimpleObjectWrapper(FreeMarkerSupport.VERSION));
        try {
            return renderResult(layout, render(cfg, String.valueOf(layout.get("body")), model(params)));
        } catch (TemplateException | IOException e) {
            Params.rethrowFatal(e);
            int line = FreeMarkerSupport.line(e);
            throw new LabError(line > 0 ? "The layout could not be rendered (line " + line + ")."
                    : "The layout could not be rendered.");
        }
    }
    // @endregion

    // ------------------------------------------------------------------ shared by both builds
    private static String condition(Map<String, Object> params) throws LabError {
        String condition = Params.str(params, "condition").strip();
        if (condition.isEmpty()) {
            throw new LabError("Enter an approval condition.");
        }
        if (condition.length() > MAX_CONDITION) {
            throw new LabError("The condition is longer than " + MAX_CONDITION + " characters.");
        }
        return condition;
    }

    private static boolean evaluate(String condition, ApprovalRequest root) throws LabError {
        try {
            Expression expression = PARSER.parseExpression(condition);
            EvaluationContext context = SimpleEvaluationContext.forReadOnlyDataBinding().build();
            Boolean approved = expression.getValue(context, root, Boolean.class);
            if (approved == null) {
                throw new LabError("The condition must evaluate to true or false.");
            }
            return approved;
        } catch (ParseException | EvaluationException e) {
            Params.rethrowFatal(e);
            if (e instanceof SpelEvaluationException se && (se.getMessageCode() == SpelMessage.INVALID_PATTERN
                    || se.getMessageCode() == SpelMessage.FLAWED_PATTERN)) {
                // A pattern built from request values must not be echoed back with the error.
                throw new LabError("The condition could not be evaluated: invalid regular expression.");
            }
            throw new LabError("The condition could not be evaluated: " + Params.engineMessage(e));
        }
    }

    static Map<String, Object> upload(Map<String, Object> params) throws LabError {
        String name = Params.str(params, "name").strip();
        String body = Params.str(params, "body");
        String countersignature = Params.str(params, "countersignature").strip().toLowerCase(java.util.Locale.ROOT);
        if (name.isEmpty() || body.isBlank()) {
            throw new LabError("A contract layout needs a name and a body.");
        }
        if (name.length() > MAX_NAME || body.length() > MAX_LAYOUT) {
            throw new LabError("The layout is longer than the 20,000 character limit.");
        }
        boolean countersigned = !countersignature.isEmpty();
        if (countersigned && (!SIGNATURE.matcher(countersignature).matches()
                || !Chain.same(countersignature, Chain.sign(countersignKey(), body)))) {
            throw new LabError("The countersignature does not match this layout.");
        }
        Map<String, Object> fields = new LinkedHashMap<>();
        fields.put("name", name);
        fields.put("body", body);
        fields.put("countersigned", countersigned);
        fields.put("uploaded_by", Params.str(params, "uploaded_by"));
        fields.put("uploaded_at", Instant.now().truncatedTo(ChronoUnit.SECONDS).toString());
        Map<String, Object> record = layouts().add(fields);
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("id", record.get("id"));
        result.put("name", name);
        result.put("countersigned", countersigned);
        return result;
    }

    static Map<String, Object> list() {
        List<Map<String, Object>> out = new ArrayList<>();
        for (Map<String, Object> r : layouts().all()) {
            Map<String, Object> item = new LinkedHashMap<>();
            for (String key : new String[] {"id", "name", "countersigned", "uploaded_by", "uploaded_at"}) {
                item.put(key, r.get(key));
            }
            out.add(item);
        }
        return Map.of("layouts", out);
    }

    private static Map<String, Object> storedLayout(Map<String, Object> params) throws LabError {
        String id = Params.str(params, "id").strip();
        Map<String, Object> layout = LAYOUT_ID.matcher(id).matches() ? layouts().get(id) : null;
        if (layout == null) {
            throw new LabError("Unknown contract layout.");
        }
        return layout;
    }

    private static Map<String, Object> model(Map<String, Object> params) {
        Map<String, Object> model = new LinkedHashMap<>();
        model.put("customer", Params.plainMap(params, "customer"));
        model.put("contract", Params.plainMap(params, "contract"));
        model.put("org", Params.plainMap(params, "org"));
        model.put("generated_on", Params.str(params, "generated_on"));
        model.put("signatory", Params.str(params, "signatory"));
        return model;
    }

    private static String render(Configuration cfg, String source, Map<String, Object> model)
            throws IOException, TemplateException {
        Template template = new Template("contract-layout", source, cfg);
        LimitedWriter out = new LimitedWriter(MAX_OUTPUT, "The agreement is larger than 64 KB.");
        template.process(model, out);
        return out.toString();
    }

    private static Map<String, Object> renderResult(Map<String, Object> layout, String html) {
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("id", layout.get("id"));
        result.put("name", layout.get("name"));
        result.put("countersigned", Boolean.TRUE.equals(layout.get("countersigned")));
        result.put("html", html);
        return result;
    }

    @Override
    public void warmUp() {
        Map<String, Object> approval = Map.of("contract", Map.of("number", "MSA-0000-26", "value", 120000.0,
                "termMonths", 24, "currency", "GBP", "paymentDays", 30, "startDate", "1 January 2026"),
                "customer", Map.of("name", "Warm-up Ltd", "accountNumber", "KRD-00000", "segment", "Gold"),
                "requestedBy", "warm-up");
        String layout = "<h1>${contract.number}</h1><#if contract.term_months gt 12>${customer.name?upper_case}</#if>";
        Map<String, Object> model = Map.of("customer", Map.of("name", "Warm-up Ltd"),
                "contract", Map.of("number", "MSA-0000-26", "term_months", 24));
        for (int i = 0; i < 3; i++) {
            try {
                evaluate("contract.value > office.approvalLimit or customer.segment == 'Gold'",
                        ApprovalRequest.from(approval, new Office("0".repeat(KEY_LENGTH))));
                evaluate("contract.termMonths > 36", ApprovalRequest.from(approval, new PolicyOffice()));
                for (TemplateClassResolver resolver : new TemplateClassResolver[] {
                        TemplateClassResolver.UNRESTRICTED_RESOLVER, TemplateClassResolver.ALLOWS_NOTHING_RESOLVER}) {
                    Configuration cfg = FreeMarkerSupport.baseConfiguration();
                    cfg.setNewBuiltinClassResolver(resolver);
                    cfg.setObjectWrapper(new SimpleObjectWrapper(FreeMarkerSupport.VERSION));
                    render(cfg, layout, model);
                }
            } catch (LabError | IOException | TemplateException | RuntimeException ignored) {
                // warm-up only
            }
        }
    }

    // ------------------------------------------------------------------ the approval request
    /** The contracts office's approval policy, as conditions see it. */
    public static class PolicyOffice {
        public String getName() { return "Kestrel Ridge Contracts Office"; }
        public String getLocation() { return "Leeds"; }
        public double getApprovalLimit() { return 250_000; }
        public String getCurrency() { return "GBP"; }
        public String getCountersignedBy() { return "Head of Commercial"; }
    }

    /** The contracts office record of the contract service, countersign key included. */
    public static final class Office extends PolicyOffice {
        private final String countersignKey;

        Office(String countersignKey) {
            this.countersignKey = countersignKey;
        }

        public String getCountersignKey() { return countersignKey; }
    }

    public static final class Contract {
        private final Map<String, Object> m;

        Contract(Map<String, Object> m) { this.m = m; }

        public String getNumber() { return text(m, "number"); }
        public double getValue() { return number(m, "value"); }
        public int getTermMonths() { return (int) number(m, "termMonths"); }
        public String getCurrency() { return text(m, "currency"); }
        public int getPaymentDays() { return (int) number(m, "paymentDays"); }
        public String getStartDate() { return text(m, "startDate"); }
    }

    public static final class Customer {
        private final Map<String, Object> m;

        Customer(Map<String, Object> m) { this.m = m; }

        public String getName() { return text(m, "name"); }
        public String getAccountNumber() { return text(m, "accountNumber"); }
        public String getSegment() { return text(m, "segment"); }
    }

    public static final class ApprovalRequest {
        private final Contract contract;
        private final Customer customer;
        private final String requestedBy;
        private final PolicyOffice office;

        private ApprovalRequest(Contract contract, Customer customer, String requestedBy, PolicyOffice office) {
            this.contract = contract;
            this.customer = customer;
            this.requestedBy = requestedBy;
            this.office = office;
        }

        static ApprovalRequest from(Map<String, Object> approval, PolicyOffice office) {
            return new ApprovalRequest(new Contract(Params.map(approval, "contract")),
                    new Customer(Params.map(approval, "customer")), text(approval, "requestedBy"), office);
        }

        public Contract getContract() { return contract; }
        public Customer getCustomer() { return customer; }
        public String getRequestedBy() { return requestedBy; }
        public PolicyOffice getOffice() { return office; }
    }

    private static String text(Map<String, Object> m, String key) {
        Object v = m == null ? null : m.get(key);
        return v == null || v instanceof Map || v instanceof List ? "" : String.valueOf(v);
    }

    private static double number(Map<String, Object> m, String key) {
        Object v = m == null ? null : m.get(key);
        if (v instanceof Number n) {
            return n.doubleValue();
        }
        try {
            return v == null ? 0 : Double.parseDouble(String.valueOf(v).replace(",", ""));
        } catch (NumberFormatException e) {
            return 0;
        }
    }
}
