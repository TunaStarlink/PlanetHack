#!/usr/bin/env bash
# One backup run of Planet Hack: the droplet, and the studio on the Beelink that makes and pushes the television.
# Read-only on the droplet: nothing there is written, restarted or rebuilt. The plan and the restore: docs/BACKUP.md.
#
#   bash deploy/backup/backup-run.sh        # one stamped run into $STAGE/runs/<stamp>/, then local prune
#
# The droplet is reached as PUBLIC_SSH from deploy/public/.env (not in git), the file scripts/push-public.sh reads.
#
# A run, staged outside the repo:
#   deploy.tar.gz     /root/planethack: docker-compose.yml, Caddyfile, their *.bak-* copies, and .env when it holds
#                     PUBLIC_HOST alone (any other key is a secret: the run leaves .env out and STATUS says so)
#   deploy.files      the file names in deploy.tar.gz, for the restore drill
#   drift.tsv         the droplet's docker-compose.yml and Caddyfile against deploy/public/ at this repo's HEAD
#   site.tsv          the television's files against this box's public/ build; every file this box cannot
#                     republish lands in site-missing.tar.gz
#   images.tsv        the Caddy container's image id
#   repos.txt         this repo's HEAD and dirty count
#   studio/art/       the studio's art/: every plate, experiments/, the news and schedule state. Unchanged files are
#                     hard links into the previous run. art.files and art.tsv count them for the drill
#   studio/repo.head, repo.patch, untracked.tar.gz   the checkout's HEAD, its uncommitted diff (git diff --binary
#                     HEAD) and its untracked files, ignored and *.log files aside
#   studio/setup.tar.gz   the user units, ~/.ssh/config, deploy/public/.env, the Windows .wslconfig, WSL firewall
#                     rules and WSL keep-alive task (wsl-keepalive.ps1), the venv's pip freeze, and state.tsv (linger,
#                     unit states, the keep-alive task's state, tool versions)
#   secrets/studio.tar.gz.gpg, index.tsv   backend/.env.local and the droplet's SSH key, piped into gpg --encrypt to
#                     the recipient in ~/.config/planethack-backup/recipient; never written in plaintext
#   STATUS            the run's exit code and each missing row
#   MANIFEST.sha256   written last: sha256 of every file but run.log
#
# Exit 0: every row landed. 2: no deploy/public/.env or no PUBLIC_SSH in it. 4: another run holds the lock.
# 6: a row is missing (STATUS names it); the rows that landed are in the run. 7: the secrets are missing, no recipient
# set included. 6 wins over 7.
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
TSA=${TSA:-$HOME/tuna-starlink-app}                       # the checkout whose public/ build is pushed
ENV_FILE=${ENV_FILE:-$TSA/deploy/public/.env}
STAGE=${STAGE:-$HOME/planethack-backups}
PH_DIR=/root/planethack
KEEP_DAILY=${KEEP_DAILY:-14}
KEEP_WEEKLY=${KEEP_WEEKLY:-8}
RCPT_FILE=${RCPT_FILE:-$HOME/.config/planethack-backup/recipient}
RECIPIENT=${RECIPIENT:-$( [ -f "$RCPT_FILE" ] && tr -d '[:space:]' < "$RCPT_FILE" )}
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=30)

PH=${PLANETHACK_SSH:-$( [ -f "$ENV_FILE" ] && sed -n 's/^PUBLIC_SSH=//p' "$ENV_FILE" | tr -d "\"' " )}
[[ "${PH:-}" =~ ^[A-Za-z0-9._@:-]+$ ]] || { echo "no PUBLIC_SSH in $ENV_FILE (or PLANETHACK_SSH)" >&2; exit 2; }

STAMP=$(date -u +%Y-%m-%dT%H%MZ)
RUN=$STAGE/runs/$STAMP
mkdir -p "$STAGE/runs"
exec 9>"$STAGE/.lock"
flock -n 9 || { echo "another backup-run holds $STAGE/.lock" >&2; exit 4; }
mkdir -p "$RUN"
umask 077
ROW_FAIL=0; SEC_FAIL=0; MISSING=()
log() { printf '%s %s\n' "$(date -u +%H:%M:%SZ)" "$*" | tee -a "$RUN/run.log"; }
row_bad() { ROW_FAIL=1; log "   !! $*"; MISSING+=("$1"); }
sec_bad() { SEC_FAIL=1; log "   !! $*"; MISSING+=("$1"); }
ph() { "${SSH[@]}" "$PH" "$@"; }
log "run $STAMP -> $RUN"

log "== droplet"
if ph true 2>/dev/null; then
  # ---------- the deploy files ----------
  keys=$(ph "cd $PH_DIR && [ -f .env ] && sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p' .env" 2>/dev/null | sort -u | paste -sd' ')
  envf=""
  case "$keys" in
    PUBLIC_HOST) envf=.env ;;
    "") row_bad env "$PH_DIR/.env is missing or holds no key" ;;
    *) row_bad env "$PH_DIR/.env holds keys other than PUBLIC_HOST ($keys): a secret is not taken in the clear, so .env is not in this run" ;;
  esac
  if ph "cd $PH_DIR && tar -cz docker-compose.yml Caddyfile $envf \$(ls *.bak-* 2>/dev/null)" > "$RUN/deploy.tar.gz" \
     && gunzip -t "$RUN/deploy.tar.gz" 2>/dev/null; then
    tar -tzf "$RUN/deploy.tar.gz" | grep -v '/$' > "$RUN/deploy.files"
    log "   deploy: $(paste -sd' ' "$RUN/deploy.files")"
    # the droplet's two deploy files against this repo's deploy/public/ at HEAD
    { echo "# $PH_DIR against tuna-starlink-app $(git -C "$REPO" rev-parse HEAD) deploy/public/: same or differs"
      for f in docker-compose.yml Caddyfile; do
        a=$(tar -xzOf "$RUN/deploy.tar.gz" "$f" | sha256sum | cut -d' ' -f1)
        b=$(git -C "$REPO" show "HEAD:deploy/public/$f" 2>/dev/null | sha256sum | cut -d' ' -f1)
        printf '%s\t%s\n' "$( [ "$a" = "$b" ] && echo same || echo differs )" "$f"
      done; } > "$RUN/drift.tsv"
    log "   drift: $(grep -v '^#' "$RUN/drift.tsv" | tr '\t' ' ' | paste -sd',' )"
  else
    rm -f "$RUN/deploy.tar.gz"; row_bad deploy "tar of the compose file and Caddyfile failed"
  fi

  # ---------- the Caddy image ----------
  ph "cd $PH_DIR && docker inspect --format '{{.Name}}	{{.Config.Image}}	{{.Image}}	{{.Created}}' \$(docker compose ps -q caddy)" \
    > "$RUN/images.tsv" 2>>"$RUN/run.log" && [ -s "$RUN/images.tsv" ] || row_bad images "docker inspect of the caddy container failed"

  # ---------- the television: this box builds and pushes it, so only what it could not republish is taken ----------
  L=$(mktemp); M=$(mktemp)
  if ph "cd $PH_DIR/site && find . -type f -printf '%P\n' | sort" > "$L"; then
    while IFS= read -r f; do
      case "$f" in
        index.html|assets/*) [ -e "$TSA/public/dist/$f" ] || echo "$f" >> "$M" ;;
        *) [ -e "$TSA/public/public/$f" ] || [ -e "$TSA/public/dist/$f" ] || echo "$f" >> "$M" ;;
      esac
    done < "$L"
    total=$(wc -l < "$L"); miss=$(wc -l < "$M")
    { printf 'files\t%s\nmissing_here\t%s\n' "$total" "$miss"; sed 's/^/missing\t/' "$M"; } > "$RUN/site.tsv"
    if [ "$miss" -gt 0 ]; then
      if tr '\n' '\0' < "$M" | ph "cd $PH_DIR/site && tar -cz --null -T -" > "$RUN/site-missing.tar.gz" \
         && gunzip -t "$RUN/site-missing.tar.gz" 2>/dev/null; then
        log "   site: $total files, $miss not on this box, taken ($(du -h "$RUN/site-missing.tar.gz" | cut -f1))"
      else rm -f "$RUN/site-missing.tar.gz"; row_bad site "tar of the $miss site files this box lacks failed"; fi
    else
      log "   site: $total files, every one republishable from $TSA: none taken"
    fi
  else row_bad site "list of $PH_DIR/site failed"; fi
  rm -f "$L" "$M"
else
  row_bad droplet "droplet not reachable as PUBLIC_SSH: none of its rows are in this run"
fi

# ---------- the studio on this box: what git and the droplet do not hold ----------
log "== studio ($TSA)"
S=$RUN/studio; mkdir -p "$S"
PREV=$(ls -1d "$STAGE"/runs/*/studio/art 2>/dev/null | grep -v "^$RUN/" | sort | tail -1)
# art/: every plate (art.png, meta.json), experiments/ and the news and schedule state; unchanged files are hard
# links into the previous run, so a night costs only the new plates
if rsync -a ${PREV:+--link-dest="$PREV"} "$TSA/art/" "$S/art/" 2>>"$RUN/run.log"; then
  ( cd "$S/art" && find . -type f | sort ) > "$S/art.files"
  plates=$(find "$S/art" -mindepth 2 -maxdepth 2 -name meta.json | wc -l)
  printf 'files\t%s\nplates\t%s\n' "$(wc -l < "$S/art.files")" "$plates" > "$S/art.tsv"
  log "   studio/art: $plates plates, $(wc -l < "$S/art.files") files, $(du -sh "$TSA/art" | cut -f1)${PREV:+, unchanged files linked to $(basename "$(dirname "$(dirname "$PREV")")")}"
else row_bad studio/art "rsync of $TSA/art failed"; fi
# the work not in git: the uncommitted diff against HEAD and the untracked files (ignored and *.log files aside)
if git -C "$TSA" diff --binary HEAD > "$S/repo.patch" 2>>"$RUN/run.log"; then
  git -C "$TSA" rev-parse HEAD > "$S/repo.head"
  ( cd "$TSA" && git ls-files -o --exclude-standard -z | grep -zv '\.log$' | tar -cz --null -T - ) > "$S/untracked.tar.gz" 2>>"$RUN/run.log"
  log "   studio/repo: HEAD $(cut -c1-7 "$S/repo.head"), $(git -C "$TSA" diff --name-only HEAD | wc -l) files changed ($(wc -c < "$S/repo.patch") bytes), $(tar -tzf "$S/untracked.tar.gz" | grep -vc '/$') untracked"
else row_bad studio/repo "git diff in $TSA failed"; fi
# the setup: units, ssh config (no key), the droplet address, the Windows side WSL needs, the venv's exact packages
X=$(mktemp -d)
mkdir -p "$X/systemd" "$X/ssh" "$X/windows" "$X/deploy-public"
cp ~/.config/systemd/user/tuna-starlink.service ~/.config/systemd/user/planethack-backup.* "$X/systemd/" 2>/dev/null
cp ~/.ssh/config "$X/ssh/config" 2>/dev/null
cp "$ENV_FILE" "$X/deploy-public/.env" 2>/dev/null
WIN=/mnt/c/Windows/System32                     # by full path: a systemd unit's PATH has no Windows folders
WINHOME=$(wslpath "$("$WIN/cmd.exe" /c 'echo %USERPROFILE%' 2>/dev/null | tr -d '\r')" 2>/dev/null)
[ -n "$WINHOME" ] && cp "$WINHOME/.wslconfig" "$X/windows/.wslconfig" 2>/dev/null
FW='Get-NetFirewallRule -Direction Inbound -Enabled True | Where-Object { $_.DisplayName -match "WSL" } | ForEach-Object { $p = $_ | Get-NetFirewallPortFilter; "{0}`t{1}`t{2}`t{3}" -f $_.DisplayName, $_.Action, $p.Protocol, $p.LocalPort }'
"$WIN/WindowsPowerShell/v1.0/powershell.exe" -NoProfile -Command "$FW" 2>/dev/null | tr -d '\r' > "$X/windows/firewall.tsv"
KEEP='WSL keep-alive (Ubuntu)'                   # the task wsl-keepalive.ps1 registers; without it WSL stops with its last window
"$WIN/WindowsPowerShell/v1.0/powershell.exe" -NoProfile -Command "Export-ScheduledTask -TaskName '$KEEP'" 2>/dev/null | tr -d '\r' > "$X/windows/wsl-keepalive.xml"
"$TSA/backend/.venv/bin/python" -m pip freeze > "$X/pip-freeze.txt" 2>/dev/null
{ printf 'linger\t%s\n' "$(loginctl show-user "$USER" -p Linger --value 2>/dev/null)"
  printf 'unit\t%s\t%s\n' tuna-starlink.service "$(systemctl --user is-enabled tuna-starlink.service 2>/dev/null)"
  printf 'unit\t%s\t%s\n' planethack-backup.timer "$(systemctl --user is-enabled planethack-backup.timer 2>/dev/null)"
  printf 'task\t%s\t%s\n' "$KEEP" "$("$WIN/WindowsPowerShell/v1.0/powershell.exe" -NoProfile -Command "(Get-ScheduledTask -TaskName '$KEEP').State" 2>/dev/null | tr -d '\r')"
  printf 'python\t%s\n' "$("$TSA/backend/.venv/bin/python" -V 2>&1)"
  printf 'node\t%s\n' "$(node -v 2>/dev/null)"; printf 'pnpm\t%s\n' "$(pnpm -v 2>/dev/null)"
  printf 'os\t%s\n' "$(. /etc/os-release && echo "$PRETTY_NAME")"; } > "$X/state.tsv"
tar -cz -C "$X" . > "$S/setup.tar.gz"
need="systemd/tuna-starlink.service ssh/config deploy-public/.env windows/.wslconfig windows/firewall.tsv windows/wsl-keepalive.xml pip-freeze.txt"
lost=$(for f in $need; do [ -s "$X/$f" ] || echo "$f"; done | paste -sd' ')
rm -rf "$X"
[ -z "$lost" ] && log "   studio/setup: $(tar -tzf "$S/setup.tar.gz" | grep -vc '/$') files" || row_bad studio/setup "not taken: $lost"

# ---------- the secrets: piped into gpg on this box, never written in plaintext ----------
log "== secrets"
# the xAI key and X tokens, and the private key ssh uses for the droplet (its IdentityFile in ~/.ssh/config)
SECRETS="$TSA/backend/.env.local $(ssh -G "$PH" 2>/dev/null </dev/null | awk '$1=="identityfile" {print $2}' | sed "s#^~#$HOME#" \
  | while read -r k; do [ -f "$k" ] && printf '%s ' "$k"; done)"
if [ "$(echo $SECRETS | wc -w)" -lt 2 ] || [ ! -f "$TSA/backend/.env.local" ]; then
  sec_bad secrets "backend/.env.local or the droplet's SSH key (ssh -G IdentityFile) not found: no secret is in this run"
elif [ -z "$RECIPIENT" ]; then
  sec_bad secrets "no recipient in $RCPT_FILE (docs/BACKUP.md, \"The secrets copy\"): no secret is in this run"
elif ! gpg --batch --list-keys "$RECIPIENT" >/dev/null 2>&1; then
  sec_bad secrets "recipient $RECIPIENT is not in this box's gpg keyring"
else
  mkdir -p "$RUN/secrets"
  if tar -cz -P $SECRETS | gpg --batch --yes --quiet --trust-model always --encrypt --recipient "$RECIPIENT" \
       --output "$RUN/secrets/studio.tar.gz.gpg" && [ -s "$RUN/secrets/studio.tar.gz.gpg" ]; then
    printf 'studio.tar.gz.gpg\t%s\t%s\n' "$RECIPIENT" "$(echo $SECRETS | wc -w) files" > "$RUN/secrets/index.tsv"
    log "   secrets/studio.tar.gz.gpg: $(echo $SECRETS | wc -w) files"
  else rm -f "$RUN/secrets/studio.tar.gz.gpg"; sec_bad secrets/studio "tar or gpg failed"; fi
fi

[ -d "$TSA/.git" ] && printf '%s\t%s\tdirty %s\n' "$(basename "$TSA")" "$(git -C "$TSA" rev-parse HEAD)" \
  "$(git -C "$TSA" status --porcelain | wc -l)" > "$RUN/repos.txt"

# ---------- status, manifest, local prune ----------
RC=0; [ $SEC_FAIL = 1 ] && RC=7; [ $ROW_FAIL = 1 ] && RC=6
{ printf 'rc\t%s\n' "$RC"; for m in "${MISSING[@]}"; do printf 'missing\t%s\n' "$m"; done; } > "$RUN/STATUS"
( cd "$RUN" && find . -type f ! -name MANIFEST.sha256 ! -name run.log -print0 | sort -z | xargs -0 sha256sum > MANIFEST.sha256 )
log "== manifest: $(wc -l < "$RUN/MANIFEST.sha256") files, $(du -sh "$RUN" | cut -f1); status $RC${MISSING:+, missing: ${MISSING[*]}}"
python3 -I "$HERE/backup_prune.py" "$STAGE/runs" --daily "$KEEP_DAILY" --weekly "$KEEP_WEEKLY" --apply | tee -a "$RUN/run.log"
log "done: $RUN"
exit $RC
