#!/usr/bin/env bash
# Puts the live system back to how it was before the last update.sh:
# the previous code version and the database as it was at that moment.
#   /opt/wardrowbe/deploy/private/rollback.sh
#
# Anything saved in the app after that update (new items, outfits) is lost,
# because the database goes back to the copy taken before the update.
# Photos uploaded since then stay on disk.
set -euo pipefail
cd /opt/wardrowbe
COMPOSE=(docker compose -f docker-compose.prod.yml -f deploy/private/docker-compose.private.yml)
SAVE=/var/backups/wardrowbe-rollback

if [ ! -f "$SAVE/version" ] || [ ! -f "$SAVE/database.sql" ]; then
  echo "[rollback] Nothing to roll back to: no update has been made with update.sh yet."
  exit 1
fi
PREV="$(cat "$SAVE/version")"
echo "[rollback] Going back to version ${PREV:0:7} from $(date -r "$SAVE/database.sql" '+%Y-%m-%d %H:%M')"
if [ "${1:-}" != "--yes" ]; then
  read -r -p "Data saved in the app since then will be lost. Continue? (yes/no) " ANSWER
  [ "$ANSWER" = "yes" ] || { echo "[rollback] Cancelled."; exit 1; }
fi

git checkout -q --detach "$PREV"
echo "[rollback] Building the previous version"
"${COMPOSE[@]}" build

echo "[rollback] Restoring the database"
"${COMPOSE[@]}" stop backend worker image-worker frontend
# Keep the current state too, so the rollback itself can be undone.
mkdir -p "$SAVE/history"
docker exec wardrobe_postgres pg_dump -U wardrobe --clean --if-exists wardrobe \
  | gzip > "$SAVE/history/before-rollback-$(date +%Y%m%d-%H%M%S).sql.gz"
# Start from an empty schema so tables a newer version added can't block the restore.
docker exec -e PGOPTIONS='-c client_min_messages=warning' wardrobe_postgres psql -q -v ON_ERROR_STOP=1 -U wardrobe wardrobe \
  -c 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;' >/dev/null
docker exec -i -e PGOPTIONS='-c client_min_messages=warning' wardrobe_postgres psql -q -v ON_ERROR_STOP=1 -U wardrobe wardrobe < "$SAVE/database.sql" >/dev/null

echo "[rollback] Starting"
"${COMPOSE[@]}" up -d
"${COMPOSE[@]}" restart nginx
if docker inspect staging_nginx >/dev/null 2>&1; then
  bash deploy/private/staging.sh link >/dev/null || true
fi
echo "[rollback] Done. The next update.sh moves forward again."
