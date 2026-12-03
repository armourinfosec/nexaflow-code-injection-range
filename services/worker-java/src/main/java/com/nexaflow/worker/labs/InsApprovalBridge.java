package com.nexaflow.worker.labs;

import freemarker.core.TemplateClassResolver;
import freemarker.template.Configuration;
import freemarker.template.SimpleObjectWrapper;
import freemarker.template.Template;
import freemarker.template.TemplateException;
import org.springframework.expression.EvaluationContext;
import org.springframework.expression.EvaluationException;
import org.springframework.expression.Expression;
import org.springframework.expression.ExpressionParser;
import org.springframework.expression.ParseException;
import org.springframework.expression.spel.standard.SpelExpressionParser;
import org.springframework.expression.spel.support.SimpleEvaluationContext;
import org.springframework.expression.spel.support.StandardEvaluationContext;

import java.io.IOException;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Approval notices and the ERP approval bridge (api-soap-ins-approval-bridge).
 *
 * <p>ApprovalService's PreviewNotice renders an approval notice template (FreeMarker) with a purchase request.
 * The ERP approval bridge calls EvaluateRouting with its own service account, {@code approvals-bridge}, to evaluate
 * the routing conditions it keeps in the ERP (SpEL) against a purchase request. The bridge's password is held by
 * this service.
 */
public final class InsApprovalBridge implements Lab {
    static final String NOTICE_PREVIEW = "approval.notice_preview";
    static final String BRIDGE_ROUTE = "approval.bridge_route";
    static final String BRIDGE_ACCOUNT = "approvals-bridge";
    static final String PASSWORD_LABEL = "bridge-password";
    static final int PASSWORD_LENGTH = 20;
    static final int MAX_TEMPLATE = 4_000;
    static final int MAX_CONDITION = 1_000;
    static final int MAX_OUTPUT = 64 * 1024;
    static final int MAX_VALUE = 4_000;
    private static final ExpressionParser PARSER = new SpelExpressionParser();

    @Override
    public String labId() {
        return "api-soap-ins-approval-bridge";
    }

    @Override
    public Map<String, Long> budgets() {
        return Map.of(NOTICE_PREVIEW, 4_000L, BRIDGE_ROUTE, 4_000L);
    }

    @Override
    public Map<String, Object> execute(String operation, String mode, Map<String, Object> params) throws LabError {
        boolean secure = SECURE.equals(mode);
        return switch (operation) {
            case NOTICE_PREVIEW -> secure ? secureNoticePreview(params) : vulnerableNoticePreview(params);
            case BRIDGE_ROUTE -> bridgeRoute(params, secure);
            default -> throw new LabError("Unknown operation.");
        };
    }

    static String bridgePassword() {
        return Chain.derive(PASSWORD_LABEL, PASSWORD_LENGTH);
    }

    private static Map<String, Object> bridgeRoute(Map<String, Object> params, boolean secure) throws LabError {
        // The bridge authenticates with its service account in both builds.
        if (!BRIDGE_ACCOUNT.equals(Params.str(params, "account").strip())
                || !Chain.same(Params.str(params, "password"), bridgePassword())) {
            return Map.of("authenticated", false);
        }
        String condition = Params.str(params, "condition").strip();
        if (condition.isEmpty()) {
            throw new LabError("Enter a routing condition.");
        }
        if (condition.length() > MAX_CONDITION) {
            throw new LabError("The routing condition is longer than " + MAX_CONDITION + " characters.");
        }
        BridgeRequest request = BridgeRequest.from(Params.map(params, "request"));
        return secure ? secureRoute(condition, request) : vulnerableRoute(condition, request);
    }

    // @region vulnerable
    static Map<String, Object> vulnerableNoticePreview(Map<String, Object> params) throws LabError {
        Map<String, Object> notice = notice(params);
        Map<String, Object> bridge = new LinkedHashMap<>();
        bridge.put("account", BRIDGE_ACCOUNT);
        bridge.put("endpoint", "/soap/ApprovalService");
        bridge.put("auth", "WS-Security UsernameToken");
        bridge.put("password", bridgePassword());      // the notice object carries the bridge's connection
        notice.put("bridge", bridge);
        try {
            return Map.of("html", render(template(params), notice));   // SINK: notice template over notice.*
        } catch (TemplateException | IOException e) {
            Params.rethrowFatal(e);
            throw new LabError("Template error: " + Params.engineMessage(e));
        }
    }

    static Map<String, Object> vulnerableRoute(String condition, BridgeRequest request) throws LabError {
        try {
            Expression expression = PARSER.parseExpression(condition);
            // Conditions come from the ERP over an authenticated service account, so they get the full language.
            StandardEvaluationContext context = new StandardEvaluationContext(request);
            Object value = expression.getValue(context);   // SINK: types, constructors and methods
            String text = String.valueOf(value);
            Map<String, Object> result = new LinkedHashMap<>();
            result.put("authenticated", true);
            result.put("matched", Boolean.TRUE.equals(value));
            result.put("value", text.length() > MAX_VALUE ? text.substring(0, MAX_VALUE) : text);
            return result;
        } catch (ParseException | EvaluationException e) {
            Params.rethrowFatal(e);
            throw new LabError("The routing condition could not be evaluated: " + Params.engineMessage(e));
        }
    }
    // @endregion

    // @region secure
    static Map<String, Object> secureNoticePreview(Map<String, Object> params) throws LabError {
        Map<String, Object> notice = notice(params);
        Map<String, Object> bridge = new LinkedHashMap<>();
        bridge.put("account", BRIDGE_ACCOUNT);        // display values only: the password stays with the service
        bridge.put("endpoint", "/soap/ApprovalService");
        bridge.put("auth", "WS-Security UsernameToken");
        notice.put("bridge", bridge);
        try {
            return Map.of("html", render(template(params), notice));
        } catch (TemplateException | IOException e) {
            Params.rethrowFatal(e);
            int line = FreeMarkerSupport.line(e);
            throw new LabError(line > 0 ? "The notice could not be rendered (line " + line + ")."
                    : "The notice could not be rendered.");
        }
    }

    static Map<String, Object> secureRoute(String condition, BridgeRequest request) throws LabError {
        try {
            Expression expression = PARSER.parseExpression(condition);
            // Read-only data binding: the request's properties and operators only; every condition is a Boolean.
            EvaluationContext context = SimpleEvaluationContext.forReadOnlyDataBinding().build();
            Boolean matched = expression.getValue(context, request, Boolean.class);
            if (matched == null) {
                throw new LabError("The routing condition must evaluate to true or false.");
            }
            Map<String, Object> result = new LinkedHashMap<>();
            result.put("authenticated", true);
            result.put("matched", matched);
            result.put("value", String.valueOf(matched));
            return result;
        } catch (ParseException | EvaluationException e) {
            Params.rethrowFatal(e);
            throw new LabError("The routing condition could not be evaluated: " + Params.engineMessage(e));
        }
    }
    // @endregion

    // ------------------------------------------------------------------ shared by both builds
    private static String template(Map<String, Object> params) throws LabError {
        String template = Params.str(params, "template");
        if (template.isBlank()) {
            throw new LabError("Enter a notice template.");
        }
        if (template.length() > MAX_TEMPLATE) {
            throw new LabError("The notice template is longer than " + MAX_TEMPLATE + " characters.");
        }
        return template;
    }

    private static Map<String, Object> notice(Map<String, Object> params) {
        Map<String, Object> notice = new LinkedHashMap<>(Params.plainMap(params, "notice"));
        notice.remove("bridge");
        return notice;
    }

    /** Both builds: no class instantiation, no ?api, plain hashes of display values. */
    private static String render(String source, Map<String, Object> notice) throws IOException, TemplateException {
        Configuration cfg = FreeMarkerSupport.baseConfiguration();
        cfg.setNewBuiltinClassResolver(TemplateClassResolver.SAFER_RESOLVER);
        cfg.setAPIBuiltinEnabled(false);
        cfg.setObjectWrapper(new SimpleObjectWrapper(FreeMarkerSupport.VERSION));
        Template template = new Template("approval-notice", source, cfg);
        LimitedWriter out = new LimitedWriter(MAX_OUTPUT, "The notice is larger than 64 KB.");
        template.process(Map.of("notice", notice), out);
        return out.toString();
    }

    @Override
    public void warmUp() {
        BridgeRequest request = BridgeRequest.from(Map.of("number", "PR-0000", "amount", 6200.0, "currency", "GBP",
                "department", "Operations", "costCenter", "OPS-100", "category", "Equipment"));
        Map<String, Object> notice = new LinkedHashMap<>();
        notice.put("request", Map.of("number", "PR-0000", "amount", "6,200.00", "currency", "GBP"));
        notice.put("approver", Map.of("full_name", "Warm-up"));
        for (int i = 0; i < 3; i++) {
            try {
                render("<p>${notice.request.number}: ${notice.request.amount} ${notice.request.currency}</p>", notice);
                vulnerableRoute("amount > 5000 and department == 'Operations'", request);
                secureRoute("amount > 5000 and department == 'Operations'", request);
            } catch (LabError | IOException | TemplateException | RuntimeException ignored) {
                // warm-up only
            }
        }
    }

    /** The purchase request a routing condition is evaluated against. */
    public static final class BridgeRequest {
        private final String number;
        private final double amount;
        private final String currency;
        private final String department;
        private final String costCenter;
        private final String vendor;
        private final String category;
        private final String requester;

        private BridgeRequest(Map<String, Object> m, double amount) {
            this.number = text(m, "number");
            this.amount = amount;
            this.currency = text(m, "currency");
            this.department = text(m, "department");
            this.costCenter = text(m, "costCenter");
            this.vendor = text(m, "vendor");
            this.category = text(m, "category");
            this.requester = text(m, "requester");
        }

        static BridgeRequest from(Map<String, Object> m) {
            Object amount = m.get("amount");
            double value;
            if (amount instanceof Number n) {
                value = n.doubleValue();
            } else {
                try {
                    value = amount == null ? 0 : Double.parseDouble(String.valueOf(amount).replace(",", ""));
                } catch (NumberFormatException e) {
                    value = 0;
                }
            }
            return new BridgeRequest(m, value);
        }

        private static String text(Map<String, Object> m, String key) {
            Object v = m.get(key);
            return v == null || v instanceof Map || v instanceof List ? "" : String.valueOf(v);
        }

        public String getNumber() { return number; }
        public double getAmount() { return amount; }
        public String getCurrency() { return currency; }
        public String getDepartment() { return department; }
        public String getCostCenter() { return costCenter; }
        public String getVendor() { return vendor; }
        public String getCategory() { return category; }
        public String getRequester() { return requester; }
    }
}
