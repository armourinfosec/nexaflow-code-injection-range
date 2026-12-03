package com.nexaflow.worker.labs;

import org.springframework.expression.EvaluationContext;
import org.springframework.expression.EvaluationException;
import org.springframework.expression.Expression;
import org.springframework.expression.ExpressionParser;
import org.springframework.expression.ParseException;
import org.springframework.expression.spel.standard.SpelExpressionParser;
import org.springframework.expression.spel.support.SimpleEvaluationContext;
import org.springframework.expression.spel.support.StandardEvaluationContext;

import java.util.LinkedHashMap;
import java.util.Map;

/**
 * Routing rule evaluation for the workflow designer (api-internal-rules).
 *
 * <p>The workflow designer checks a routing condition such as {@code amount > 25000 and department == 'Finance'}
 * against an existing purchase request before the rule is saved.
 */
public final class InternalRules implements Lab {
    static final String OPERATION = "rule.evaluate";
    static final int MAX_CONDITION = 500;
    static final int MAX_SECURE_CONDITION = 300;
    static final int MAX_VALUE = 64 * 1024;
    private static final ExpressionParser PARSER = new SpelExpressionParser();

    @Override
    public String labId() {
        return "api-rest-internal-rules";
    }

    @Override
    public Map<String, Long> budgets() {
        return Map.of(OPERATION, 3_000L);
    }

    @Override
    public Map<String, Object> execute(String operation, String mode, Map<String, Object> params) throws LabError {
        String condition = Params.str(params, "condition").strip();
        if (condition.isEmpty()) {
            throw new LabError("Enter a condition to evaluate.");
        }
        RoutingRequest request = RoutingRequest.from(Params.map(params, "request"));
        Object value = SECURE.equals(mode) ? evaluateSecure(condition, request) : evaluateVulnerable(condition, request);
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("value", jsonValue(value));
        result.put("matched", Boolean.TRUE.equals(value));
        return result;
    }

    // @region vulnerable
    static Object evaluateVulnerable(String condition, RoutingRequest request) throws LabError {
        if (condition.length() > MAX_CONDITION) {
            throw new LabError("The condition is longer than 500 characters.");
        }
        try {
            Expression expression = PARSER.parseExpression(condition);
            StandardEvaluationContext context = new StandardEvaluationContext(request);
            return expression.getValue(context);   // SINK: full SpEL (types, constructors, method calls)
        } catch (ParseException | EvaluationException e) {
            Params.rethrowFatal(e);
            throw new LabError("Condition error: " + Params.engineMessage(e));
        }
    }
    // @endregion

    // @region secure
    static Boolean evaluateSecure(String condition, RoutingRequest request) throws LabError {
        if (condition.length() > MAX_SECURE_CONDITION) {
            throw new LabError("The condition is too long (300 characters at most).");
        }
        try {
            Expression expression = PARSER.parseExpression(condition);
            // Read-only data binding: the request's properties and operators only. No T(...) type references,
            // no constructors, no bean references, no assignments; the result must be a Boolean.
            EvaluationContext context = SimpleEvaluationContext.forReadOnlyDataBinding().build();
            Boolean matched = expression.getValue(context, request, Boolean.class);
            if (matched == null) {
                throw new LabError("The condition is not valid: it must evaluate to true or false.");
            }
            return matched;
        } catch (ParseException | EvaluationException e) {
            Params.rethrowFatal(e);
            throw new LabError("The condition is not valid: unsupported expression.");
        }
    }
    // @endregion

    private static Object jsonValue(Object value) {
        if (value == null || value instanceof Boolean || value instanceof Number) {
            return value;
        }
        String text = String.valueOf(value);
        return text.length() > MAX_VALUE ? text.substring(0, MAX_VALUE) : text;
    }

    @Override
    public void warmUp() {
        RoutingRequest sample = RoutingRequest.from(Map.of("number", "PR-2026-0000", "amount", 30000,
                "department", "Finance", "costCenter", "FIN-210", "category", "Software", "currency", "GBP"));
        for (int i = 0; i < 3; i++) {
            try {
                evaluateVulnerable("amount > 25000 and department == 'Finance'", sample);
                evaluateSecure("amount > 25000 and department == 'Finance'", sample);
            } catch (LabError ignored) {
                // warm-up only
            }
        }
    }

    /** The purchase request a routing condition is checked against. */
    public static final class RoutingRequest {
        private final String number;
        private final double amount;
        private final String currency;
        private final String department;
        private final String costCenter;
        private final String category;
        private final String vendor;
        private final String requester;

        RoutingRequest(String number, double amount, String currency, String department, String costCenter,
                       String category, String vendor, String requester) {
            this.number = number;
            this.amount = amount;
            this.currency = currency;
            this.department = department;
            this.costCenter = costCenter;
            this.category = category;
            this.vendor = vendor;
            this.requester = requester;
        }

        static RoutingRequest from(Map<String, Object> m) {
            Object amount = m.get("amount");
            double value;
            if (amount instanceof Number n) {
                value = n.doubleValue();
            } else {
                try {
                    value = amount == null ? 0 : Double.parseDouble(String.valueOf(amount));
                } catch (NumberFormatException e) {
                    value = 0;
                }
            }
            return new RoutingRequest(text(m, "number"), value, text(m, "currency"), text(m, "department"),
                    text(m, "costCenter"), text(m, "category"), text(m, "vendor"), text(m, "requester"));
        }

        private static String text(Map<String, Object> m, String key) {
            Object v = m.get(key);
            return v == null || v instanceof Map || v instanceof java.util.List ? null : String.valueOf(v);
        }

        public String getNumber() { return number; }
        public double getAmount() { return amount; }
        public String getCurrency() { return currency; }
        public String getDepartment() { return department; }
        public String getCostCenter() { return costCenter; }
        public String getCategory() { return category; }
        public String getVendor() { return vendor; }
        public String getRequester() { return requester; }
    }
}
