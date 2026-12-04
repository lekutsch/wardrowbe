#!/usr/bin/env bash
# Updates the server to the latest version of your fork:
#   ssh root@wardrobe   (with Tailscale on)
#   /opt/wardrowbe/deploy/private/update.sh
set -euo pipefail
cd /opt/wardrowbe
COMPOSE=(docker compose -f docker-compose.prod.yml -f deploy/private/docker-compose.private.yml)

echo "[update] Downloading the latest version"
git pull --ff-only
if [ -f /etc/wardrowbe-backup.env ]; then
  install -m 755 deploy/private/backup.sh /usr/local/bin/wardrowbe-backup
fi

echo "[update] Building"
"${COMPOSE[@]}" build
"${COMPOSE[@]}" pull --ignore-buildable

echo "[update] Restarting"
"${COMPOSE[@]}" up -d
echo "[update] Updating the database"
"${COMPOSE[@]}" exec -T backend alembic upgrade head
"${COMPOSE[@]}" restart worker image-worker
docker image prune -f >/dev/null
echo "[update] Done"
