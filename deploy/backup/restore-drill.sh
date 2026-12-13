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
#   - studio/art holds every file art.files names, as many plates as art.tsv, and every meta.json, every art.png of a run that
#     did not fail and the news state read
#   - studio/repo.patch applies to repo.head checked out into scratch (from this checkout, fetched when missing), and
#     untracked.tar.gz is whole
#   - studio/setup.tar.gz unpacks with the units, ssh config, droplet .env, .wslconfig, firewall rules, the WSL
#     keep-alive task (its XML names wsl.exe) and pip freeze
#   - each secrets/*.gpg is encrypted to the recipient in secrets/index.tsv, read from its packets, never decrypted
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

REPO=$(cd "$(dirname "$0")/../.." && pwd)
ST=$RUN/studio
if [ -d "$ST/art" ] && [ -f "$ST/art.files" ]; then
  lost=$(cd "$ST/art" && while IFS= read -r f; do [ -f "$f" ] || echo "$f"; done < ../art.files | wc -l)
  out=$(python3 -I - "$ST/art" <<'EOF'
import json, pathlib, sys
art = pathlib.Path(sys.argv[1]); bad = []; n = 0
for m in sorted(art.glob("*/meta.json")):
    n += 1
    try: meta = json.load(open(m))
    except Exception: bad.append(m.parent.name); continue
    png = m.parent / "art.png"   # a run that failed has no image
    if meta.get("status") != "failed" and (not png.is_file() or png.stat().st_size == 0): bad.append(m.parent.name + "/art.png")
for f in (".news_stream.json", ".news_used.json", ".schedule_counter.json"):
    p = art / f
    try: json.load(open(p))
    except Exception: bad.append(f)
print(n, ",".join(bad) or "-")
EOF
  )
  read -r plates badl <<<"$out"
  want=$(awk -F'\t' '$1=="plates" {print $2}' "$ST/art.tsv")
  if [ "$lost" = 0 ] && [ "$plates" = "$want" ] && [ "$badl" = - ]; then
    say "OK   studio/art: $(wc -l < "$ST/art.files") files all present, $plates plates, every meta.json and art.png and the news state read"
  else bad "studio/art: $lost files missing, $plates plates of $want, unreadable: $badl"; fi
else bad "studio/art: not in this run"; fi

if [ -f "$ST/repo.head" ] && [ -f "$ST/repo.patch" ]; then
  head=$(cat "$ST/repo.head"); W=$SCRATCH/repo; mkdir -p "$W"
  git -C "$REPO" cat-file -e "$head^{commit}" 2>/dev/null || git -C "$REPO" fetch -q origin 2>/dev/null
  if git -C "$REPO" archive "$head" | tar -x -C "$W" 2>/dev/null; then
    if [ ! -s "$ST/repo.patch" ] || (cd "$W" && git apply --check "$ST/repo.patch" 2>/dev/null); then
      n=$(cd "$W" && git apply --numstat "$ST/repo.patch" 2>/dev/null | wc -l)
      gunzip -t "$ST/untracked.tar.gz" 2>/dev/null && u=$(tar -tzf "$ST/untracked.tar.gz" | grep -vc '/$') \
        && say "OK   studio/repo: HEAD ${head:0:7} checked out to scratch, the patch applies ($n files), $u untracked files" \
        || bad "studio/repo: untracked.tar.gz damaged"
    else bad "studio/repo: repo.patch does not apply to ${head:0:7}"; fi
  else bad "studio/repo: commit ${head:0:7} is not in $REPO, even after a fetch"; fi
else bad "studio/repo: not in this run"; fi

if [ -f "$ST/setup.tar.gz" ] && mkdir -p "$SCRATCH/setup" && tar -xzf "$ST/setup.tar.gz" -C "$SCRATCH/setup" 2>/dev/null; then
  lost=$(for f in systemd/tuna-starlink.service ssh/config deploy-public/.env windows/.wslconfig windows/firewall.tsv windows/wsl-keepalive.xml pip-freeze.txt state.tsv; do
    [ -s "$SCRATCH/setup/$f" ] || echo "$f"; done | paste -sd' ')
  [ -s "$SCRATCH/setup/windows/wsl-keepalive.xml" ] && ! grep -q 'wsl\.exe' "$SCRATCH/setup/windows/wsl-keepalive.xml" \
    && lost="$lost windows/wsl-keepalive.xml(no wsl.exe)"
  [ -z "$lost" ] && say "OK   studio/setup.tar.gz: unpacked, $(find "$SCRATCH/setup" -type f | wc -l) files, units, ssh config, droplet .env, .wslconfig, firewall, keep-alive task, pip freeze" \
                 || bad "studio/setup.tar.gz: missing or empty: $lost"
else bad "studio/setup.tar.gz: missing or damaged"; fi

X=$RUN/secrets
if [ -f "$X/index.tsv" ]; then
  while IFS=$'\t' read -r F R ITEMS; do
    [ -s "$X/$F" ] || { bad "secrets/$F: missing"; continue; }
    GOTK=$(gpg --batch --list-packets "$X/$F" 2>&1 | sed -n 's/.*pubkey enc packet:.*keyid \([0-9A-F]*\).*/\1/p' | sort -u || true)
    WANTK=$(gpg --batch --with-colons --list-keys "$R" 2>/dev/null | awk -F: '$1=="sub" || $1=="pub" {print $5}' || true)
    if [ -n "$GOTK" ] && [ -n "$WANTK" ] && grep -qxF -f <(echo "$WANTK") <<<"$GOTK"; then
      say "OK   secrets/$F: encrypted to $R ($ITEMS), read from its packets, not decrypted"
    else bad "secrets/$F: not encrypted to $R (keyid ${GOTK:-none}; is the public key in this keyring?)"; fi
  done < "$X/index.tsv"
else bad "secrets: none in this run"; fi

[ $FAIL = 0 ] && say "PASS" || say "FAILED"
cp "$REPORT" "$RUN/DRILL.txt"
exit $FAIL
