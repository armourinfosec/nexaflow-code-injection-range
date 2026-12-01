package com.nexaflow.worker.labs;

import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Strict merge-field substitution for customer documents.
 *
 * <p>Replaces only {@code ${path}} tokens whose path is on the allow-list with the matching data value,
 * HTML-encoded. Everything else, including anything that looks like template syntax, is kept as literal,
 * encoded text. Nothing in the input is ever interpreted as template code.
 */
public final class MergeTags {
    private static final Pattern TOKEN = Pattern.compile("\\$\\{([a-z_]+(?:\\.[a-z_0-9]+)?)}");

    public static final Set<String> DOCUMENT_FIELDS = Set.of(
            "title", "today",
            "customer.name", "customer.contact_name", "customer.address_line1", "customer.city",
            "customer.postcode", "customer.country",
            "sender.full_name", "sender.title", "sender.company", "sender.email");

    private MergeTags() {}

    /** Render {@code text} for an HTML text context. */
    public static String renderHtml(String text, Map<String, Object> data, Set<String> allowed) {
        StringBuilder out = new StringBuilder(text.length() + 64);
        Matcher m = TOKEN.matcher(text);
        int last = 0;
        while (m.find()) {
            out.append(escapeText(text.substring(last, m.start())));
            String path = m.group(1);
            Object value = allowed.contains(path) ? lookup(data, path) : null;
            if (value != null) {
                out.append(escapeValue(String.valueOf(value)));
            } else {
                out.append(escapeText(m.group()));
            }
            last = m.end();
        }
        out.append(escapeText(text.substring(last)));
        return out.toString();
    }

    private static Object lookup(Map<String, Object> data, String path) {
        Object current = data;
        for (String part : path.split("\\.")) {
            if (!(current instanceof Map<?, ?> map)) {
                return null;
            }
            current = map.get(part);
        }
        return (current instanceof Map || current instanceof Iterable) ? null : current;
    }

    /** Encoding for literal text between tags: the characters that change HTML structure. */
    static String escapeText(String s) {
        StringBuilder b = new StringBuilder(s.length());
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '&' -> b.append("&amp;");
                case '<' -> b.append("&lt;");
                case '>' -> b.append("&gt;");
                default -> b.append(c);
            }
        }
        return b.toString();
    }

    /** Encoding for data values; the same characters FreeMarker's HTML output format escapes. */
    static String escapeValue(String s) {
        StringBuilder b = new StringBuilder(s.length());
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '&' -> b.append("&amp;");
                case '<' -> b.append("&lt;");
                case '>' -> b.append("&gt;");
                case '"' -> b.append("&quot;");
                case '\'' -> b.append("&#39;");
                default -> b.append(c);
            }
        }
        return b.toString();
    }
}
