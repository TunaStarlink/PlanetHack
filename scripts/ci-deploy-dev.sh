#!/usr/bin/env bash
# Publish the built public television onto this machine and restart its user unit.
# Copies assets/ first, then index.html. Leaves feed.json and media/ alone.
# Does not touch ~/PlanetHack or the studio unit.
#
# PH_DEV_ROOT defaults to ~/PlanetHack-public, which planethack-public.service serves.
# DEPLOY_SINK copies into that directory and does not restart anything.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
dest="${PH_DEV_ROOT:-$HOME/PlanetHack-public}"
if [[ -n "${DEPLOY_SINK:-}" ]]; then
  dest="$DEPLOY_SINK"
fi

html="$ROOT/public/dist/index.html"
assets="$ROOT/public/dist/assets"
if [[ ! -f "$html" || ! -d "$assets" ]]; then
  echo "missing built public/dist. Build public/ or download the artifact there." >&2
  exit 1
fi

mkdir -p "$dest/assets"
cp -a "$assets/." "$dest/assets/"
cp -a "$html" "$dest/index.html"
cp -a "$ROOT/scripts/serve-public-dev.py" "$dest/serve-public-dev.py"

if [[ -n "${DEPLOY_SINK:-}" ]]; then
  echo "dev copy is at $dest"
  exit 0
fi

mkdir -p "$HOME/.config/systemd/user"
cp -a "$ROOT/deploy/planethack-public-dev.service" \
  "$HOME/.config/systemd/user/planethack-public.service"
systemctl --user daemon-reload
systemctl --user enable planethack-public.service
systemctl --user restart planethack-public.service
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if curl -fsS --max-time 2 http://127.0.0.1:8015/ -o /dev/null; then
    echo "dev health ok"
    exit 0
  fi
  sleep 1
done
echo "dev health check failed" >&2
exit 1
