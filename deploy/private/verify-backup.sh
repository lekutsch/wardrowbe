#!/usr/bin/env bash
# Proves the off-site backup can really be restored, without touching the live app:
#   ssh root@100.122.117.21            (with Tailscale on)
#   /opt/wardrowbe/deploy/private/verify-backup.sh
#
# It downloads the newest backup from Cloudflare R2, loads its database into a
# throwaway database container, compares the numbers with the live app and
# checks that every photo is in the backup. Then it removes the throwaway copy.
set -euo pipefail

# shellcheck disable=SC1091
set -a; . "${BACKUP_ENV:-/etc/wardrowbe-backup.env}"; set +a
VOLUMES="${VOLUMES:-/var/lib/docker/volumes}"
PROJECT="${COMPOSE_PROJECT:-wardrowbe}"
UPLOADS="$VOLUMES/${PROJECT}_uploads_data/_data"
WORK="$(mktemp -d /var/tmp/wardrowbe-verify.XXXXXX)"
CHECK=wardrobe_backup_check
cleanup() {
  docker rm -f "$CHECK" >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT
log() { echo "[verify] $*"; }

log "Newest backups:"
restic snapshots --host wardrobe --latest 3 --compact
# restic gives local times with their offset (e.g. +01:00); the photo check below compares in
# UTC, so convert. Cutting the offset off made photos added up to an hour after the backup
# count as missing.
SNAP_TIME="$(restic snapshots --host wardrobe --json | python3 -c '
import json, re, sys
from datetime import datetime, timezone
def utc(t):
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?(Z|[+-]\d\d:\d\d)$", t)
    off = "+00:00" if m[2] == "Z" else m[2]
    return datetime.fromisoformat(m[1] + off).astimezone(timezone.utc)
print(max(utc(s["time"]) for s in json.load(sys.stdin)).strftime("%Y-%m-%d %H:%M:%S"))')"

log "Downloading the newest database copy"
restic restore latest --host wardrobe --target "$WORK" --include /var/backups/wardrowbe/wardrobe.sql >/dev/null
DUMP="$WORK/var/backups/wardrowbe/wardrobe.sql"
[ -s "$DUMP" ] || { log "FAILED: the backup has no database copy."; exit 1; }

log "Loading it into a throwaway database (the live app is not touched)"
IMAGE="$(docker inspect -f '{{.Config.Image}}' wardrobe_postgres)"
docker run -d --name "$CHECK" -e POSTGRES_USER=wardrobe -e POSTGRES_PASSWORD=check \
  -e POSTGRES_DB=wardrobe "$IMAGE" >/dev/null
# pg_isready on the socket already answers while the image is still setting the database
# up on a temporary server that it then restarts, so wait for a real query over TCP:
# only the final server listens there.
READY=no
for _ in $(seq 1 90); do
  if docker exec "$CHECK" psql -X -h 127.0.0.1 -U wardrobe -d wardrobe -tAc 'SELECT 1' >/dev/null 2>&1; then
    READY=yes; break
  fi
  sleep 1
done
[ "$READY" = yes ] || { log "FAILED: the throwaway database did not start. Nothing live was touched. Run this again."; exit 1; }
docker exec -i -e PGOPTIONS='-c client_min_messages=warning' "$CHECK" \
  psql -q -v ON_ERROR_STOP=1 -U wardrobe wardrobe < "$DUMP" >/dev/null

# Read-only sessions: counting can never change the live database.
count() { docker exec -e PGOPTIONS='-c default_transaction_read_only=on' "$1" psql -X -tA -U wardrobe wardrobe -c "SELECT count(*) FROM $2"; }
FAILED=0
for table in users clothing_items outfits; do
  restored="$(count "$CHECK" "$table")"
  live="$(count wardrobe_postgres "$table")"
  log "$table: backup $restored, live now $live"
  # Numbers can differ a little (things added or deleted since the backup), but an
  # empty table in the backup while the live app has data means the backup is broken.
  if [ "$restored" -eq 0 ] && [ "$live" -gt 0 ]; then FAILED=1; fi
done

log "Checking the photos"
restic ls latest --host wardrobe | awk -v p="$UPLOADS/" 'index($0, p) == 1 { print substr($0, length(p) + 1) }' | sort > "$WORK/backed-up"
OLDER="$(TZ=UTC find "$UPLOADS" -type f ! -newermt "$SNAP_TIME" -printf '%P\n' | sort)"
MISSING_LIST="$(comm -23 <(printf '%s\n' "$OLDER" | sed '/^$/d') "$WORK/backed-up")"
MISSING="$(printf '%s\n' "$MISSING_LIST" | sed '/^$/d' | wc -l)"
log "Photos checked (all older than the backup): $(printf '%s\n' "$OLDER" | sed '/^$/d' | wc -l), missing from the backup: $MISSING"
[ "$MISSING" -eq 0 ] || printf '%s\n' "$MISSING_LIST" | sed '/^$/d' | head -20 | sed 's/^/[verify]   missing: /'
[ "$MISSING" -eq 0 ] || FAILED=1

if [ "$FAILED" -ne 0 ]; then
  log "FAILED: the backup from $SNAP_TIME (UTC) is not complete. Send me this output."
  exit 1
fi
log "OK: the backup from $SNAP_TIME (UTC) can be restored and has all data and photos."
