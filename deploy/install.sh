#!/bin/sh
# Install the systemd user units for CN Braindance from this checkout. Run as your normal user (no sudo).
set -e
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS" "$APP_DIR/logs" "$APP_DIR/data"
for f in "$APP_DIR"/deploy/systemd/*; do
  sed "s#@APP_DIR@#$APP_DIR#g" "$f" > "$UNITS/$(basename "$f")"
done
systemctl --user daemon-reload
systemctl --user enable --now ai-news-web.service
for t in digest research projects notify schedule stocks stock-alerts; do
  systemctl --user enable --now "ai-news-$t.timer"
done
echo "Installed. Optional: ai-news-discord.service (after setup_discord.py), hermes-dashboard.service."
echo "Keep services running without a login session:  loginctl enable-linger \"$USER\""
