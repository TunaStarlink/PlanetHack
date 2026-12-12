#!/usr/bin/env bash
# The restore drill for one Planet Hack backup run. Touches nothing live:
#
#   bash deploy/backup/restore-drill.sh <run dir>          # writes <run>/DRILL.txt, exit 0 on PASS
#
#   - MANIFEST.sha256 checks
#   - STATUS: a row the run itself named missing fails the drill
#   - deploy.tar.gz unpacks into scratch with every file deploy.files names, docker-compose.yml and Caddyfile
#     among them, and .env holds PUBLIC_HOST alone
#   - site-missing.tar.gz holds every file site.tsv names as not republishable, and unpacks into scratch
set -uo pipefail
RUN=${1:?usage: restore-drill.sh <run dir>}
RUN=$(cd "$RUN" && pwd)
SCRATCH=$(mktemp -d)
trap 'rm -rf "$SCRATCH"' EXIT
REPORT=$SCRATCH/DRILL.txt
FAIL=0
say() { printf '%s\n' "$*" | tee -a "$REPORT"; }
bad() { say "FAIL $*"; FAIL=1; }
say "drill $(basename "$RUN") at $(date -u +%Y-%m-%dT%H:%M:%SZ) on $(hostname)"

if ( cd "$RUN" && sha256sum -c --quiet MANIFEST.sha256 ) >/dev/null 2>&1; then
  say "OK   manifest: $(wc -l < "$RUN/MANIFEST.sha256") files"
else bad "manifest: sha256sum -c failed"; fi

if [ -f "$RUN/STATUS" ]; then
  rc=$(awk -F'\t' '$1=="rc" {print $2}' "$RUN/STATUS")
  if [ "$rc" = 0 ]; then say "OK   status: every row landed"
  else bad "status: the run exited $rc, missing: $(awk -F'\t' '$1=="missing" {print $2}' "$RUN/STATUS" | paste -sd' ')"; fi
else bad "status: no STATUS file"; fi

D=$SCRATCH/deploy; mkdir -p "$D"
if [ -f "$RUN/deploy.tar.gz" ] && tar -xzf "$RUN/deploy.tar.gz" -C "$D" 2>/dev/null; then
  want=$(wc -l < "$RUN/deploy.files"); got=$(find "$D" -type f | wc -l); lost=""
  while IFS= read -r f; do [ -s "$D/$f" ] || lost="$lost $f"; done < <(cat "$RUN/deploy.files"; printf 'docker-compose.yml\nCaddyfile\n')
  if [ "$got" = "$want" ] && [ -z "$lost" ]; then say "OK   deploy.tar.gz: unpacked, $got files ($(paste -sd' ' "$RUN/deploy.files"))"
  else bad "deploy.tar.gz: $got files unpacked, $want taken${lost:+, missing or empty:$lost}"; fi
  if [ -f "$D/.env" ]; then
    k=$(sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p' "$D/.env" | sort -u | paste -sd' ')
    [ "$k" = PUBLIC_HOST ] && say "OK   .env: PUBLIC_HOST only" || bad ".env: holds $k, not PUBLIC_HOST alone"
  fi
else bad "deploy.tar.gz: missing or damaged"; fi

if [ -f "$RUN/site.tsv" ]; then
  total=$(awk -F'\t' '$1=="files" {print $2}' "$RUN/site.tsv")
  miss=$(awk -F'\t' '$1=="missing_here" {print $2}' "$RUN/site.tsv")
  if [ "${miss:-0}" -gt 0 ]; then
    S=$SCRATCH/site; mkdir -p "$S"
    if tar -xzf "$RUN/site-missing.tar.gz" -C "$S" 2>/dev/null; then
      lost=$(awk -F'\t' '$1=="missing" {print $2}' "$RUN/site.tsv" | while IFS= read -r f; do [ -f "$S/$f" ] || echo "$f"; done | wc -l)
      [ "$lost" = 0 ] && say "OK   site-missing.tar.gz: unpacked, all $miss files the build cannot republish (of $total on the droplet)" \
                      || bad "site-missing.tar.gz: $lost of the $miss files site.tsv names are not in it"
    else bad "site-missing.tar.gz: missing or damaged, $miss files not republishable"; fi
  else say "OK   site: all $total files are republishable from the build"; fi
else bad "site: no site.tsv"; fi

[ $FAIL = 0 ] && say "PASS" || say "FAILED"
cp "$REPORT" "$RUN/DRILL.txt"
exit $FAIL
