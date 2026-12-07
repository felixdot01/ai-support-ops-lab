#!/usr/bin/env bash
# Prove that a backup can be restored, without touching the live databases.
# Restores one dump into a scratch database, counts its tables and rows of a key
# table, then drops the scratch database.
#
#   bash ~/lab/ai-support-ops-lab/infra/backup/restore-check.sh ~/backups/hefstai_kb-<ts>.dump
set -euo pipefail

DUMP="${1:?usage: restore-check.sh <file.dump>}"
CHATWOOT_DIR="${CHATWOOT_DIR:-$HOME/lab/chatwoot}"
[[ -f "$DUMP" ]] || { echo "$DUMP not found" >&2; exit 1; }

pg() { docker compose --project-directory "$CHATWOOT_DIR" exec -T postgres "$@"; }

# verify the checksum when the set's SHA256SUMS file is next to the dump
ts="$(basename "$DUMP" .dump)"; ts="${ts##*-}"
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
