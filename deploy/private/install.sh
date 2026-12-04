#!/usr/bin/env bash
# One-shot installer for a private family Wardrowbe server.
#
# Run as root on a fresh Ubuntu 24.04 server with these environment variables:
#   DOMAIN              your domain on Cloudflare, e.g. example.com
#                       (the app is served at app.DOMAIN, sign-in at login.DOMAIN)
#   CF_TUNNEL_TOKEN     the Cloudflare Tunnel token
#   OPENROUTER_API_KEY  an OpenRouter API key
#   TS_AUTHKEY          a Tailscale auth key, for maintenance access only
#   ADMIN_EMAIL         your email address, for your own admin account
#   ADMIN_NAME          your first name
# Optional:
#   R2_ENDPOINT, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET
#                       Cloudflare R2 bucket for nightly encrypted backups
#                       (R2_ENDPOINT like https://<account id>.r2.cloudflarestorage.com)
#   AI_MODEL            OpenRouter model id for photo tagging and outfits
#   AI_TRYON_MODEL      OpenRouter image model(s) for try-on, comma-separated
#                       (the next one is used if the first fails)
#   REPO_URL / REPO_REF which repository and branch to install from
set -euo pipefail

: "${DOMAIN:?Set DOMAIN}"
: "${CF_TUNNEL_TOKEN:?Set CF_TUNNEL_TOKEN}"
: "${OPENROUTER_API_KEY:?Set OPENROUTER_API_KEY}"
: "${TS_AUTHKEY:?Set TS_AUTHKEY}"
: "${ADMIN_EMAIL:?Set ADMIN_EMAIL}"
: "${ADMIN_NAME:?Set ADMIN_NAME}"
AI_MODEL="${AI_MODEL:-google/gemini-3.8-flash}"
AI_TRYON_MODEL="${AI_TRYON_MODEL:-google/gemini-nano-banana-2.1,google/gemini-3.1-flash-image}"
APP_NAME="${APP_NAME:-Kleidy Minogue}"
REPO_URL="${REPO_URL:-https://github.com/lekutsch/wardrowbe.git}"
REPO_REF="${REPO_REF:-main}"
APP_DIR=/opt/wardrowbe
APP_URL="https://app.${DOMAIN}"
LOGIN_URL="https://login.${DOMAIN}"
COMPOSE=(docker compose -f docker-compose.prod.yml -f deploy/private/docker-compose.private.yml)

log() { echo "[wardrowbe-install] $*"; }

# Never stop for questions: Ubuntu's needrestart otherwise waits for an answer
# about restarting services after apt-get, which hangs an unattended install.
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a NEEDRESTART_SUSPEND=1

if [ "$(uname -s)" != "Linux" ] || [ "$(id -u)" != "0" ]; then
  echo "This installer runs on the server, not on your own computer."
  echo "Connect first with: ssh root@YOUR-SERVER-IP, then paste the line again."
  exit 1
fi

log "Adding swap space"
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 4G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
  sysctl -w vm.swappiness=10
  echo 'vm.swappiness=10' > /etc/sysctl.d/99-wardrowbe-swap.conf
fi

log "Installing Docker"
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sh
fi

log "Installing Tailscale (maintenance access for you only)"
if ! command -v tailscale >/dev/null; then
  curl -fsSL https://tailscale.com/install.sh | sh
fi
tailscale up --authkey="$TS_AUTHKEY" --hostname=wardrobe --ssh

log "Downloading Wardrowbe"
if [ ! -d "$APP_DIR/.git" ]; then
  git clone --branch "$REPO_REF" "$REPO_URL" "$APP_DIR"
fi
cd "$APP_DIR"
umask 077

if [ ! -f .env ]; then
  log "Writing .env with fresh secrets"
  cat > .env <<ENV
POSTGRES_USER=wardrobe
POSTGRES_PASSWORD=$(openssl rand -hex 24)
POSTGRES_DB=wardrobe
SECRET_KEY=$(openssl rand -hex 32)
NEXTAUTH_SECRET=$(openssl rand -hex 32)
APP_URL=${APP_URL}
NEXTAUTH_URL=${APP_URL}
# Cloudflare -> cloudflared -> nginx
TRUSTED_PROXY_COUNT=2

AI_BASE_URL=https://openrouter.ai/api/v1
AI_API_KEY=${OPENROUTER_API_KEY}
AI_VISION_MODEL=${AI_MODEL}
AI_TEXT_MODEL=${AI_MODEL}
AI_TRYON_MODEL=${AI_TRYON_MODEL}

CF_TUNNEL_TOKEN=${CF_TUNNEL_TOKEN}
POCKET_ID_URL=${LOGIN_URL}
POCKET_ID_ENCRYPTION_KEY=$(openssl rand -hex 32)
ENV
fi

if ! grep -q '^OIDC_CLIENT_ID=' .env; then
  log "Starting the sign-in service"
  API_KEY="$(openssl rand -hex 32)"
  POCKET_ID_STATIC_API_KEY="$API_KEY" "${COMPOSE[@]}" up -d pocket-id
  for _ in $(seq 1 60); do
    curl -sf http://127.0.0.1:1411/healthz >/dev/null && break
    sleep 2
  done

  log "Registering Wardrowbe with the sign-in service"
  RESPONSE="$(curl -sf -X POST http://127.0.0.1:1411/api/oidc/clients \
    -H "X-API-KEY: ${API_KEY}" -H 'Content-Type: application/json' \
    -d "{\"name\":\"${APP_NAME}\",\"callbackURLs\":[\"${APP_URL}/api/auth/callback/oidc\"],\"isPublic\":false,\"pkceEnabled\":true,\"skipConsent\":true,\"launchURL\":\"${APP_URL}\"}")"
  CLIENT_ID="$(printf '%s' "$RESPONSE" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')"
  CLIENT_SECRET="$(printf '%s' "$RESPONSE" | python3 -c 'import json,sys; print(json.load(sys.stdin)["createdSecret"]["secret"])')"

  log "Creating your admin account"
  # Creating it here also closes Pocket ID's open /setup page before the
  # tunnel makes it reachable, so nobody else can claim the admin account.
  ADMIN_JSON="$(ADMIN_EMAIL="$ADMIN_EMAIL" ADMIN_NAME="$ADMIN_NAME" python3 -c 'import json,os; print(json.dumps({"username":"admin","email":os.environ["ADMIN_EMAIL"],"firstName":os.environ["ADMIN_NAME"],"lastName":"","isAdmin":True}))')"
  ADMIN_ID="$(curl -sf -X POST http://127.0.0.1:1411/api/users \
    -H "X-API-KEY: ${API_KEY}" -H 'Content-Type: application/json' -d "$ADMIN_JSON" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')"
  LOGIN_TOKEN="$(curl -sf -X POST "http://127.0.0.1:1411/api/users/${ADMIN_ID}/one-time-access-token" \
    -H "X-API-KEY: ${API_KEY}" -H 'Content-Type: application/json' -d '{"ttl":"24h"}' \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')"
  echo "${LOGIN_URL}/lc/${LOGIN_TOKEN}" > /root/first-login-link.txt

  cat >> .env <<ENV

OIDC_ISSUER_URL=${LOGIN_URL}
OIDC_CLIENT_ID=${CLIENT_ID}
OIDC_CLIENT_SECRET=${CLIENT_SECRET}
ENV

  log "Naming the sign-in page"
  curl -sf http://127.0.0.1:1411/api/application-configuration/all -H "X-API-KEY: ${API_KEY}" \
    | APP_NAME="${APP_NAME}" python3 -c 'import json,os,sys; c={i["key"]:i["value"] for i in json.load(sys.stdin)}; c["appName"]=os.environ["APP_NAME"]; print(json.dumps(c))' \
    | curl -sf -X PUT http://127.0.0.1:1411/api/application-configuration \
        -H "X-API-KEY: ${API_KEY}" -H 'Content-Type: application/json' -d @- >/dev/null \
    || log "Could not set the sign-in page name (not critical)"
fi

log "Building the app (takes 10-15 minutes the first time)"
"${COMPOSE[@]}" build

log "Starting the app"
# Recreates pocket-id without the installation API key.
"${COMPOSE[@]}" pull --ignore-buildable
"${COMPOSE[@]}" up -d --force-recreate pocket-id
"${COMPOSE[@]}" up -d

log "Setting up the database"
for _ in $(seq 1 30); do
  "${COMPOSE[@]}" exec -T backend alembic upgrade head && break
  sleep 5
done
"${COMPOSE[@]}" restart worker image-worker

if [ -n "${R2_ENDPOINT:-}" ] && [ ! -f /etc/wardrowbe-backup.env ]; then
  log "Setting up nightly encrypted backups to Cloudflare R2"
  apt-get update -q >/dev/null || true
  apt-get install -y -q -o DPkg::Lock::Timeout=600 restic >/dev/null
  BACKUP_PASSWORD="$(openssl rand -hex 24)"
  cat > /etc/wardrowbe-backup.env <<ENV
RESTIC_REPOSITORY=s3:${R2_ENDPOINT%/}/${R2_BUCKET:?Set R2_BUCKET}
RESTIC_PASSWORD=${BACKUP_PASSWORD}
AWS_ACCESS_KEY_ID=${R2_ACCESS_KEY_ID:?Set R2_ACCESS_KEY_ID}
AWS_SECRET_ACCESS_KEY=${R2_SECRET_ACCESS_KEY:?Set R2_SECRET_ACCESS_KEY}
AWS_DEFAULT_REGION=auto
ENV
  chmod 600 /etc/wardrowbe-backup.env
  install -m 755 deploy/private/backup.sh /usr/local/bin/wardrowbe-backup
  echo '30 3 * * * root /usr/local/bin/wardrowbe-backup >> /var/log/wardrowbe-backup.log 2>&1' > /etc/cron.d/wardrowbe-backup
  sleep 20  # let the database finish starting
  /usr/local/bin/wardrowbe-backup >> /var/log/wardrowbe-backup.log 2>&1 \
    && log "First backup done." || log "First backup failed: see /var/log/wardrowbe-backup.log"
fi

log "Closing all incoming ports"
log "(If you are connected with ssh root@IP, that connection may drop now. The"
log " install finishes anyway. Reconnect with: ssh root@wardrobe, with Tailscale on.)"
# Cloudflare Tunnel and Tailscale both connect outwards, so nothing needs to
# be reachable from the internet. The app's own ports only listen on localhost.
if command -v ufw >/dev/null; then
  ufw --force reset >/dev/null
  ufw default deny incoming
  ufw default allow outgoing
  ufw allow in on tailscale0
  ufw allow 41641/udp   # Tailscale direct connections
  ufw --force enable
fi

log "Done."
if [ -f /etc/wardrowbe-backup.env ]; then
  log "BACKUP PASSWORD (save it in your note now, backups can't be restored without it):"
  log "   $(grep '^RESTIC_PASSWORD=' /etc/wardrowbe-backup.env | cut -d= -f2)"
fi
if [ -f /root/first-login-link.txt ]; then
  log "1) Open this link within 24 hours and add Face ID / Touch ID (a passkey):"
  log "   $(cat /root/first-login-link.txt)"
fi
log "2) Then open the app: ${APP_URL}"
