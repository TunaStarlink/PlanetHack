#!/usr/bin/env bash
# Publish the Studio onto this machine and restart tuna-starlink.service.
# Leaves .venv, art/, .env, and .env.local alone.
# Refuses to copy when ~/PlanetHack has uncommitted tracked changes.
# The restart serves the Studio. It does not turn posting on.
# SCHEDULE_ENABLED must already be false in backend/.env.local.
# true means this restart posts every 2 hours. Do not restart then. Ask Steven.
#
# PH_LOCAL_ROOT defaults to ~/PlanetHack, which the unit already uses.
# DEPLOY_SINK copies into that directory and does not restart anything.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
dest="${PH_LOCAL_ROOT:-$HOME/PlanetHack}"
if [[ -n "${DEPLOY_SINK:-}" ]]; then
  dest="$DEPLOY_SINK"
fi

static_src="$ROOT/backend/static"
if [[ ! -f "$static_src/index.html" ]]; then
  static_src="$ROOT/frontend/dist"
fi
if [[ ! -f "$static_src/index.html" ]]; then
  echo "missing built Studio UI. Build frontend/ or download the artifact into frontend/dist." >&2
  exit 1
fi

if [[ -z "${DEPLOY_SINK:-}" && -d "$dest/.git" ]]; then
  dirty="$(git -C "$dest" status --porcelain --untracked-files=no)"
  if [[ -n "$dirty" ]]; then
    echo "Refusing to deploy. $dest has uncommitted changes:" >&2
    printf '%s\n' "$dirty" >&2
    exit 1
  fi
fi

mkdir -p "$dest/backend" "$dest/backend/static"
rsync -a --delete \
  --exclude '.venv/' \
  --exclude 'art/' \
  --exclude 'static/' \
  --exclude '__pycache__/' \
  --exclude '.pytest_cache/' \
  --exclude '.env' \
  --exclude '.env.local' \
  --exclude '.requirements.sha256' \
  --exclude '*.sqlite' \
  "$ROOT/backend/" "$dest/backend/"
rsync -a --delete "$static_src/" "$dest/backend/static/"

if [[ -n "${DEPLOY_SINK:-}" ]]; then
  echo "local copy is at $dest"
  exit 0
fi

py="$dest/backend/.venv/bin/python"
if [[ ! -x "$py" ]]; then
  echo "no venv at $dest/backend/.venv. The unit was not restarted." >&2
  exit 1
fi

stamp="$dest/backend/.requirements.sha256"
sum="$(sha256sum "$dest/backend/requirements.txt" | awk '{print $1}')"
if [[ ! -f "$stamp" || "$(cat "$stamp")" != "$sum" ]]; then
  if [[ -x "$dest/backend/.venv/bin/pip" ]]; then
    "$dest/backend/.venv/bin/pip" install -q -r "$dest/backend/requirements.txt"
  elif command -v uv >/dev/null 2>&1; then
    uv pip install --python "$py" -r "$dest/backend/requirements.txt"
  else
    echo "requirements changed and the venv has no pip or uv. The unit was not restarted." >&2
    exit 1
  fi
  printf '%s\n' "$sum" > "$stamp"
fi

systemctl --user enable tuna-starlink.service
systemctl --user restart tuna-starlink.service
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if curl -fsS --max-time 2 http://127.0.0.1:8010/api/health -o /dev/null; then
    echo "local health ok"
    exit 0
  fi
  sleep 1
done
echo "local health check failed" >&2
exit 1
