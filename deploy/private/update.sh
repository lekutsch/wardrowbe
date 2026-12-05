#!/usr/bin/env bash
# Updates the live system to the latest version of your fork (or a branch):
#   ssh root@100.122.117.21            (with Tailscale on)
#   /opt/wardrowbe/deploy/private/update.sh [branch, default main]
#
# Before changing anything it saves the current version and a database dump,
# so deploy/private/rollback.sh can put everything back exactly as it was,
# and makes an encrypted off-site backup of the database and photos.
# The data itself lives in Docker volumes that an update never removes.
set -euo pipefail
REF="${1:-main}"
cd /opt/wardrowbe
COMPOSE=(docker compose -f docker-compose.prod.yml -f deploy/private/docker-compose.private.yml)
SAVE=/var/backups/wardrowbe-rollback
mkdir -p "$SAVE" && chmod 700 "$SAVE"

echo "[update] Saving the current version for a rollback"
git rev-parse HEAD > "$SAVE/version"
docker exec wardrobe_postgres pg_dump -U wardrobe --clean --if-exists wardrobe > "$SAVE/database.sql.tmp"
# A dump without the items table means pg_dump didn't really work: stop before touching anything.
if ! grep -q 'CREATE TABLE public.clothing_items' "$SAVE/database.sql.tmp"; then
  echo "[update] STOPPED: the database copy looks incomplete, so nothing was changed."
  exit 1
fi
mv "$SAVE/database.sql.tmp" "$SAVE/database.sql"
# Also keep the last 10 copies with their date, so an older state is never lost
# by a second update in a row.
mkdir -p "$SAVE/history"
gzip -c "$SAVE/database.sql" > "$SAVE/history/database-$(date +%Y%m%d-%H%M%S).sql.gz"
ls -1t "$SAVE/history"/database-*.sql.gz | tail -n +11 | xargs -r rm -f

# Off-site copy of the database and all photos before the update, not only at night.
if [ -x /usr/local/bin/wardrowbe-backup ] && [ -f /etc/wardrowbe-backup.env ]; then
  echo "[update] Making an encrypted off-site backup (database and photos)"
  if ! /usr/local/bin/wardrowbe-backup >> /var/log/wardrowbe-backup.log 2>&1; then
    echo "[update] STOPPED: the backup failed (see /var/log/wardrowbe-backup.log), so nothing was changed."
    exit 1
  fi
else
  echo "[update] WARNING: no off-site backup is set up on this server (see README, Part 3b)."
fi

echo "[update] Downloading ${REF}"
git fetch origin
git checkout -q -B "$REF" "origin/${REF}"
if [ -f /etc/wardrowbe-backup.env ]; then
  install -m 755 deploy/private/backup.sh /usr/local/bin/wardrowbe-backup
fi

# Settings that newer versions need, added once with their defaults.
grep -q '^AI_TRYON_MODEL=' .env || \
  echo 'AI_TRYON_MODEL=google/gemini-nano-banana-2.1,google/gemini-3.1-flash-image' >> .env

echo "[update] Building"
"${COMPOSE[@]}" build
"${COMPOSE[@]}" pull --ignore-buildable

echo "[update] Restarting"
"${COMPOSE[@]}" up -d
echo "[update] Updating the database"
"${COMPOSE[@]}" exec -T backend alembic upgrade head
"${COMPOSE[@]}" restart worker image-worker
# nginx looks up the backend and frontend addresses only when it starts, so after they
# were recreated it must restart too, or the app answers "Bad gateway".
"${COMPOSE[@]}" restart nginx
docker image prune -f >/dev/null
# Keep test.<your domain> working if the tunnel container was recreated.
if docker inspect staging_nginx >/dev/null 2>&1; then
  bash deploy/private/staging.sh link >/dev/null || true
fi
echo "[update] Done. If something is wrong: /opt/wardrowbe/deploy/private/rollback.sh"
