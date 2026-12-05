#!/usr/bin/env bash
# Test copy of the app at https://test.<your domain>, next to the live system.
#
#   staging.sh up [branch]   build and start the test copy from a branch
#                            (default main). The first time it also copies your
#                            live data in and registers it with the sign-in service.
#   staging.sh refresh       replace the test data with a fresh copy of the live data
#                            (reminders and notifications stay off in the test copy)
#   staging.sh check         show items and outfits per person, live next to test
#   staging.sh stop          stop the test copy (frees memory; data is kept)
#   staging.sh delete        stop it and delete its data
#   staging.sh link          reconnect test.<your domain> (update.sh does this)
#
# It never writes to the live system. The only thing it touches there is the
# sign-in service, once, for a few seconds, to register the test address.
set -euo pipefail

LIVE=/opt/wardrowbe
DIR=/opt/kleidy-staging
# The staging override always comes from the live checkout, so any branch can be
# tested, even one made before the test copy existed.
STAGING=(docker compose -p kleidy-staging -f docker-compose.prod.yml -f "$LIVE/deploy/private/docker-compose.staging.yml")
LIVE_COMPOSE=(docker compose -f docker-compose.prod.yml -f deploy/private/docker-compose.private.yml)
VOLUMES=/var/lib/docker/volumes

log() { echo "[staging] $*"; }
live_env() { grep "^$1=" "$LIVE/.env" | cut -d= -f2-; }

LIVE_APP_URL="$(live_env APP_URL)"
DOMAIN="${LIVE_APP_URL#https://app.}"
TEST_URL="https://test.${DOMAIN}"

# Lets the live Cloudflare Tunnel reach staging_nginx, and nothing else of the
# test copy. Run again whenever either container was recreated.
link() {
  docker network inspect kleidy_test_link >/dev/null 2>&1 \
    || docker network create kleidy_test_link >/dev/null
  for c in staging_nginx wardrobe_cloudflared; do
    docker network connect kleidy_test_link "$c" 2>/dev/null || true
  done
}

# Read-only access to the live database: every statement in this session is refused if it
# would change anything, so these helpers can only ever look at live data.
live_sql() {
  docker exec -e PGOPTIONS='-c default_transaction_read_only=on -c client_min_messages=warning' \
    wardrobe_postgres psql -X -q -tA -v ON_ERROR_STOP=1 -U wardrobe -d wardrobe -c "$1"
}
test_sql() {
  docker exec -e PGOPTIONS='-c client_min_messages=warning' \
    staging_postgres psql -X -q -tA -v ON_ERROR_STOP=1 -U wardrobe -d wardrobe -c "$1"
}

# pg_isready on the socket already answers while the database image is still setting itself
# up (on a temporary server that is then stopped), so wait for a real query over TCP instead.
wait_for_test_db() {
  "${STAGING[@]}" up -d postgres redis >/dev/null
  for _ in $(seq 1 60); do
    docker exec staging_postgres psql -X -h 127.0.0.1 -U wardrobe -d wardrobe -tAc 'SELECT 1' >/dev/null 2>&1 && return 0
    sleep 2
  done
  log "STOPPED: the test database did not start."; exit 1
}

COUNT_SQL="SELECT (SELECT count(*) FROM users) || ' users, ' || (SELECT count(*) FROM clothing_items) || ' items, ' || (SELECT count(*) FROM outfits) || ' outfits'"
photo_count() { find "$1" -type f | wc -l; }

copy_live_data() {
  log "Copying the live data into the test copy (the live system is only read)"
  "${STAGING[@]}" stop backend worker image-worker frontend >/dev/null 2>&1 || true
  wait_for_test_db
  rm -f "$DIR/.data-copied"
  test_sql 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;' >/dev/null
  docker exec wardrobe_postgres pg_dump -U wardrobe wardrobe \
    | docker exec -i -e PGOPTIONS='-c client_min_messages=warning' staging_postgres psql -X -q -v ON_ERROR_STOP=1 -U wardrobe wardrobe >/dev/null
  # The copy holds everyone's reminder times and notification channels. The test copy must not
  # send anyone a second "outfit of the day" (or spend AI credit on it), so in the TEST database
  # only, reminders are switched off and unsent notifications are dropped. Live is not touched.
  test_sql "
    UPDATE schedules SET enabled = false;
    UPDATE notification_settings SET enabled = false;
    UPDATE notifications SET status = 'failed', error_message = 'Not sent: test copy'
      WHERE status IN ('pending', 'retrying');" >/dev/null
  rm -rf "${VOLUMES}/kleidy-staging_uploads_data/_data/"*
  cp -a "${VOLUMES}/wardrowbe_uploads_data/_data/." "${VOLUMES}/kleidy-staging_uploads_data/_data/"

  # Check that the copy is complete before calling it done.
  local live_rows test_rows live_photos test_photos
  live_rows="$(live_sql "$COUNT_SQL")"
  test_rows="$(test_sql "$COUNT_SQL")"
  live_photos="$(photo_count "${VOLUMES}/wardrowbe_uploads_data/_data")"
  test_photos="$(photo_count "${VOLUMES}/kleidy-staging_uploads_data/_data")"
  log "Live: ${live_rows}, ${live_photos} photo files"
  log "Test: ${test_rows}, ${test_photos} photo files"
  if [ "$live_rows" != "$test_rows" ] || [ "$live_photos" != "$test_photos" ]; then
    log "STOPPED: the test copy differs from the live data (maybe someone was using the app"
    log "just now). Nothing live was changed. Run this again: staging.sh refresh"
    exit 1
  fi
  touch "$DIR/.data-copied"
  log "Copy complete and checked."
}

# Per person: items, outfits and whether onboarding is done, live next to test.
check() {
  local q="SELECT rpad(u.email, 36) || ' | ' || lpad((SELECT count(*) FROM clothing_items i WHERE i.user_id = u.id)::text, 5) || ' items | ' || lpad((SELECT count(*) FROM outfits o WHERE o.user_id = u.id)::text, 5) || ' outfits | onboarding ' || CASE WHEN u.onboarding_completed THEN 'done' ELSE 'NOT done' END FROM users u ORDER BY u.email"
  echo "LIVE (app.${DOMAIN}):"
  live_sql "$q" | sed 's/^/  /'
  echo "TEST (test.${DOMAIN}):"
  if docker exec staging_postgres true 2>/dev/null; then
    test_sql "$q" | sed 's/^/  /'
  else
    echo "  (test copy is not running: staging.sh up main)"
  fi
}

register_with_sign_in() {
  log "Registering ${TEST_URL} with the sign-in service (a few seconds of login downtime)"
  local key response
  key="$(openssl rand -hex 32)"
  (cd "$LIVE" && POCKET_ID_STATIC_API_KEY="$key" "${LIVE_COMPOSE[@]}" up -d pocket-id >/dev/null 2>&1)
  for _ in $(seq 1 60); do curl -sf http://127.0.0.1:1411/healthz >/dev/null && break; sleep 1; done
  response="$(curl -sf -X POST http://127.0.0.1:1411/api/oidc/clients \
    -H "X-API-KEY: ${key}" -H 'Content-Type: application/json' \
    -d "{\"name\":\"Kleidy Minogue (Test)\",\"callbackURLs\":[\"${TEST_URL}/api/auth/callback/oidc\"],\"isPublic\":false,\"pkceEnabled\":true,\"skipConsent\":true,\"launchURL\":\"${TEST_URL}\"}")" || true
  (cd "$LIVE" && "${LIVE_COMPOSE[@]}" up -d pocket-id >/dev/null 2>&1)
  [ -n "$response" ] || { log "Could not register with the sign-in service."; exit 1; }
  CLIENT_ID="$(printf '%s' "$response" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')"
  CLIENT_SECRET="$(printf '%s' "$response" | python3 -c 'import json,sys; print(json.load(sys.stdin)["createdSecret"]["secret"])')"
}

write_env() {
  log "Writing the test copy's settings"
  umask 077
  register_with_sign_in
  cat > "$DIR/.env" <<ENV
POSTGRES_USER=wardrobe
POSTGRES_PASSWORD=$(openssl rand -hex 24)
POSTGRES_DB=wardrobe
SECRET_KEY=$(openssl rand -hex 32)
NEXTAUTH_SECRET=$(openssl rand -hex 32)
APP_URL=${TEST_URL}
NEXTAUTH_URL=${TEST_URL}
TRUSTED_PROXY_COUNT=2

AI_BASE_URL=$(live_env AI_BASE_URL)
AI_API_KEY=$(live_env AI_API_KEY)
AI_VISION_MODEL=$(live_env AI_VISION_MODEL)
AI_TEXT_MODEL=$(live_env AI_TEXT_MODEL)
AI_TRYON_MODEL=$(live_env AI_TRYON_MODEL)

OIDC_ISSUER_URL=$(live_env OIDC_ISSUER_URL)
OIDC_CLIENT_ID=${CLIENT_ID}
OIDC_CLIENT_SECRET=${CLIENT_SECRET}
ENV
}

migrate_and_start() {
  "${STAGING[@]}" up -d
  log "Updating the test database to this version"
  local migrated=no
  for _ in $(seq 1 30); do
    if "${STAGING[@]}" exec -T backend alembic upgrade head; then migrated=yes; break; fi
    sleep 5
  done
  [ "$migrated" = yes ] || { log "STOPPED: the test database could not be updated (see the lines above)."; exit 1; }
  "${STAGING[@]}" restart worker image-worker nginx >/dev/null
  link
}

case "${1:-}" in
  up)
    REF="${2:-main}"
    if [ ! -d "$DIR/.git" ]; then
      git clone -q "$(git -C "$LIVE" remote get-url origin)" "$DIR"
    fi
    cd "$DIR"
    git fetch -q origin
    git checkout -q --detach "origin/${REF}"
    log "Version: ${REF} ($(git rev-parse --short HEAD))"
    FIRST_RUN=no
    if [ ! -f .env ]; then write_env; FIRST_RUN=yes; fi
    # Settings added after the test copy was made follow the live system.
    for key in AI_TRYON_MODEL; do
      if ! grep -q "^${key}=" .env && grep -q "^${key}=" "$LIVE/.env"; then
        echo "${key}=$(live_env "$key")" >> .env
      fi
    done
    log "Building (a few minutes)"
    "${STAGING[@]}" build
    "${STAGING[@]}" pull --ignore-buildable -q
    "${STAGING[@]}" create
    wait_for_test_db
    if [ "$FIRST_RUN" = yes ] || [ ! -f .data-copied ]; then
      copy_live_data
    fi
    migrate_and_start
    log "Ready: ${TEST_URL}"
    log "Its data is from the last copy. For today's live data run: staging.sh refresh"
    log "When the test is good, put exactly this version live with: update.sh"
    ;;
  refresh)
    [ -f "$DIR/.env" ] || { log "No test copy yet. Run first: staging.sh up main"; exit 1; }
    cd "$DIR"
    copy_live_data
    migrate_and_start
    log "Test copy now has a fresh copy of the live data: ${TEST_URL}"
    ;;
  stop)
    cd "$DIR" && "${STAGING[@]}" stop
    log "Stopped. Start it again with: staging.sh up [branch]"
    ;;
  check)
    check
    ;;
  link)
    link
    log "Linked: ${TEST_URL}"
    ;;
  delete)
    cd "$DIR" && "${STAGING[@]}" down -v
    rm -f .data-copied
    docker network rm kleidy_test_link >/dev/null 2>&1 || true
    log "Deleted the test copy and its data. The live system is unchanged."
    ;;
  *)
    sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'
    ;;
esac
