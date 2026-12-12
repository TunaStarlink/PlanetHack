"""pytest deploy/backup/test_backup_prune.py: the retention rule backup-run.sh and pull-runs.sh rely on."""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import backup_prune as bp  # noqa: E402


def days(n, start=dt.datetime(2026, 11, 12, 8, 30)):
    return [(start - dt.timedelta(days=i)).strftime("%Y-%m-%dT%H%MZ") for i in range(n)]


def test_keeps_daily_newest():
    names = days(20)
    keep, _ = bp.keep_set(names, daily=14, weekly=0)
    assert keep == set(names[:14])


def test_weekly_keeps_newest_of_each_week():
    names = days(70)                                     # ten weeks of dailies
    keep, _ = bp.keep_set(names, daily=14, weekly=8)
    extra = keep - set(names[:14])
    weeks = {}
    for n in names:
        t = dt.datetime.strptime(n, "%Y-%m-%dT%H%MZ")
        weeks.setdefault(t.isocalendar()[:2], n)          # names are newest first
    assert extra <= set(list(weeks.values())[:8])
    assert len({dt.datetime.strptime(n, "%Y-%m-%dT%H%MZ").isocalendar()[:2] for n in keep}) == 8
    assert len(keep) < 14 + 8


def test_never_touches_unstamped_and_keeps_newest(tmp_path):
    for n in days(5) + ["notes", "2026-11-12T1458Z-after"]:
        (tmp_path / n).mkdir()
    bp.main([str(tmp_path), "--daily", "0", "--weekly", "0", "--apply"])
    left = sorted(os.listdir(tmp_path))
    assert "notes" in left and "2026-11-12T1458Z-after" in left
    assert days(1)[0] in left and len(left) == 3


def test_dry_run_removes_nothing(tmp_path):
    for n in days(20):
        (tmp_path / n).mkdir()
    bp.main([str(tmp_path), "--daily", "3", "--weekly", "0"])
    assert len(os.listdir(tmp_path)) == 20
