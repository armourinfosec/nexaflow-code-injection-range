package com.nexaflow.worker.labs;

import java.io.IOException;
import java.io.Writer;

/** Collects rendered output and refuses to grow beyond a fixed size. */
final class LimitedWriter extends Writer {
    private final StringBuilder buffer = new StringBuilder();
    private final int limit;
    private final String message;

    LimitedWriter(int limit, String message) {
        this.limit = limit;
        this.message = message;
    }

    @Override
    public void write(char[] chars, int offset, int length) throws IOException {
        if (buffer.length() + length > limit) {
            throw new IOException(message);
        }
        buffer.append(chars, offset, length);
    }

    @Override
    public void flush() {}

    @Override
    public void close() {}

    @Override
    public String toString() {
        return buffer.toString();
    }
}
