# NexaFlow database: PostgreSQL 16 with the schema, synthetic seed data and restore snapshot baked in.
# Build context: repository root (app/).
FROM postgres:16-bookworm

COPY services/db/init/ /docker-entrypoint-initdb.d/
RUN chmod 0555 /docker-entrypoint-initdb.d/*.sh \
 && chmod 0444 /docker-entrypoint-initdb.d/*.sql

USER 999:999
