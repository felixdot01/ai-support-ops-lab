#!/usr/bin/env bash
# Prove that a backup can be restored, without touching the live data.
# A Postgres dump is restored into a scratch database, which is counted, then dropped.
# A business API copy (bizapi-<ts>.sqlite3, Lab 7) is restored into a throwaway container with no
# network, which starts the API on it and reads every refund request back through the API.
#
#   bash ~/lab/ai-support-ops-lab/infra/backup/restore-check.sh ~/backups/hefstai_kb-<ts>.dump
#   bash ~/lab/ai-support-ops-lab/infra/backup/restore-check.sh ~/backups/bizapi-<ts>.sqlite3
#   bash ~/lab/ai-support-ops-lab/infra/backup/restore-check.sh ~/backups/events-<ts>.sqlite3
# An events copy (Lab 9) is checked the same way in the agent image: integrity check and row counts.
set -euo pipefail

DUMP="${1:?usage: restore-check.sh <file.dump | bizapi-<ts>.sqlite3 | events-<ts>.sqlite3>}"
CHATWOOT_DIR="${CHATWOOT_DIR:-$HOME/lab/chatwoot}"
BIZAPI_IMAGE="${BIZAPI_IMAGE:-hefstai-bizapi:local}"
AGENT_IMAGE="${AGENT_IMAGE:-hefstai-agent:local}"
[[ -f "$DUMP" ]] || { echo "$DUMP not found" >&2; exit 1; }

pg() { docker compose --project-directory "$CHATWOOT_DIR" exec -T postgres "$@"; }

# verify the checksum when the set's SHA256SUMS file is next to the backup file
ts="$(basename "$DUMP")"; ts="${ts%.*}"; ts="${ts##*-}"
sums="$(dirname "$DUMP")/SHA256SUMS-$ts"
if [[ -f "$sums" ]]; then
  if ! (cd "$(dirname "$DUMP")" && grep -F " $(basename "$DUMP")" "SHA256SUMS-$ts" | sha256sum -c --quiet -); then
    echo "checksum mismatch: $DUMP changed after the backup, do not trust it" >&2
    exit 1
  fi
  echo "checksum ok"
else
  echo "no SHA256SUMS-$ts next to the dump; checksum not verified"
fi

if [[ "$(basename "$DUMP")" == events-*.sqlite3 ]]; then
  WORK="$(mktemp -d)"
  trap 'rm -rf "$WORK"' EXIT
  cp -- "$DUMP" "$WORK/events.sqlite3"
  docker run --rm --network none --read-only --tmpfs /tmp --user "$(id -u):$(id -g)" \
    --cap-drop ALL --security-opt no-new-privileges:true -v "$WORK:/restore" \
    "$AGENT_IMAGE" python -m hefstai_agent.events check /restore/events.sqlite3
  echo "restore check passed; the copy was deleted"
  exit 0
fi

if [[ "$DUMP" == *.sqlite3 ]]; then
  # a copy, in a private folder, mounted into a container with no network and a read-only root
  WORK="$(mktemp -d)"
  trap 'rm -rf "$WORK"' EXIT
  cp -- "$DUMP" "$WORK/bizapi.sqlite3"
  docker run --rm --network none --read-only --tmpfs /tmp --user "$(id -u):$(id -g)" \
    --cap-drop ALL --security-opt no-new-privileges:true -v "$WORK:/restore" \
    "$BIZAPI_IMAGE" python -m hefstai_bizapi.backup check /restore/bizapi.sqlite3
  echo "restore check passed; the copy was deleted"
  exit 0
fi

SCRATCH="restore_check_$(date -u +%Y%m%d%H%M%S)"
cleanup() { pg dropdb -U postgres --if-exists "$SCRATCH" || true; }
trap cleanup EXIT

pg createdb -U postgres "$SCRATCH"
pg pg_restore -U postgres --no-owner --exit-on-error -d "$SCRATCH" < "$DUMP"

tables=$(pg psql -U postgres -d "$SCRATCH" -tAc \
  "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")
echo "restored into $SCRATCH: $tables tables"
for t in kb_chunks conversations messages; do
  exists=$(pg psql -U postgres -d "$SCRATCH" -tAc "SELECT to_regclass('public.$t') IS NOT NULL")
  if [[ "$exists" == "t" ]]; then
    echo "  $t: $(pg psql -U postgres -d "$SCRATCH" -tAc "SELECT count(*) FROM public.$t") rows"
  fi
done
(( tables > 0 )) || { echo "restore produced no tables" >&2; exit 1; }
echo "restore check passed; scratch database dropped"
