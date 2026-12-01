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
 * Approval routing conditions (rules-approvals).
 *
 * <p>Operations teams decide which approver a purchase request goes to with conditions such as
 * {@code amount > 25000 and department == 'Finance'}. The rule editor's "Test condition" button evaluates
 * a condition against a sample request.
 */
public final class ApprovalCondition implements Lab {
    static final String OPERATION = "routing.test";
    static final int MAX_CONDITION = 500;
    static final int MAX_SECURE_CONDITION = 300;
    static final int MAX_VALUE = 64 * 1024;
    private static final ExpressionParser PARSER = new SpelExpressionParser();

    @Override
    public String labId() {
        return "ci-java-approval-condition";
    }

    @Override
    public Map<String, Long> budgets() {
        return Map.of(OPERATION, 3_000L);
    }

    @Override
    public Map<String, Object> execute(String operation, String mode, Map<String, Object> params) throws LabError {
        String condition = Params.str(params, "condition").strip();
        if (condition.isEmpty()) {
            throw new LabError("Enter a condition to test.");
        }
        ApprovalRequest request = ApprovalRequest.from(Params.map(params, "request"));
        Object value = SECURE.equals(mode) ? evaluateSecure(condition, request) : evaluateVulnerable(condition, request);
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("value", jsonValue(value));
        result.put("matched", Boolean.TRUE.equals(value));
        return result;
    }

    // @region vulnerable
    static Object evaluateVulnerable(String condition, ApprovalRequest request) throws LabError {
        if (condition.length() > MAX_CONDITION) {
            throw new LabError("The condition is longer than 500 characters.");
        }
        try {
            Expression expression = PARSER.parseExpression(condition);
            StandardEvaluationContext context = new StandardEvaluationContext(request);
            return expression.getValue(context);   // full SpEL: types, constructors, method calls, beans
        } catch (ParseException | EvaluationException e) {
            Params.rethrowFatal(e);
            throw new LabError("Condition error: " + Params.engineMessage(e));
        }
    }
    // @endregion

    // @region secure
    static Boolean evaluateSecure(String condition, ApprovalRequest request) throws LabError {
        if (condition.length() > MAX_SECURE_CONDITION) {
            throw new LabError("The condition is too long (300 characters at most).");
        }
        try {
            Expression expression = PARSER.parseExpression(condition);
            // Read-only data binding: properties of the request and operators only. No T(...) type
            // references, no constructors, no bean references, no assignments.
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
        ApprovalRequest sample = ApprovalRequest.from(Map.of("amount", 30000, "department", "Finance",
                "costCenter", "FIN-210", "vendor", "Northwind", "category", "Software", "currency", "GBP"));
        for (int i = 0; i < 3; i++) {
            try {
                evaluateVulnerable("amount > 25000 and department == 'Finance'", sample);
                evaluateSecure("costCenter matches 'FIN-.*'", sample);
            } catch (LabError ignored) {
                // warm-up only
            }
        }
    }

    /** The purchase request a condition is evaluated against. */
    public static final class ApprovalRequest {
        private final double amount;
        private final String currency;
        private final String department;
        private final String costCenter;
        private final String vendor;
        private final String category;
        private final String requester;

        ApprovalRequest(double amount, String currency, String department, String costCenter, String vendor,
                        String category, String requester) {
            this.amount = amount;
            this.currency = currency;
            this.department = department;
            this.costCenter = costCenter;
            this.vendor = vendor;
            this.category = category;
            this.requester = requester;
        }

        static ApprovalRequest from(Map<String, Object> m) {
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
            return new ApprovalRequest(value, text(m, "currency"), text(m, "department"), text(m, "costCenter"),
                    text(m, "vendor"), text(m, "category"), text(m, "requester"));
        }

        private static String text(Map<String, Object> m, String key) {
            Object v = m.get(key);
            return v == null ? null : String.valueOf(v);
        }

        public double getAmount() { return amount; }
        public String getCurrency() { return currency; }
        public String getDepartment() { return department; }
        public String getCostCenter() { return costCenter; }
        public String getVendor() { return vendor; }
        public String getCategory() { return category; }
        public String getRequester() { return requester; }
    }
}
