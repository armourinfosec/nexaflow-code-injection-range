package com.nexaflow.worker.labs;

import freemarker.cache.StringTemplateLoader;
import freemarker.core.HTMLOutputFormat;
import freemarker.core.ParseException;
import freemarker.template.Configuration;
import freemarker.template.TemplateException;
import freemarker.template.TemplateExceptionHandler;
import freemarker.template.Version;

import java.util.Locale;
import java.util.TimeZone;

/** Settings shared by every FreeMarker configuration in this worker (formatting and error handling only). */
final class FreeMarkerSupport {
    static final Version VERSION = Configuration.VERSION_2_3_34;

    private FreeMarkerSupport() {}

    static Configuration baseConfiguration() {
        Configuration cfg = new Configuration(VERSION);
        cfg.setDefaultEncoding("UTF-8");
        cfg.setOutputFormat(HTMLOutputFormat.INSTANCE);
        cfg.setLocale(Locale.UK);
        cfg.setTimeZone(TimeZone.getTimeZone("UTC"));
        cfg.setTemplateExceptionHandler(TemplateExceptionHandler.RETHROW_HANDLER);
        cfg.setLogTemplateExceptions(false);
        cfg.setWrapUncheckedExceptions(true);
        cfg.setTemplateLoader(new StringTemplateLoader());
        return cfg;
    }

    /** Line number of a parse or render error, or 0 when unknown. */
    static int line(Throwable e) {
        if (e instanceof ParseException pe) {
            return pe.getLineNumber();
        }
        if (e instanceof TemplateException te && te.getLineNumber() != null) {
            return te.getLineNumber();
        }
        return 0;
    }
}
