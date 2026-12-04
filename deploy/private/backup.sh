#!/usr/bin/env bash
# Nightly encrypted backup of everything that can't be recreated:
# the database, the uploaded photos, the sign-in service's data and .env.
# Sent off the server to Cloudflare R2 with restic, encrypted with
# RESTIC_PASSWORD before upload. Settings come from /etc/wardrowbe-backup.env.
set -euo pipefail

# shellcheck disable=SC1091
set -a; . "${BACKUP_ENV:-/etc/wardrowbe-backup.env}"; set +a

APP_DIR="${APP_DIR:-/opt/wardrowbe}"
STAGE=/var/backups/wardrowbe
VOLUMES="${VOLUMES:-/var/lib/docker/volumes}"
PROJECT="${COMPOSE_PROJECT:-wardrowbe}"
mkdir -p "$STAGE"
chmod 700 "$STAGE"

# Database: a consistent dump while the app keeps running.
docker exec wardrobe_postgres pg_dump -U wardrobe --clean --if-exists wardrobe > "$STAGE/wardrobe.sql.tmp"
mv "$STAGE/wardrobe.sql.tmp" "$STAGE/wardrobe.sql"

# Sign-in data is a small SQLite database: copy it with the service paused
# for a moment so the copy is consistent.
docker pause wardrobe_pocket_id >/dev/null
trap 'docker unpause wardrobe_pocket_id >/dev/null 2>&1 || true' EXIT
rm -rf "$STAGE/pocket-id"
cp -a "$VOLUMES/${PROJECT}_pocket_id_data/_data" "$STAGE/pocket-id"
docker unpause wardrobe_pocket_id >/dev/null
trap - EXIT

cp "$APP_DIR/.env" "$STAGE/env"

restic snapshots >/dev/null 2>&1 || restic init
restic backup --host wardrobe --tag nightly \
  "$STAGE" "$VOLUMES/${PROJECT}_uploads_data/_data"
restic forget --host wardrobe --keep-daily 7 --keep-weekly 4 --keep-monthly 6 --prune
echo "backup ok $(date -Is)"
