package com.nexaflow.worker.labs;

import org.junit.jupiter.api.Test;

import java.util.Map;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;

class MergeTagsTest {
    static final Map<String, Object> DATA = Map.of(
            "customer", Map.of("name", "Smith & Sons <Ltd>", "secret", "nope"),
            "today", "1 May 2026");

    @Test
    void substitutesOnlyAllowListedFieldsAndEncodesEverything() {
        String out = MergeTags.renderHtml("Hi ${customer.name}, ${customer.secret} ${today} <b>${x}</b>", DATA,
                Set.of("customer.name", "today"));
        assertEquals("Hi Smith &amp; Sons &lt;Ltd&gt;, ${customer.secret} 1 May 2026 &lt;b&gt;${x}&lt;/b&gt;", out);
    }

    @Test
    void templateSyntaxIsNeverInterpreted() {
        String body = "<#assign x=1>${7*7}${\"a\"?upper_case}";
        assertEquals("&lt;#assign x=1&gt;${7*7}${\"a\"?upper_case}",
                MergeTags.renderHtml(body, DATA, MergeTags.DOCUMENT_FIELDS));
    }
}
