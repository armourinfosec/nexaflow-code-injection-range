package com.nexaflow.worker.labs;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Small helpers for reading the JSON request parameters. */
final class Params {
    private Params() {}

    static String str(Map<String, Object> params, String key) {
        Object value = params == null ? null : params.get(key);
        if (value == null) {
            return "";
        }
        if (value instanceof Map || value instanceof List) {
            return "";
        }
        return String.valueOf(value);
    }

    @SuppressWarnings("unchecked")
    static Map<String, Object> map(Map<String, Object> params, String key) {
        Object value = params == null ? null : params.get(key);
        if (value instanceof Map<?, ?> m) {
            return (Map<String, Object>) m;
        }
        return new LinkedHashMap<>();
    }

    /** Keep only JSON-like values (maps, lists, strings, numbers, booleans) so templates get plain data. */
    @SuppressWarnings("unchecked")
    static Object plain(Object value) {
        if (value instanceof Map<?, ?> m) {
            Map<String, Object> copy = new LinkedHashMap<>();
            for (Map.Entry<?, ?> e : m.entrySet()) {
                copy.put(String.valueOf(e.getKey()), plain(e.getValue()));
            }
            return copy;
        }
        if (value instanceof List<?> list) {
            return list.stream().map(Params::plain).toList();
        }
        if (value == null || value instanceof String || value instanceof Number || value instanceof Boolean) {
            return value;
        }
        return String.valueOf(value);
    }

    @SuppressWarnings("unchecked")
    static Map<String, Object> plainMap(Map<String, Object> params, String key) {
        return (Map<String, Object>) plain(map(params, key));
    }

    /** Engines wrap errors thrown by evaluated code; let resource exhaustion reach the executor. */
    static void rethrowFatal(Throwable e) {
        for (Throwable t = e; t != null; t = t.getCause()) {
            if (t instanceof OutOfMemoryError oom) {
                throw oom;
            }
            if (t instanceof StackOverflowError so) {
                throw so;
            }
            if (t.getCause() == t) {
                break;
            }
        }
    }

    /** One readable line from an engine exception, the way the product shows it to template authors. */
    static String engineMessage(Throwable e) {
        String message = e instanceof freemarker.template.TemplateException te
                ? te.getMessageWithoutStackTop() : e.getMessage();
        if (message == null || message.isBlank()) {
            message = e.getClass().getSimpleName();
        }
        int cut = message.indexOf("\n----");
        if (cut > 0) {
            message = message.substring(0, cut);
        }
        message = message.replaceAll("\\s+", " ").trim();
        if (message.length() > 400) {
            message = message.substring(0, 400) + "…";
        }
        return message;
    }
}
