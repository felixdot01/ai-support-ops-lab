#!/usr/bin/env bash
# Write one secret into agent/.env without echoing it or putting it in shell history
# or in any process's command line.
#
#   bash scripts/set-secret.sh ANTHROPIC_API_KEY
set -euo pipefail

NAME="${1:?usage: set-secret.sh VARIABLE_NAME}"
ENV_FILE="$(cd "$(dirname "$0")/.." && pwd)/.env"
[[ "$NAME" =~ ^[A-Z_][A-Z0-9_]*$ ]] || { echo "invalid variable name" >&2; exit 1; }
[[ -f "$ENV_FILE" ]] || { echo "$ENV_FILE not found: cp .env.example .env && chmod 600 .env" >&2; exit 1; }

read -rsp "Paste the value for $NAME (input hidden), then press Enter: " VALUE
echo
[[ -n "$VALUE" ]] || { echo "empty value, nothing changed" >&2; exit 1; }
[[ "$VALUE" != *$'\n'* && "$VALUE" != *" "* ]] || { echo "value must be a single token without spaces" >&2; exit 1; }

# the value reaches awk through the environment, never through argv
TMP="$(mktemp "$ENV_FILE.XXXXXX")"
chmod 600 "$TMP"
SECRET_VALUE="$VALUE" awk -v name="$NAME" '
  BEGIN { done = 0 }
  index($0, name "=") == 1 { print name "=" ENVIRON["SECRET_VALUE"]; done = 1; next }
  { print }
  END { if (!done) print name "=" ENVIRON["SECRET_VALUE"] }
' "$ENV_FILE" > "$TMP"
mv "$TMP" "$ENV_FILE"
chmod 600 "$ENV_FILE"
unset VALUE
echo "$NAME saved ($(grep -c "^$NAME=." "$ENV_FILE") line). Value not shown."
