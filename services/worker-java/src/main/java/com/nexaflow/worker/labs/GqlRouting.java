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
 * Approval route simulation in the workflow designer's GraphQL API (api-gql-approval-mutation).
 *
 * <p>The workflow designer's {@code simulateRoute} mutation tests an approval routing condition such as
 * {@code amount > 25000 and department == 'Finance'} against a simulated purchase request, so a process owner
 * can see which requests a route would catch before publishing it.
 */
public final class GqlRouting implements Lab {
    static final String OPERATION = "api.gql.routing";
    static final int MAX_CONDITION = 500;
    static final int MAX_SECURE_CONDITION = 300;
    static final int MAX_VALUE = 64 * 1024;
    private static final ExpressionParser PARSER = new SpelExpressionParser();

    @Override
    public String labId() {
        return "api-gql-approval-mutation";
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
        SimulatedRequest request = SimulatedRequest.from(Params.map(params, "request"));
        Object value = SECURE.equals(mode) ? evaluateSecure(condition, request) : evaluateVulnerable(condition, request);
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("value", jsonValue(value));
        result.put("matched", Boolean.TRUE.equals(value));
        return result;
    }

    // @region vulnerable
    static Object evaluateVulnerable(String condition, SimulatedRequest request) throws LabError {
        if (condition.length() > MAX_CONDITION) {
            throw new LabError("The condition is longer than 500 characters.");
        }
        try {
            Expression expression = PARSER.parseExpression(condition);
            StandardEvaluationContext context = new StandardEvaluationContext(request);
            return expression.getValue(context);   // SINK: the mutation argument is full SpEL (types, constructors, methods)
        } catch (ParseException | EvaluationException e) {
            Params.rethrowFatal(e);
            throw new LabError("Condition error: " + Params.engineMessage(e));
        }
    }
    // @endregion

    // @region secure
    static Boolean evaluateSecure(String condition, SimulatedRequest request) throws LabError {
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
        SimulatedRequest sample = SimulatedRequest.from(Map.of("number", "PR-SIM-0000", "amount", 30000,
                "currency", "GBP", "department", "Finance", "category", "Software", "requester", "Warm-up"));
        for (int i = 0; i < 3; i++) {
            try {
                evaluateVulnerable("amount > 25000 and department == 'Finance'", sample);
                evaluateSecure("amount > 25000 and department == 'Finance'", sample);
            } catch (LabError ignored) {
                // warm-up only
            }
        }
    }

    /** The simulated purchase request a routing condition is tested against. */
    public static final class SimulatedRequest {
        private final String number;
        private final double amount;
        private final String currency;
        private final String department;
        private final String category;
        private final String requester;

        SimulatedRequest(String number, double amount, String currency, String department, String category,
                         String requester) {
            this.number = number;
            this.amount = amount;
            this.currency = currency;
            this.department = department;
            this.category = category;
            this.requester = requester;
        }

        static SimulatedRequest from(Map<String, Object> m) {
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
            return new SimulatedRequest(text(m, "number"), value, text(m, "currency"), text(m, "department"),
                    text(m, "category"), text(m, "requester"));
        }

        private static String text(Map<String, Object> m, String key) {
            Object v = m.get(key);
            return v == null || v instanceof Map || v instanceof java.util.List ? null : String.valueOf(v);
        }

        public String getNumber() { return number; }
        public double getAmount() { return amount; }
        public String getCurrency() { return currency; }
        public String getDepartment() { return department; }
        public String getCategory() { return category; }
        public String getRequester() { return requester; }
    }
}
