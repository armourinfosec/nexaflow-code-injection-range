#!/bin/bash
# Marks the data directory as fully initialised (schema, seed and snapshot loaded).
# The compose healthcheck waits for this file, so NexaFlow never starts against a half-built database.
set -euo pipefail
touch "$PGDATA/nexaflow-ready"
