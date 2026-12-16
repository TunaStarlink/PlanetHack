#!/usr/bin/env bash
# Copy a built public/dist to the droplet.
# Sends assets/ first, then index.html. Does not delete old hashed bundles.
# Does not write feed.json, media/, the Caddyfile, or compose.
#
# DROPLET_HOST, DROPLET_SSH_KEY, and DROPLET_KNOWN_HOSTS come from the workflow.
# When DROPLET_HOST is unset the build stands and nothing is deployed.
# DEPLOY_SINK is a local directory used to check the copy. It skips SSH.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if [[ -z "${DROPLET_HOST:-}" && -z "${DEPLOY_SINK:-}" ]]; then
  echo "DROPLET_HOST is not set. The site was built. Nothing was deployed."
  exit 0
fi

html="$ROOT/public/dist/index.html"
assets="$ROOT/public/dist/assets"
if [[ ! -f "$html" || ! -d "$assets" ]]; then
  echo "missing $html or $assets. Build public/ first." >&2
  exit 1
fi

warn_drift() {
  local local_file="$1"
  local remote_file="$2"
  local label="$3"
  if [[ ! -f "$remote_file" ]]; then
    echo "warning: droplet $label is missing. Left it alone."
    return 0
  fi
  if ! cmp -s "$local_file" "$remote_file"; then
    echo "warning: droplet $label differs from $local_file. Left the droplet copy in place."
  else
    echo "$label matches the repo"
  fi
}

copy_ui() {
  local site="$1"
  mkdir -p "$site/assets"
  # Assets first, so a new index.html never points at a file that is not there yet.
  cp -a "$assets/." "$site/assets/"
  cp -a "$html" "$site/index.html"
}

if [[ -n "${DEPLOY_SINK:-}" ]]; then
  copy_ui "$DEPLOY_SINK/site"
  warn_drift "$ROOT/deploy/public/Caddyfile" "$DEPLOY_SINK/Caddyfile" "Caddyfile"
  warn_drift "$ROOT/deploy/public/docker-compose.yml" "$DEPLOY_SINK/docker-compose.yml" "docker-compose.yml"
  echo "deployed public ui to $DEPLOY_SINK"
  exit 0
fi

if [[ ! "$DROPLET_HOST" =~ ^[A-Za-z0-9._-]+$ ]]; then
  echo "DROPLET_HOST has unexpected characters" >&2
  exit 1
fi
if [[ -z "${DROPLET_SSH_KEY:-}" || -z "${DROPLET_KNOWN_HOSTS:-}" ]]; then
  echo "DROPLET_SSH_KEY or DROPLET_KNOWN_HOSTS is not set" >&2
  exit 1
fi

umask 077
mkdir -p "$HOME/.ssh"
chmod 700 "$HOME/.ssh"
key="$HOME/.ssh/planethack_gha_deploy"
known="$HOME/.ssh/known_hosts"
printf '%s\n' "$DROPLET_SSH_KEY" > "$key"
chmod 600 "$key"
printf '%s\n' "$DROPLET_KNOWN_HOSTS" > "$known"
chmod 600 "$known"
unset DROPLET_SSH_KEY

target="root@${DROPLET_HOST}"
ssh_opts=(
  -i "$key"
  -o BatchMode=yes
  -o IdentitiesOnly=yes
  -o StrictHostKeyChecking=yes
  -o UserKnownHostsFile="$known"
)

ssh_droplet() {
  # Callers pass one remote command string. It is not expanded again here.
  # shellcheck disable=SC2029
  ssh "${ssh_opts[@]}" "$target" "$@"
}

export RSYNC_RSH="ssh -i ${key} -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=${known}"

ssh_droplet "mkdir -p /root/planethack/site/assets"
rsync -a "$assets/" "${target}:/root/planethack/site/assets/"
rsync -a "$html" "${target}:/root/planethack/site/index.html"

tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
check_remote() {
  local label="$1"
  local local_file="$2"
  local remote_path="$3"
  if ! ssh_droplet "cat $(printf '%q' "$remote_path")" > "$tmp"; then
    echo "warning: could not read droplet $label. Left it in place."
    return 0
  fi
  warn_drift "$local_file" "$tmp" "$label"
}
check_remote "Caddyfile" "$ROOT/deploy/public/Caddyfile" "/root/planethack/Caddyfile"
check_remote "docker-compose.yml" "$ROOT/deploy/public/docker-compose.yml" "/root/planethack/docker-compose.yml"

curl -fsS --max-time 20 "https://planethack.space/" -o /dev/null
curl -fsS --max-time 20 "https://planethack.space/feed.json" -o /dev/null
echo "deployed public ui"
