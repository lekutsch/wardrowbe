#!/usr/bin/env bash
# Puts the version that is running on the test copy live. Only a version that was
# tried on test.<your domain> can reach the real app:
#   ssh root@100.122.117.21
#   /opt/wardrowbe/deploy/private/staging.sh up main     (test first)
#   /opt/wardrowbe/deploy/private/update.sh              (then live)
#
# Before changing anything it saves the current version and a database dump,
# so deploy/private/rollback.sh can put everything back exactly as it was,
# and makes an encrypted off-site backup of the database and photos.
# The data itself lives in Docker volumes that an update never removes.
#
# Emergency only, skipping the test copy: update.sh --untested [branch, default main]
set -euo pipefail
# Everything runs from main(), which bash reads completely before starting, so the
# script can't trip over itself when the update replaces this file.
main() {
cd /opt/wardrowbe
COMPOSE=(docker compose -f docker-compose.prod.yml -f deploy/private/docker-compose.private.yml)
STAGING_DIR=/opt/kleidy-staging
ASSUME_YES=no
UNTESTED_REF=""
while [ $# -gt 0 ]; do
  case "$1" in
    --yes) ASSUME_YES=yes ;;
    --untested)
      UNTESTED_REF=main
      if [ $# -gt 1 ] && [ "${2#--}" = "$2" ]; then UNTESTED_REF="$2"; shift; fi ;;
    *)
      echo "[update] update.sh no longer takes a branch name: it puts live what runs on test."
      echo "[update] Test first:  /opt/wardrowbe/deploy/private/staging.sh up $1"
      echo "[update] Then:        /opt/wardrowbe/deploy/private/update.sh"
      exit 1 ;;
  esac
  shift
done

git fetch -q origin
if [ -n "$UNTESTED_REF" ]; then
  TARGET="$(git rev-parse "origin/${UNTESTED_REF}")"
  echo "[update] WARNING: ${UNTESTED_REF} (${TARGET:0:7}) goes live WITHOUT being tried on test."
else
  if [ ! -d "$STAGING_DIR/.git" ]; then
    echo "[update] STOPPED: there is no test copy yet, so nothing has been tested."
    echo "[update] First: /opt/wardrowbe/deploy/private/staging.sh up main"
    exit 1
  fi
  TARGET="$(git -C "$STAGING_DIR" rev-parse HEAD)"
  # Only merged work goes live, so the real app never runs a side branch.
  if ! git merge-base --is-ancestor "$TARGET" origin/main 2>/dev/null; then
    echo "[update] STOPPED: the test copy runs ${TARGET:0:7}, which is not merged into main yet."
    echo "[update] Merge it on GitHub, then: staging.sh up main, test again, then update.sh."
    exit 1
  fi
  if [ "$(git rev-parse origin/main)" != "$TARGET" ]; then
    echo "[update] Note: main has newer changes that are not on test yet. They stay off the live app."
  fi
  echo "[update] Version on test: ${TARGET:0:7} ($(git log -1 --format='%cd, %s' --date='format:%Y-%m-%d %H:%M' "$TARGET"))"
fi
if [ "$(git rev-parse HEAD)" = "$TARGET" ]; then
  echo "[update] The live app already runs this version. Nothing to do."
  exit 0
fi
if [ "$ASSUME_YES" != yes ]; then
  read -r -p "[update] Put this version live now? (yes/no) " ANSWER
  [ "$ANSWER" = "yes" ] || { echo "[update] Cancelled. Nothing was changed."; exit 1; }
fi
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

echo "[update] Switching to ${TARGET:0:7}"
git checkout -q --detach "$TARGET"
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
}
main "$@"
exit
