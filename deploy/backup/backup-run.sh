#!/usr/bin/env bash
# One backup run of the Planet Hack droplet, run on the Beelink that builds and pushes the television. Read-only on
# the droplet: nothing there is written, restarted or rebuilt. The plan and the restore: docs/BACKUP.md.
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
#   STATUS            the run's exit code and each missing row
#   MANIFEST.sha256   written last: sha256 of every file but run.log
#
# Exit 0: every row landed. 2: no deploy/public/.env or no PUBLIC_SSH in it. 4: another run holds the lock.
# 6: a row is missing (STATUS names it); the rows that landed are in the run.
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
TSA=${TSA:-$HOME/tuna-starlink-app}                       # the checkout whose public/ build is pushed
ENV_FILE=${ENV_FILE:-$TSA/deploy/public/.env}
STAGE=${STAGE:-$HOME/planethack-backups}
PH_DIR=/root/planethack
KEEP_DAILY=${KEEP_DAILY:-14}
KEEP_WEEKLY=${KEEP_WEEKLY:-8}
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
ROW_FAIL=0; MISSING=()
log() { printf '%s %s\n' "$(date -u +%H:%M:%SZ)" "$*" | tee -a "$RUN/run.log"; }
row_bad() { ROW_FAIL=1; log "   !! $*"; MISSING+=("$1"); }
ph() { "${SSH[@]}" "$PH" "$@"; }
log "run $STAMP -> $RUN"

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
  row_bad droplet "droplet not reachable as PUBLIC_SSH: no row is in this run"
fi

[ -d "$TSA/.git" ] && printf '%s\t%s\tdirty %s\n' "$(basename "$TSA")" "$(git -C "$TSA" rev-parse HEAD)" \
  "$(git -C "$TSA" status --porcelain | wc -l)" > "$RUN/repos.txt"

# ---------- status, manifest, local prune ----------
RC=0; [ $ROW_FAIL = 1 ] && RC=6
{ printf 'rc\t%s\n' "$RC"; for m in "${MISSING[@]}"; do printf 'missing\t%s\n' "$m"; done; } > "$RUN/STATUS"
( cd "$RUN" && find . -type f ! -name MANIFEST.sha256 ! -name run.log -print0 | sort -z | xargs -0 sha256sum > MANIFEST.sha256 )
log "== manifest: $(wc -l < "$RUN/MANIFEST.sha256") files, $(du -sh "$RUN" | cut -f1); status $RC${MISSING:+, missing: ${MISSING[*]}}"
python3 -I "$HERE/backup_prune.py" "$STAGE/runs" --daily "$KEEP_DAILY" --weekly "$KEEP_WEEKLY" --apply | tee -a "$RUN/run.log"
log "done: $RUN"
exit $RC
