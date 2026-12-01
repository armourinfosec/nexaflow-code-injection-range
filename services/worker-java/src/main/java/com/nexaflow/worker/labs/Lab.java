package com.nexaflow.worker.labs;

import java.util.Map;

/**
 * One rendering or rule feature of NexaFlow, with its two implementations.
 *
 * <p>{@link #execute} runs only inside the executor child process, never in the supervisor.
 */
public interface Lab {
    String VULNERABLE = "vulnerable";
    String SECURE = "secure";

    /** Lab id (the folder name under labs/). */
    String labId();

    /** Operations this worker answers, with their wall-clock budget in milliseconds. */
    Map<String, Long> budgets();

    /** Run one operation in the given mode. Business problems are reported as {@link LabError}. */
    Map<String, Object> execute(String operation, String mode, Map<String, Object> params) throws LabError;

    /** Load classes and caches before the first real request, so timings reflect the work itself. */
    default void warmUp() {}
}
