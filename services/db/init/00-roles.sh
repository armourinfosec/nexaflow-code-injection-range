#!/bin/bash
# NexaFlow database bootstrap: application role and schema ownership.
# Runs once, as the PostgreSQL superuser, when the data directory is first initialised.
set -euo pipefail

psql -v ON_ERROR_STOP=1 -v app_password="${NEXAFLOW_APP_PASSWORD:?NEXAFLOW_APP_PASSWORD is required}" \
     --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'EOSQL'
CREATE ROLE nexaflow_app LOGIN PASSWORD :'app_password';
GRANT CONNECT, TEMPORARY ON DATABASE nexaflow TO nexaflow_app;
ALTER SCHEMA public OWNER TO nexaflow_app;
GRANT ALL ON SCHEMA public TO nexaflow_app;
EOSQL
