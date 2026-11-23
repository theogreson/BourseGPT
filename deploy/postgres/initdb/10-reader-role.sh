#!/bin/sh
# Runs once, when the database volume is created (postgres image /docker-entrypoint-initdb.d).
# Creates the read-only role used by the dashboard and the API. Tables are created later by
# `python -m app.data.load_db`, run as the owner ($POSTGRES_USER); the default privileges below
# give the reader SELECT on them automatically, and nothing else.
set -eu

if [ -z "${APP_DB_PASSWORD:-}" ]; then
    echo "APP_DB_PASSWORD must be set" >&2
    exit 1
fi

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v reader_password="$APP_DB_PASSWORD" -v owner="$POSTGRES_USER" -v dbname="$POSTGRES_DB" <<'SQL'
CREATE ROLE boursegpt_reader LOGIN PASSWORD :'reader_password' CONNECTION LIMIT 20;
REVOKE ALL ON DATABASE :"dbname" FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE :"dbname" TO boursegpt_reader;
GRANT USAGE ON SCHEMA public TO boursegpt_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE :"owner" IN SCHEMA public GRANT SELECT ON TABLES TO boursegpt_reader;
ALTER ROLE boursegpt_reader SET default_transaction_read_only = on;
SQL
