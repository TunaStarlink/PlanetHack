#!/usr/bin/env bash
# Deploy the public television UI from GitHub Actions (.github/workflows/deploy-public.yml).
# Runs on the runner after `pnpm build` in public/. Needs DEPLOY_SSH_TARGET (root@<droplet>).
#
# Same idea as scripts/sync-public-site.sh ui: only the built page and its assets change.
# feed.json and media/ belong to the studio, which pushes plates with
# sync-public-site.sh feed|plate, so this script never writes or deletes them.
# It does not delete old hashed bundles in assets/ either, so a page already open
# in a browser can still load its chunks. The Caddyfile and compose file are
# compared with deploy/public/ and drift is reported, but they are not changed.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="${DEPLOY_SSH_TARGET:-}"
REMOTE_DIR="${REMOTE_DIR:-/root/planethack}"
DIST="$ROOT/public/dist"

if [[ ! "$TARGET" =~ ^[A-Za-z0-9._@:-]+$ ]]; then
  echo "DEPLOY_SSH_TARGET must look like root@<ip>" >&2
  exit 1
fi
if [[ ! -f "$DIST/index.html" || ! -d "$DIST/assets" ]]; then
  echo "missing $DIST/index.html or $DIST/assets; build public/ first" >&2
  exit 1
fi

SSH=(ssh -o BatchMode=yes -o ConnectTimeout=20)

echo "== current site on $TARGET"
"${SSH[@]}" "$TARGET" "ls -la $REMOTE_DIR $REMOTE_DIR/site 2>&1 | head -40"

echo "== Caddy config (read-only)"
# The Caddyfile and compose file are not deployed from here. The droplet's
# Caddyfile will also carry the PlanetHack-X /x route,
# and copying the repo's copy over it would drop that route. Report drift only.
for f in Caddyfile docker-compose.yml; do
  if "${SSH[@]}" "$TARGET" "cat $REMOTE_DIR/$f 2>/dev/null" | cmp -s - "$ROOT/deploy/public/$f"; then
    echo "$f matches deploy/public/$f"
  else
    echo "::warning::$REMOTE_DIR/$f on the droplet differs from deploy/public/$f. Left as it is; see docs/DEPLOY-ACTIONS.md."
    "${SSH[@]}" "$TARGET" "diff $REMOTE_DIR/$f - " < "$ROOT/deploy/public/$f" || true
  fi
done
if "${SSH[@]}" "$TARGET" "test -f $REMOTE_DIR/docker-compose.override.yml"; then
  echo "docker-compose.override.yml present on the droplet (not in this repo)"
fi

echo "== UI"
"${SSH[@]}" "$TARGET" "mkdir -p $REMOTE_DIR/site/assets"
rsync -a -e "${SSH[*]}" "$DIST/assets/" "$TARGET:$REMOTE_DIR/site/assets/"
# index.html last, so it never points at assets that are not there yet.
rsync -a -e "${SSH[*]}" "$DIST/index.html" "$TARGET:$REMOTE_DIR/site/index.html"

echo "== check"
"${SSH[@]}" "$TARGET" "test -s $REMOTE_DIR/site/index.html && ls $REMOTE_DIR/site"
echo "deployed ${GITHUB_SHA:-local build} to $TARGET"
