package com.nexaflow.worker;

import com.nexaflow.worker.labs.Lab;
import com.nexaflow.worker.labs.LabError;
import com.nexaflow.worker.labs.Labs;

import java.io.BufferedReader;
import java.io.FileDescriptor;
import java.io.FileOutputStream;
import java.io.InputStreamReader;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * The executor: a child JVM that evaluates templates and expressions for one lab, one request at a time.
 *
 * <p>Protocol: one JSON object per line. It prints {@code {"ready":true}} once warmed up, then answers every
 * request line {@code {"id","op","mode","params"}} with {@code {"id","ok":true,"result"}} or
 * {@code {"id","ok":false,"kind":"user"|"internal","error"}}.
 */
public final class ExecutorMain {
    private ExecutorMain() {}

    public static void main(String[] args) throws Exception {
        System.setProperty("org.freemarker.loggerLibrary", "none");
        PrintStream protocol = new PrintStream(new FileOutputStream(FileDescriptor.out), true, StandardCharsets.UTF_8);
        System.setOut(System.err);   // anything evaluated code prints must not corrupt the protocol
        Lab lab = Labs.create(System.getenv("LAB_MODULE"));
        try {
            lab.warmUp();
        } catch (Throwable ignored) {
            // the first real request will report any problem
        }
        protocol.println("{\"ready\":true}");
        BufferedReader in = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        String line;
        while ((line = in.readLine()) != null) {
            Map<String, Object> response = new LinkedHashMap<>();
            boolean exitAfter = false;
            try {
                Map<String, Object> request = Json.parseObject(line);
                response.put("id", request.get("id"));
                @SuppressWarnings("unchecked")
                Map<String, Object> params = request.get("params") instanceof Map<?, ?> m
                        ? (Map<String, Object>) m : new LinkedHashMap<>();
                Map<String, Object> result = lab.execute(String.valueOf(request.get("op")),
                        String.valueOf(request.get("mode")), params);
                response.put("ok", true);
                response.put("result", result);
            } catch (LabError e) {
                response.put("ok", false);
                response.put("kind", "user");
                response.put("error", e.getMessage());
            } catch (OutOfMemoryError e) {
                response.clear();
                response.put("ok", false);
                response.put("kind", "user");
                response.put("error", "The request exceeded the memory limit.");
                exitAfter = true;   // never reuse a JVM that ran out of memory
            } catch (StackOverflowError e) {
                response.put("ok", false);
                response.put("kind", "user");
                response.put("error", "The request is too complex to process.");
            } catch (Throwable t) {
                System.err.println("executor: " + t);
                response.put("ok", false);
                response.put("kind", "internal");
                response.put("error", "internal error");
            }
            protocol.println(Json.write(response));
            if (exitAfter) {
                System.exit(3);
            }
        }
    }
}
