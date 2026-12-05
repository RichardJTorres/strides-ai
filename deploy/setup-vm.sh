#!/usr/bin/env bash
# Sets up a fresh Debian VM (e.g. the free GCP e2-micro) to run Strides from the image CI publishes.
# Safe to run again. Usage, on the VM:
#   curl -fsSL https://raw.githubusercontent.com/RichardJTorres/strides-ai/main/deploy/setup-vm.sh | bash
# The first run stops after writing /opt/strides/.env: fill it in, then run it again.
set -euo pipefail

APP_DIR=/opt/strides
RAW=https://raw.githubusercontent.com/RichardJTorres/strides-ai/main

# 1 GB of RAM is tight for Docker pulls; 1 GB of swap keeps them from being OOM-killed.
if ! swapon --show | grep -q /swapfile; then
  echo "==> Adding 1 GB swap"
  sudo fallocate -l 1G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile >/dev/null
  sudo swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

if ! command -v docker >/dev/null; then
  echo "==> Installing Docker (official apt repository)"
  sudo apt-get update -qq
  sudo apt-get install -y -qq ca-certificates curl
  sudo install -m 0755 -d /etc/apt/keyrings
  sudo curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
  . /etc/os-release
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $VERSION_CODENAME stable" \
    | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
  sudo apt-get update -qq
  sudo apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-compose-plugin
fi

if ! command -v cloudflared >/dev/null; then
  echo "==> Installing cloudflared"
  sudo mkdir -p --mode=0755 /usr/share/keyrings
  curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg | sudo tee /usr/share/keyrings/cloudflare-main.gpg >/dev/null
  echo "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main" \
    | sudo tee /etc/apt/sources.list.d/cloudflared.list >/dev/null
  sudo apt-get update -qq
  sudo apt-get install -y -qq cloudflared
fi

echo "==> Preparing $APP_DIR"
sudo mkdir -p "$APP_DIR/data"
# The container runs as uid 1000 and must own its data folder.
sudo chown 1000:1000 "$APP_DIR/data"
# Fetched once, so a rollback pin (image: ...:sha-<commit>) survives re-running this script.
[ -f "$APP_DIR/docker-compose.yml" ] || sudo curl -fsSL "$RAW/docker-compose.yml" -o "$APP_DIR/docker-compose.yml"
sudo curl -fsSL "$RAW/deploy/strides-update.service" -o /etc/systemd/system/strides-update.service
sudo curl -fsSL "$RAW/deploy/strides-update.timer" -o /etc/systemd/system/strides-update.timer

if [ ! -f "$APP_DIR/.env" ]; then
  sudo tee "$APP_DIR/.env" >/dev/null <<ENV
# Strides settings. Keep this file private (it is chmod 600).
STRIDES_DATA_PATH=$APP_DIR/data

STRAVA_CLIENT_ID=
STRAVA_CLIENT_SECRET=

PROVIDER=claude
ANTHROPIC_API_KEY=

# The address you open the app at, e.g. https://strides.example.com
PUBLIC_URL=
# Login password for the app. Generated; change it if you like.
APP_PASSWORD=$(openssl rand -base64 24 | tr -d '/+=')
ENV
  sudo chmod 600 "$APP_DIR/.env"
  echo
  echo "Created $APP_DIR/.env. Fill it in with:  sudo nano $APP_DIR/.env"
  echo "then run this script again."
  exit 0
fi

provider=$(sudo sed -n 's/^PROVIDER=//p' "$APP_DIR/.env")
case "${provider:-claude}" in
  gemini) llm_key=GEMINI_API_KEY ;;
  openai) llm_key=OPENAI_API_KEY ;;
  ollama) llm_key=OLLAMA_MODEL ;;
  *) llm_key=ANTHROPIC_API_KEY ;;
esac
for key in STRAVA_CLIENT_ID STRAVA_CLIENT_SECRET PUBLIC_URL "$llm_key"; do
  if ! sudo grep -Eq "^$key=.+" "$APP_DIR/.env"; then
    echo "$key is empty in $APP_DIR/.env. Fill it in (sudo nano $APP_DIR/.env) and run this again."
    exit 1
  fi
done

echo "==> Pulling the image"
if ! (cd "$APP_DIR" && sudo docker compose pull --quiet); then
  echo "Could not pull the image. Is the strides-ai package public on GitHub (guide step 1)?"
  exit 1
fi

echo "==> Starting Strides and the update timer"
sudo systemctl daemon-reload
sudo systemctl enable --now strides-update.timer
sudo systemctl start strides-update.service

for i in $(seq 1 30); do
  if curl -fsS --max-time 5 http://127.0.0.1:8000/api/health >/dev/null; then
    echo "Strides is up on http://127.0.0.1:8000 (reach it through the Cloudflare Tunnel)."
    exit 0
  fi
  sleep 2
done
echo "Strides did not answer. Logs: cd $APP_DIR && sudo docker compose logs"
exit 1
