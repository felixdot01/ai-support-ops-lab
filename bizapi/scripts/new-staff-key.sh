#!/usr/bin/env bash
# Create the staff key for refund decisions (Lab 8) and write it to bizapi/.env (BIZAPI_STAFF_KEY) only.
# The agent never gets it. The key is never printed, never on a command line and never in shell history.
#
#   bash scripts/new-staff-key.sh
# Then recreate the bizapi container. Running it again rotates the key.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
BIZ_ENV="$ROOT/bizapi/.env"
[[ -f "$BIZ_ENV" ]] || { echo "$BIZ_ENV not found: run scripts/new-key.sh first" >&2; exit 1; }
umask 077

SECRET_VALUE="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export SECRET_VALUE
tmp="$(mktemp "$BIZ_ENV.XXXXXX")"
chmod 600 "$tmp"
awk -v name="BIZAPI_STAFF_KEY" '
  BEGIN { done = 0 }
  index($0, name "=") == 1 { print name "=" ENVIRON["SECRET_VALUE"]; done = 1; next }
  { print }
  END { if (!done) print name "=" ENVIRON["SECRET_VALUE"] }
' "$BIZ_ENV" > "$tmp"
mv "$tmp" "$BIZ_ENV"
chmod 600 "$BIZ_ENV"
unset SECRET_VALUE
echo "Staff key written to bizapi/.env (BIZAPI_STAFF_KEY). Value not shown."
