package com.nexaflow.worker.labs;

/** A problem the user can fix (invalid template, rule error, input too large). Shown as-is in NexaFlow. */
public final class LabError extends Exception {
    public LabError(String message) {
        super(message);
    }
}
