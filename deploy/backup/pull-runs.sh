#!/usr/bin/env bash
# The off-box half of the Planet Hack backup: pull every finished run from the Beelink onto the USB backup disk,
# check it there, drill it, prune, and send a Telegram message when anything is wrong. Read-only on the Beelink.
# The plan: docs/BACKUP.md.
#
#   bash deploy/backup/pull-runs.sh            # the nightly (planethack-backup-pull.service)
#   bash deploy/backup/pull-runs.sh --failed   # Telegram: why the nightly failed (planethack-backup-pull-alert.service)
#   bash deploy/backup/pull-runs.sh --test     # one test message
#
# SRC_HOST (user@host of the Beelink) comes from ~/.config/planethack-backup/pull.env, not from git.
# A run is pulled once it has a MANIFEST.sha256 (backup-run.sh writes it last) and the disk does not have it yet:
# rsync -rtH into $DEST/runs/, unchanged files hard-linked to the disk's newest run, then sha256sum -c there and
# restore-drill.sh, which writes DRILL.txt beside it. Then backup_prune.py keeps 14 daily and 8 weekly on the disk.
# Exit 0: all good. 2: no SRC_HOST. 3: the disk is not mounted. 5: a pulled run failed its manifest. 6: the newest
# run's STATUS names a missing row. 7: the newest run has no secrets copy. 8: the newest run is older than STALE_H
# hours. 9: a pulled run failed its drill. 10: the Beelink not reached. Any exit but 0 runs --failed (OnFailure=).
# Telegram needs TOKEN and CHAT_ID in ~/.env. DRY=1 prints the message instead of sending it.
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
CONF=${CONF:-$HOME/.config/planethack-backup/pull.env}
[ -f "$CONF" ] && . "$CONF"
SRC_HOST=${SRC_HOST:-}
SRC_DIR=${SRC_DIR:-planethack-backups/runs}                # relative to its home
DEST=${DEST:-/mnt/e/planethack-backup}
MOUNT=${MOUNT-/mnt/e}
STALE_H=${STALE_H:-26}
LOG=${LOG:-$HOME/.cache/planethack-backup/pull.log}
ENVFILE=${ENVFILE:-$HOME/.env}
UNIT=${UNIT:-planethack-backup-pull.service}
DRY=${DRY:-0}
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=15)
mkdir -p "$(dirname "$LOG")"

tell() {   # never echoes TOKEN
  local msg="[$(hostname)] Planet Hack backup: $1"
  if [ "$DRY" = 1 ]; then printf 'dry: would send to Telegram:\n%s\n' "$msg"; return 0; fi
  ( set -a; . "$ENVFILE" 2>/dev/null; set +a
    [ -n "${TOKEN:-}" ] && [ -n "${CHAT_ID:-}" ] || exit 3
    curl -s -m 10 -X POST "https://api.telegram.org/bot$TOKEN/sendMessage" \
      -d "chat_id=$CHAT_ID" --data-urlencode "text=$msg" 2>/dev/null | grep -q '"ok": *true' )
  case $? in
    0) echo "sent to Telegram" ;;
    3) echo "Telegram not sent: no TOKEN and CHAT_ID in $ENVFILE" >&2; return 3 ;;
    *) echo "Telegram not sent: the send was refused or did not answer" >&2; return 1 ;;
  esac
}
newest() { ls -1 "$1" 2>/dev/null | grep -E '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{4}Z$' | sort -r | while read -r N; do
  [ -f "$1/$N/MANIFEST.sha256" ] && { echo "$N"; break; }; done; }

case "${1:-}" in
  --test) tell "test message from deploy/backup/pull-runs.sh --test. Newest run on the disk: $(newest "$DEST/runs" || true)"; exit $? ;;
  --failed)
    rc=$(systemctl --user show "$UNIT" -p ExecMainStatus --value 2>/dev/null)
    case "$rc" in
      2) why="no SRC_HOST in $CONF" ;;
      3) why="the USB disk ($MOUNT) is not mounted; the runs stay on the Beelink (14 daily, 8 weekly) until it is" ;;
      5) why="a pulled run failed its manifest on the disk" ;;
      6) why="the Beelink's newest run is missing a row (its STATUS)" ;;
      7) why="the Beelink's newest run has no secrets copy (no recipient set, or gpg failed)" ;;
      8) why="the newest run is over $STALE_H h old: planethack-backup.timer on the Beelink did not run, or WSL there was down" ;;
      9) why="a pulled run failed its restore drill (DRILL.txt beside it)" ;;
      10) why="the Beelink ($SRC_HOST) not reached over SSH" ;;
      *) why="the script stopped (exit ${rc:-?})" ;;
    esac
    tell "FAILED, exit ${rc:-?}: $why.
$(tail -n 12 "$LOG" 2>/dev/null)"
    exit $? ;;
  "") ;;
  *) echo "usage: $0 [--failed | --test]" >&2; exit 2 ;;
esac

exec > >(tee -a "$LOG") 2>&1
echo "== pull $(date -u +%Y-%m-%dT%H:%M:%SZ) from ${SRC_HOST:-?}:$SRC_DIR"
[[ "$SRC_HOST" =~ ^[A-Za-z0-9._@:-]+$ ]] || { echo "   no SRC_HOST in $CONF"; exit 2; }
if [ -n "$MOUNT" ] && ! mountpoint -q "$MOUNT"; then echo "   $MOUNT not mounted"; exit 3; fi
mkdir -p "$DEST/runs"
LIST=$("${SSH[@]}" "$SRC_HOST" "cd $SRC_DIR && for d in */; do d=\${d%/}; [ -f \"\$d/MANIFEST.sha256\" ] && echo \"\$d\"; done") \
  || { echo "   $SRC_HOST not reached"; exit 10; }
RC=0
for N in $LIST; do
  [[ $N =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{4}Z$ ]] || continue
  [ -f "$DEST/runs/$N/MANIFEST.sha256" ] && continue
  PREV=$(newest "$DEST/runs")           # unchanged art is linked to the disk's newest run, not sent again
  rsync -rtH ${PREV:+--link-dest="$DEST/runs/$PREV"} -e "${SSH[*]}" "$SRC_HOST:$SRC_DIR/$N/" "$DEST/runs/$N/" \
    || { echo "   rsync of $N failed"; exit 10; }
  ( cd "$DEST/runs/$N" && sha256sum -c --quiet MANIFEST.sha256 ) || { echo "   MANIFEST FAILED on $DEST/runs/$N"; exit 5; }
  if bash "$HERE/restore-drill.sh" "$DEST/runs/$N" >/dev/null; then echo "   pulled $N: manifest OK, drill PASS"
  else
    echo "   pulled $N: manifest OK, drill FAILED:"; grep '^FAIL ' "$DEST/runs/$N/DRILL.txt" | sed 's/^/     /'
    # a run whose own STATUS names a missing row fails its drill on that row: the STATUS check below says so (6)
    [ "$(awk -F'\t' '$1=="rc" {print $2}' "$DEST/runs/$N/STATUS" 2>/dev/null)" = 0 ] && RC=9
  fi
done
python3 -I "$HERE/backup_prune.py" "$DEST/runs" --daily 14 --weekly 8 --apply
N=$(newest "$DEST/runs")
[ -n "$N" ] || { echo "   no run with a manifest on $DEST/runs"; exit 8; }
age_h=$(( ($(date +%s) - $(date -u -d "${N:0:10} ${N:11:2}:${N:13:2}" +%s)) / 3600 ))
st=$(awk -F'\t' '$1=="rc" {print $2}' "$DEST/runs/$N/STATUS" 2>/dev/null)
echo "   newest $N, ${age_h} h old, status ${st:-?}$(awk -F'\t' '$1=="missing" {printf ", missing %s", $2}' "$DEST/runs/$N/STATUS" 2>/dev/null)"
[ "$RC" = 0 ] || exit "$RC"
[ "$age_h" -lt "$STALE_H" ] || exit 8
case "${st:-}" in 0) ;; 7) exit 7 ;; *) exit 6 ;; esac
echo "   ok"
