#!/usr/bin/env bash
# Create the business-API key and write it to bizapi/.env (BIZAPI_KEY) and agent/.env (BIZAPI_API_KEY).
# The key is never printed, never on a command line and never in shell history.
#
#   bash scripts/new-key.sh
# Then recreate both containers. Running it again rotates the key.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
BIZ_ENV="$ROOT/bizapi/.env"
AGENT_ENV="$ROOT/agent/.env"
[[ -f "$AGENT_ENV" ]] || { echo "$AGENT_ENV not found" >&2; exit 1; }
umask 077
[[ -f "$BIZ_ENV" ]] || : > "$BIZ_ENV"

# 32 random bytes, URL-safe; reaches awk through the environment, never through argv
SECRET_VALUE="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export SECRET_VALUE

put() {  # put FILE NAME: replace or append NAME=value in FILE, mode 600
  local file="$1" name="$2" tmp
  tmp="$(mktemp "$file.XXXXXX")"
  chmod 600 "$tmp"
  awk -v name="$name" '
    BEGIN { done = 0 }
    index($0, name "=") == 1 { print name "=" ENVIRON["SECRET_VALUE"]; done = 1; next }
    { print }
    END { if (!done) print name "=" ENVIRON["SECRET_VALUE"] }
  ' "$file" > "$tmp"
  mv "$tmp" "$file"
  chmod 600 "$file"
}

put "$BIZ_ENV" BIZAPI_KEY
put "$AGENT_ENV" BIZAPI_API_KEY
unset SECRET_VALUE
echo "Key written to bizapi/.env (BIZAPI_KEY) and agent/.env (BIZAPI_API_KEY). Value not shown."
