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
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Approval document templates, approval delegations and legacy routing (api-gql-ins-delegated-routing).
 *
 * <p>The approvals API checks that an approval document template renders before it is saved (the check only says
 * whether the template produced any text). An approver who holds the current delegate code of the finance approvals
 * desk can take over its delegation for eight hours, which lets them simulate the routing conditions of the legacy
 * approval router (SpEL) against a purchase request.
 */
public final class InsDelegatedRouting implements Lab {
    static final String TEMPLATE_CHECK = "document_template.check";
    static final String DELEGATION_GRANT = "delegation.grant";
    static final String DELEGATION_STATUS = "delegation.status";
    static final String LEGACY_ROUTE = "legacy_route.simulate";
    static final String CODE_LABEL = "approval-delegate-code";
    static final int CODE_LENGTH = 16;
    static final String DELEGATE = "Finance approvals desk";
    static final String EXPIRES = "31 Dec 2026";
    static final String SCOPE = "legacy-routing";
    static final long DELEGATION_SECONDS = 8 * 60 * 60;
    static final String GRANTS = "approval-delegations";
    static final int MAX_LAYOUT = 4_000;
    static final int MAX_CONDITION = 1_000;
    static final int MAX_OUTPUT = 64 * 1024;
    static final int MAX_VALUE = 4_000;
    private static final ExpressionParser PARSER = new SpelExpressionParser();

    @Override
    public String labId() {
        return "api-gql-ins-delegated-routing";
    }

    @Override
    public Map<String, Long> budgets() {
        return Map.of(TEMPLATE_CHECK, 4_000L, DELEGATION_GRANT, 3_000L, DELEGATION_STATUS, 3_000L,
                LEGACY_ROUTE, 4_000L);
    }

    @Override
    public Map<String, Object> execute(String operation, String mode, Map<String, Object> params) throws LabError {
        boolean secure = SECURE.equals(mode);
        return switch (operation) {
            case TEMPLATE_CHECK -> secure ? secureTemplateCheck(params) : vulnerableTemplateCheck(params);
            case DELEGATION_GRANT -> grant(params);
            case DELEGATION_STATUS -> Map.of("delegated", delegated(Params.str(params, "account")));
            case LEGACY_ROUTE -> legacyRoute(params, secure);
            default -> throw new LabError("Unknown operation.");
        };
    }

    static String delegateCode() {
        return Chain.derive(CODE_LABEL, CODE_LENGTH);
    }

    // ------------------------------------------------------------------ delegations (both builds)
    private static Map<String, Object> grant(Map<String, Object> params) throws LabError {
        String account = Params.str(params, "account").strip();
        if (account.isEmpty()) {
            throw new LabError("Enter an account.");
        }
        if (!Chain.same(Params.str(params, "code"), delegateCode())) {
            throw new LabError("The delegate code is not valid.");
        }
        Map<String, Object> record = new LinkedHashMap<>();
        record.put("account", account);
        record.put("scope", SCOPE);
        record.put("granted_at", Instant.now().getEpochSecond());
        new Chain.RecordStore(GRANTS, "dg_").add(record);
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("granted", true);
        result.put("account", account);
        result.put("scope", SCOPE);
        result.put("expires_in", DELEGATION_SECONDS);
        return result;
    }

    /** True while the account holds a delegation granted in the last eight hours (records are wiped at reset). */
    static boolean delegated(String account) {
        String name = account == null ? "" : account.strip();
        if (name.isEmpty()) {
            return false;
        }
        long now = Instant.now().getEpochSecond();
        for (Map<String, Object> record : new Chain.RecordStore(GRANTS, "dg_").all()) {
            if (name.equals(record.get("account")) && SCOPE.equals(record.get("scope"))
                    && record.get("granted_at") instanceof Number at && now - at.longValue() < DELEGATION_SECONDS) {
                return true;
            }
        }
        return false;
    }

    private static Map<String, Object> legacyRoute(Map<String, Object> params, boolean secure) throws LabError {
        if (!delegated(Params.str(params, "account"))) {
            throw new LabError("Legacy routing needs an approval delegation.");
        }
        String condition = Params.str(params, "condition").strip();
        if (condition.isEmpty()) {
            throw new LabError("Enter a routing condition.");
        }
        if (condition.length() > MAX_CONDITION) {
            throw new LabError("The routing condition is longer than " + MAX_CONDITION + " characters.");
        }
        RoutingRequest request = RoutingRequest.from(Params.map(params, "request"));
        return secure ? secureRoute(condition, request) : vulnerableRoute(condition, request);
    }

    // @region vulnerable
    static Map<String, Object> vulnerableTemplateCheck(Map<String, Object> params) throws LabError {
        String layout = layout(params);
        Map<String, Object> approval = approval(params);
        Map<String, Object> delegation = new LinkedHashMap<>();
        delegation.put("delegate", DELEGATE);
        delegation.put("code", delegateCode());       // the approval object carries the desk's delegate code
        delegation.put("expires", EXPIRES);
        approval.put("delegation", delegation);
        return Map.of("renders", renders(layout, approval));   // SINK: template over approval.*, one bit out
    }

    static Map<String, Object> vulnerableRoute(String condition, RoutingRequest request) throws LabError {
        try {
            Expression expression = PARSER.parseExpression(condition);
            // The legacy router evaluated its conditions with the full language; delegated approvers get the same.
            StandardEvaluationContext context = new StandardEvaluationContext(request);
            Object value = expression.getValue(context);   // SINK: types, constructors and methods
            String text = String.valueOf(value);
            Map<String, Object> result = new LinkedHashMap<>();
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
    static Map<String, Object> secureTemplateCheck(Map<String, Object> params) throws LabError {
        String layout = layout(params);
        Map<String, Object> approval = approval(params);
        Map<String, Object> delegation = new LinkedHashMap<>();
        delegation.put("delegate", DELEGATE);         // display values only: the delegate code stays with the service
        delegation.put("expires", EXPIRES);
        approval.put("delegation", delegation);
        return Map.of("renders", renders(layout, approval));
    }

    static Map<String, Object> secureRoute(String condition, RoutingRequest request) throws LabError {
        try {
            Expression expression = PARSER.parseExpression(condition);
            // Read-only data binding: the request's properties and operators only; every condition is a Boolean.
            EvaluationContext context = SimpleEvaluationContext.forReadOnlyDataBinding().build();
            Boolean matched = expression.getValue(context, request, Boolean.class);
            if (matched == null) {
                throw new LabError("The routing condition is not valid: unsupported expression.");
            }
            Map<String, Object> result = new LinkedHashMap<>();
            result.put("matched", matched);
            result.put("value", String.valueOf(matched));
            return result;
        } catch (ParseException | EvaluationException e) {
            Params.rethrowFatal(e);
            throw new LabError("The routing condition is not valid: unsupported expression.");
        }
    }
    // @endregion

    // ------------------------------------------------------------------ shared by both builds
    private static String layout(Map<String, Object> params) throws LabError {
        String layout = Params.str(params, "layout");
        if (layout.isBlank()) {
            throw new LabError("Enter a document template.");
        }
        if (layout.length() > MAX_LAYOUT) {
            throw new LabError("The document template is longer than 4,000 characters.");
        }
        return layout;
    }

    /** The purchase request and its approver, as plain maps of display values. */
    private static Map<String, Object> approval(Map<String, Object> params) {
        Map<String, Object> given = Params.map(params, "approval");
        Map<String, Object> approval = new LinkedHashMap<>();
        approval.put("request", Params.plainMap(given, "request"));
        approval.put("approver", Params.plainMap(given, "approver"));
        return approval;
    }

    /**
     * Both builds: no class instantiation, no ?api, plain hashes. Only whether the template printed any text is
     * reported; a template that fails to render is reported as not rendering.
     */
    private static boolean renders(String source, Map<String, Object> approval) {
        Configuration cfg = FreeMarkerSupport.baseConfiguration();
        cfg.setNewBuiltinClassResolver(TemplateClassResolver.SAFER_RESOLVER);
        cfg.setAPIBuiltinEnabled(false);
        cfg.setObjectWrapper(new SimpleObjectWrapper(FreeMarkerSupport.VERSION));
        try {
            Template template = new Template("approval-document", source, cfg);
            LimitedWriter out = new LimitedWriter(MAX_OUTPUT, "The document is larger than 64 KB.");
            template.process(Map.of("approval", approval), out);
            return !out.toString().isBlank();
        } catch (TemplateException | IOException | RuntimeException e) {
            Params.rethrowFatal(e);
            return false;
        }
    }

    @Override
    public void warmUp() {
        RoutingRequest request = RoutingRequest.from(Map.of("number", "PR-0000", "amount", 28400.0, "currency", "GBP",
                "department", "Finance", "costCenter", "FIN-200", "category", "Services"));
        Map<String, Object> approval = new LinkedHashMap<>();
        approval.put("request", Map.of("number", "PR-0000", "amount", "28,400.00", "currency", "GBP"));
        approval.put("approver", Map.of("full_name", "Warm-up"));
        for (int i = 0; i < 3; i++) {
            try {
                renders("<p>${approval.request.number} for ${approval.request.amount}</p>", approval);
                vulnerableRoute("amount > 25000 and department == 'Finance'", request);
                secureRoute("amount > 25000 and department == 'Finance'", request);
            } catch (LabError | RuntimeException ignored) {
                // warm-up only
            }
        }
    }

    /** The purchase request a legacy routing condition is evaluated against. */
    public static final class RoutingRequest {
        private final String number;
        private final double amount;
        private final String currency;
        private final String department;
        private final String costCenter;
        private final String category;
        private final String requester;

        private RoutingRequest(Map<String, Object> m, double amount) {
            this.number = text(m, "number");
            this.amount = amount;
            this.currency = text(m, "currency");
            this.department = text(m, "department");
            this.costCenter = text(m, "costCenter");
            this.category = text(m, "category");
            this.requester = text(m, "requester");
        }

        static RoutingRequest from(Map<String, Object> m) {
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
            return new RoutingRequest(m, value);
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
        public String getCategory() { return category; }
        public String getRequester() { return requester; }
    }
}
