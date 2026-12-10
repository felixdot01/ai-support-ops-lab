#!/usr/bin/env bash
# Back up the lab's two databases, Chatwoot's uploaded files, the business API's SQLite file and the agent's events.
# Run it on the VPS by hand (suggested: every 2 days) or from cron. Safe to run again.
#
#   bash ~/lab/ai-support-ops-lab/infra/backup/backup.sh
#
# Writes to $BACKUP_DIR (default ~/backups, mode 700), one timestamped set per run:
#   chatwoot_production-<ts>.dump, hefstai_kb-<ts>.dump   pg_dump custom format (compressed)
#   chatwoot-storage-<ts>.tar.gz                           Chatwoot attachments volume
#   bizapi-<ts>.sqlite3                                    refund requests (SQLite online backup, Lab 7)
#   events-<ts>.sqlite3                                    support events, no customer text (Lab 9)
#   SHA256SUMS-<ts>                                        checksums of the files in the set
# Each dump is checked with pg_restore --list before it is kept; the SQLite copy with PRAGMA integrity_check. The newest $KEEP sets
# are kept (default 7, about two weeks at one run every 2 days); older sets are deleted.
# Secrets (.env files) are NOT in the backup: keep them in your password manager.
set -euo pipefail
umask 077

CHATWOOT_DIR="${CHATWOOT_DIR:-$HOME/lab/chatwoot}"
BACKUP_DIR="${BACKUP_DIR:-$HOME/backups}"
KEEP="${KEEP:-7}"
DATABASES=(chatwoot_production hefstai_kb)
STORAGE_VOLUME="${STORAGE_VOLUME:-chatwoot_storage_data}"
TAR_IMAGE="${TAR_IMAGE:-pgvector/pgvector:0.8.7-pg16@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f}"
MIN_FREE_MB="${MIN_FREE_MB:-2048}"
BIZAPI_DIR="${BIZAPI_DIR:-$HOME/lab/ai-support-ops-lab/bizapi}"
AGENT_DIR="${AGENT_DIR:-$HOME/lab/ai-support-ops-lab/agent}"

[[ "$KEEP" =~ ^[1-9][0-9]*$ ]] || { echo "KEEP must be a positive integer" >&2; exit 1; }
[[ -f "$CHATWOOT_DIR/docker-compose.yaml" ]] || { echo "no docker-compose.yaml in $CHATWOOT_DIR" >&2; exit 1; }

pg() { docker compose --project-directory "$CHATWOOT_DIR" exec -T postgres "$@"; }

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

free_mb=$(df -Pm "$BACKUP_DIR" | awk 'NR == 2 {print $4}')
if (( free_mb < MIN_FREE_MB )); then
  echo "only ${free_mb} MB free in $BACKUP_DIR (need $MIN_FREE_MB); nothing written" >&2
  exit 1
fi

TS="$(date -u +%Y%m%dT%H%M%SZ)"
TMP="$(mktemp -d "$BACKUP_DIR/.tmp-$TS.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

for db in "${DATABASES[@]}"; do
  out="$TMP/$db-$TS.dump"
  pg pg_dump -U postgres --format=custom --no-owner "$db" > "$out"
  # a dump that pg_restore cannot list is not a backup
  tables=$(pg pg_restore --list < "$out" | grep ' TABLE ' | grep -vc ' TABLE DATA ' || true)
  (( tables > 0 )) || { echo "$db: dump has no tables, stopping" >&2; exit 1; }
  echo "$db: $(du -h "$out" | cut -f1), $tables tables"
done

if docker volume inspect "$STORAGE_VOLUME" > /dev/null 2>&1; then
  # reuses the Postgres image already on the server, so nothing new is pulled
  docker run --rm --network none -v "$STORAGE_VOLUME:/data:ro" --entrypoint tar "$TAR_IMAGE" \
    -C /data -czf - . > "$TMP/chatwoot-storage-$TS.tar.gz"
  echo "storage: $(du -h "$TMP/chatwoot-storage-$TS.tar.gz" | cut -f1)"
else
  echo "storage: volume $STORAGE_VOLUME not found, skipped (set STORAGE_VOLUME)" >&2
fi

# the business API copies its own SQLite file with the online backup API, so it keeps running
if [[ -f "$BIZAPI_DIR/docker-compose.yml" ]] \
    && [[ -n "$(docker compose --project-directory "$BIZAPI_DIR" ps --status running -q bizapi 2>/dev/null)" ]]; then
  out="$TMP/bizapi-$TS.sqlite3"
  docker compose --project-directory "$BIZAPI_DIR" exec -T bizapi python -m hefstai_bizapi.backup dump > "$out"
  [[ "$(head -c 15 "$out")" == "SQLite format 3" ]] || { echo "bizapi: copy is not an SQLite file, stopping" >&2; exit 1; }
  echo "bizapi: $(du -h "$out" | cut -f1)"
else
  echo "bizapi: not running in $BIZAPI_DIR, skipped (start it or set BIZAPI_DIR)" >&2
fi

# the agent's support events (Lab 9), copied the same way while the agent keeps running
if [[ -f "$AGENT_DIR/docker-compose.yml" ]] \
    && [[ -n "$(docker compose --project-directory "$AGENT_DIR" ps --status running -q agent 2>/dev/null)" ]]; then
  out="$TMP/events-$TS.sqlite3"
  docker compose --project-directory "$AGENT_DIR" exec -T agent python -m hefstai_agent.events dump > "$out"
  [[ "$(head -c 15 "$out")" == "SQLite format 3" ]] || { echo "events: copy is not an SQLite file, stopping" >&2; exit 1; }
  echo "events: $(du -h "$out" | cut -f1)"
else
  echo "events: agent not running in $AGENT_DIR, skipped (start it or set AGENT_DIR)" >&2
fi

(cd "$TMP" && sha256sum -- * > "SHA256SUMS-$TS")
mv "$TMP"/* "$BACKUP_DIR"/

# retention: keep the newest $KEEP runs, identified by their checksum files
# (timestamps sort as text, and the glob returns them in ascending order)
sets=("$BACKUP_DIR"/SHA256SUMS-*)
extra=$(( ${#sets[@]} > KEEP ? ${#sets[@]} - KEEP : 0 ))
for sums in "${sets[@]:0:extra}"; do
  ts="${sums##*/SHA256SUMS-}"
  rm -f -- "$BACKUP_DIR"/*-"$ts".dump "$BACKUP_DIR"/*-"$ts".tar.gz "$BACKUP_DIR"/*-"$ts".sqlite3 "$sums"
  echo "removed backup set $ts"
done

sets=("$BACKUP_DIR"/SHA256SUMS-*)
echo "backup set $TS written to $BACKUP_DIR (${#sets[@]} sets kept)"
