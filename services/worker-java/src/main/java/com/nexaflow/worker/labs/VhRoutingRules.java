package com.nexaflow.worker.labs;

import org.springframework.expression.EvaluationContext;
import org.springframework.expression.EvaluationException;
import org.springframework.expression.Expression;
import org.springframework.expression.ExpressionParser;
import org.springframework.expression.ParseException;
import org.springframework.expression.TypeLocator;
import org.springframework.expression.spel.SpelEvaluationException;
import org.springframework.expression.spel.SpelMessage;
import org.springframework.expression.spel.standard.SpelExpressionParser;
import org.springframework.expression.spel.support.SimpleEvaluationContext;
import org.springframework.expression.spel.support.StandardEvaluationContext;
import org.springframework.expression.spel.support.StandardTypeLocator;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Routing rule tests for the v3 workflow API (api-rest-vh-routing-reflection).
 *
 * <p>{@code POST /api/v3/routing/rules:test} tests a routing rule's conditions, for example
 * {@code {"when": {"all": [{"expr": "amount > 25000"}, {"expr": "costCenter matches 'FIN-.*'"}]}}}, against a
 * purchase request before the rule is published, and returns each condition's value and whether the rule
 * would match.
 */
public final class VhRoutingRules implements Lab {
    static final String OPERATION = "routing.rule_test";
    static final int MAX_CONDITIONS = 10;
    static final int MAX_EXPRESSION = 500;
    static final int MAX_VALUE = 64 * 1024;
    private static final ExpressionParser PARSER = new SpelExpressionParser();

    @Override
    public String labId() {
        return "api-rest-vh-routing-reflection";
    }

    @Override
    public Map<String, Long> budgets() {
        return Map.of(OPERATION, 4_000L);
    }

    @Override
    public Map<String, Object> execute(String operation, String mode, Map<String, Object> params) throws LabError {
        String combinator = Params.str(params, "combinator");
        if (!"all".equals(combinator) && !"any".equals(combinator)) {
            throw new LabError("The rule must combine its conditions with all or any.");
        }
        List<String[]> conditions = conditions(params);
        RoutingRequest request = RoutingRequest.from(Params.map(params, "request"));
        List<Map<String, Object>> results = new ArrayList<>();
        boolean matched = "all".equals(combinator);
        for (String[] condition : conditions) {
            Object value = SECURE.equals(mode)
                    ? evaluateSecure(condition[0], condition[1], request)
                    : evaluateVulnerable(condition[0], condition[1], request);
            boolean met = Boolean.TRUE.equals(value);
            matched = "all".equals(combinator) ? matched && met : matched || met;
            Map<String, Object> entry = new LinkedHashMap<>();
            entry.put("path", condition[0]);
            entry.put("value", jsonValue(value));
            entry.put("met", met);
            results.add(entry);
        }
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("matched", matched);
        result.put("conditions", results);
        return result;
    }

    // @region vulnerable
    /** Only java.lang.Math and the java.time types may be named in a condition. */
    static final class RoutingTypeLocator implements TypeLocator {
        private final StandardTypeLocator delegate = new StandardTypeLocator(VhRoutingRules.class.getClassLoader());

        @Override
        public Class<?> findType(String typeName) throws EvaluationException {
            String name = typeName.strip();
            if (name.equals("Math") || name.equals("java.lang.Math") || name.startsWith("java.time.")) {
                return delegate.findType(name);
            }
            throw new SpelEvaluationException(SpelMessage.TYPE_NOT_FOUND, typeName);
        }
    }

    static Object evaluateVulnerable(String path, String expr, RoutingRequest request) throws LabError {
        try {
            Expression expression = PARSER.parseExpression(expr);
            StandardEvaluationContext context = new StandardEvaluationContext(request);
            context.setTypeLocator(new RoutingTypeLocator());     // types are restricted; methods on values are not
            return expression.getValue(context);   // SINK: full SpEL method invocation on any object reached
        } catch (ParseException | EvaluationException e) {
            Params.rethrowFatal(e);
            throw new LabError(path + ": condition error: " + Params.engineMessage(e));
        }
    }
    // @endregion

    // @region secure
    static Boolean evaluateSecure(String path, String expr, RoutingRequest request) throws LabError {
        try {
            Expression expression = PARSER.parseExpression(expr);
            // Read-only data binding: the request's properties and operators only. No type references,
            // constructors, bean references, assignments or reflection; every condition is a Boolean.
            EvaluationContext context = SimpleEvaluationContext.forReadOnlyDataBinding().build();
            Boolean met = expression.getValue(context, request, Boolean.class);
            if (met == null) {
                throw new LabError(path + ": the condition must evaluate to true or false.");
            }
            return met;
        } catch (ParseException | EvaluationException e) {
            Params.rethrowFatal(e);
            throw new LabError(path + ": the condition is not valid: unsupported expression.");
        }
    }
    // @endregion

    private static List<String[]> conditions(Map<String, Object> params) throws LabError {
        Object raw = params == null ? null : params.get("conditions");
        if (!(raw instanceof List<?> list) || list.isEmpty() || list.size() > MAX_CONDITIONS) {
            throw new LabError("A rule has 1 to " + MAX_CONDITIONS + " conditions.");
        }
        List<String[]> out = new ArrayList<>();
        for (int i = 0; i < list.size(); i++) {
            if (!(list.get(i) instanceof Map<?, ?> item)) {
                throw new LabError("A rule has 1 to " + MAX_CONDITIONS + " conditions.");
            }
            String path = item.get("path") instanceof String p && !p.isBlank() ? p : "condition " + (i + 1);
            String expr = item.get("expr") instanceof String e ? e.strip() : "";
            if (expr.isEmpty()) {
                throw new LabError(path + ": enter a condition.");
            }
            if (expr.length() > MAX_EXPRESSION) {
                throw new LabError(path + ": the condition is longer than " + MAX_EXPRESSION + " characters.");
            }
            out.add(new String[] {path, expr});
        }
        return out;
    }

    private static Object jsonValue(Object value) {
        if (value == null || value instanceof Boolean || value instanceof Number) {
            return value;
        }
        String text = String.valueOf(value);
        return text.length() > MAX_VALUE ? text.substring(0, MAX_VALUE) : text;
    }

    @Override
    public void warmUp() {
        RoutingRequest sample = RoutingRequest.from(Map.of("number", "PR-SIM-0000", "amount", 30000,
                "currency", "GBP", "department", "Finance", "costCenter", "FIN-100", "category", "Software"));
        for (int i = 0; i < 3; i++) {
            try {
                evaluateVulnerable("warm-up", "amount > 25000 and costCenter matches 'FIN-.*'", sample);
                evaluateSecure("warm-up", "amount > 25000 and costCenter matches 'FIN-.*'", sample);
            } catch (LabError ignored) {
                // warm-up only
            }
        }
    }

    /** The purchase request a rule is tested against. */
    public static final class RoutingRequest {
        private final String number;
        private final double amount;
        private final String currency;
        private final String department;
        private final String costCenter;
        private final String category;
        private final String vendor;
        private final String requester;

        private RoutingRequest(Map<String, Object> m, double amount) {
            this.number = text(m, "number");
            this.amount = amount;
            this.currency = text(m, "currency");
            this.department = text(m, "department");
            this.costCenter = text(m, "costCenter");
            this.category = text(m, "category");
            this.vendor = text(m, "vendor");
            this.requester = text(m, "requester");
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
        public String getVendor() { return vendor; }
        public String getRequester() { return requester; }
    }
}
