#!/usr/bin/env bash
# One-shot installer for a private Wardrowbe server reachable only over Tailscale.
# Run as root on a fresh Ubuntu 24.04 server with two environment variables set:
#   TS_AUTHKEY          a Tailscale auth key (https://login.tailscale.com/admin/settings/keys)
#   OPENROUTER_API_KEY  an OpenRouter API key (https://openrouter.ai/settings/keys)
# Optional:
#   AI_MODEL            OpenRouter model id for both photo tagging and outfits
#   REPO_URL / REPO_REF which repository and branch to install from
set -euo pipefail

: "${TS_AUTHKEY:?Set TS_AUTHKEY}"
: "${OPENROUTER_API_KEY:?Set OPENROUTER_API_KEY}"
AI_MODEL="${AI_MODEL:-google/gemini-3.6-flash}"
REPO_URL="${REPO_URL:-https://github.com/lekutsch/wardrowbe.git}"
REPO_REF="${REPO_REF:-main}"
APP_DIR=/opt/wardrowbe
TS_HOSTNAME="${TS_HOSTNAME:-wardrobe}"

log() { echo "[wardrowbe-install] $*"; }

log "Adding swap space"
# Lets the stack run on a 2 GB server: background removal briefly needs more
# memory than that, and swap absorbs the peak instead of the process being killed.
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

log "Installing Tailscale"
if ! command -v tailscale >/dev/null; then
  curl -fsSL https://tailscale.com/install.sh | sh
fi
tailscale up --authkey="$TS_AUTHKEY" --hostname="$TS_HOSTNAME" --ssh

TS_DNS_NAME="$(tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
APP_URL="https://${TS_DNS_NAME}"
log "Tailscale address: $APP_URL"

log "Downloading Wardrowbe"
if [ ! -d "$APP_DIR/.git" ]; then
  git clone --branch "$REPO_REF" "$REPO_URL" "$APP_DIR"
fi
cd "$APP_DIR"

if [ ! -f .env ]; then
  log "Writing .env with fresh secrets"
  umask 077
  cat > .env <<ENV
POSTGRES_USER=wardrobe
POSTGRES_PASSWORD=$(openssl rand -hex 24)
POSTGRES_DB=wardrobe
SECRET_KEY=$(openssl rand -hex 32)
NEXTAUTH_SECRET=$(openssl rand -hex 32)
FORWARD_AUTH_SECRET=$(openssl rand -hex 32)
APP_URL=${APP_URL}
NEXTAUTH_URL=${APP_URL}
# Tailscale Serve -> Caddy -> nginx
TRUSTED_PROXY_COUNT=2

AI_BASE_URL=https://openrouter.ai/api/v1
AI_API_KEY=${OPENROUTER_API_KEY}
AI_VISION_MODEL=${AI_MODEL}
AI_TEXT_MODEL=${AI_MODEL}
ENV
fi

log "Starting the app"
docker compose -f docker-compose.prod.yml -f deploy/private/docker-compose.private.yml pull
docker compose -f docker-compose.prod.yml -f deploy/private/docker-compose.private.yml up -d

log "Publishing it on your tailnet only"
tailscale serve --bg 8081

log "Closing all incoming ports except Tailscale"
# Providers without a cloud firewall (e.g. Contabo) leave every port open.
# The app's own ports only listen on localhost, and Tailscale SSH replaces
# normal SSH, so nothing needs to be reachable from the internet.
if command -v ufw >/dev/null; then
  ufw --force reset >/dev/null
  ufw default deny incoming
  ufw default allow outgoing
  ufw allow in on tailscale0
  ufw allow 41641/udp   # Tailscale direct connections (faster than relays)
  ufw --force enable
fi

log "Done. Open $APP_URL on a device signed in to your Tailscale."
