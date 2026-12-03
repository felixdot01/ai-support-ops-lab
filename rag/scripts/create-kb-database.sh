#!/usr/bin/env bash
# Create the knowledge-base database inside the existing Chatwoot Postgres.
#
#   cd ~/lab/chatwoot && bash ~/lab/rag/scripts/create-kb-database.sh ~/lab/rag/.env
#
# Creates (if missing): role kb_app, database hefstai_kb owned by kb_app, and the
# pgvector extension in that database. Chatwoot's own database is not touched.
# The password is read from the rag .env and sent to psql on stdin, so it never
# appears on screen, in shell history or in the process list. Safe to run again.
set -euo pipefail

ENV_FILE="${1:?usage: create-kb-database.sh <path to rag .env>}"
KB_DB_PASSWORD="$(grep -E '^KB_DB_PASSWORD=' "$ENV_FILE" | cut -d= -f2-)"
if [[ ! "$KB_DB_PASSWORD" =~ ^[A-Za-z0-9]{32,}$ ]]; then
  echo "KB_DB_PASSWORD in $ENV_FILE is missing or not a hex/alphanumeric value of 32+ characters." >&2
  exit 1
fi

PSQL=${PSQL:-docker compose exec -T postgres psql -U postgres -v ON_ERROR_STOP=1 -q}

{
  printf "\\set kb_pw '%s'\n" "$KB_DB_PASSWORD"
  cat <<'SQL'
SELECT 'CREATE ROLE kb_app LOGIN' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'kb_app') \gexec
ALTER ROLE kb_app WITH PASSWORD :'kb_pw';
SELECT 'CREATE DATABASE hefstai_kb OWNER kb_app' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'hefstai_kb') \gexec
\c hefstai_kb
CREATE EXTENSION IF NOT EXISTS vector;
SELECT 'hefstai_kb ready, pgvector ' || extversion AS status FROM pg_extension WHERE extname = 'vector';
SQL
} | $PSQL
