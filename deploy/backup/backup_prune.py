#!/usr/bin/env python3
"""
backup_prune.py: retention for backup runs, used by backup-run.sh and pull-runs.sh.

    python3 deploy/backup/backup_prune.py <runs-dir> [--daily 14] [--weekly 8] [--apply]

A run is a directory named <YYYY-MM-DD>T<HHMM>Z (the backup-run.sh stamp). It is kept when it is
  - one of the --daily newest runs, or
  - the newest run of its ISO week, for the --weekly most recent weeks that hold a run.
Every other stamped run is removed with --apply and only listed without it. A directory whose name is not a
stamp is never touched, and neither is the newest run, whatever the counts.
"""
import argparse
import datetime as dt
import os
import re
import shutil
import sys

STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2})T(\d{4})Z$")


def stamped(names):
    out = []
    for n in names:
        m = STAMP.match(n)
        if m:
            out.append((dt.datetime.strptime(m[1] + m[2], "%Y-%m-%d%H%M"), n))
    return sorted(out, reverse=True)                      # newest first


def keep_set(names, daily, weekly):
    runs = stamped(names)
    keep = {n for _, n in runs[:max(daily, 1)]}
    weeks = []
    for t, n in runs:
        wk = t.isocalendar()[:2]
        if wk not in [w for w, _ in weeks]:
            weeks.append((wk, n))                         # first seen is the newest of that week
    keep |= {n for _, n in weeks[:weekly]}
    return keep, [n for _, n in runs]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("runs")
    ap.add_argument("--daily", type=int, default=14)
    ap.add_argument("--weekly", type=int, default=8)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    names = [n for n in os.listdir(a.runs) if os.path.isdir(os.path.join(a.runs, n))]
    keep, runs = keep_set(names, a.daily, a.weekly)
    drop = [n for n in runs if n not in keep]
    verb = "removed" if a.apply else "would remove"
    for n in drop:
        if a.apply:
            shutil.rmtree(os.path.join(a.runs, n))
        print(f"   prune {a.runs}: {verb} {n}")
    print(f"   prune {a.runs}: kept {len(keep)} of {len(runs)} (daily {a.daily}, weekly {a.weekly})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
