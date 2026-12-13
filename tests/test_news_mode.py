"""tools/news_mode.py：build-news 的全量／增量／跳過判定（2026-12-13）。"""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import news_mode as nm  # noqa: E402

TP = timezone(timedelta(hours=8))


def at(s):
    return datetime.fromisoformat(s).replace(tzinfo=TP)


def test_late_backup_next_day_noon_skips_when_worker_fresh():
    # 實例：12-12 21:37 的 cron 延到 12-13 13:20 才跑，Worker 13:07 已更新
    assert nm.decide("schedule", "", at("2026-12-13T13:20:00"), "2026-12-13T13:08:55+08:00") == "skip"


def test_on_time_backup_skips_when_worker_fresh():
    assert nm.decide("schedule", "", at("2026-12-13T21:40:00"), "2026-12-13T21:09:00+08:00") == "skip"


def test_backup_runs_full_when_worker_stale():
    assert nm.decide("schedule", "", at("2026-12-13T21:40:00"), "2026-12-13T15:09:00+08:00") == "full"


def test_backup_full_at_3h_boundary():
    assert nm.decide("schedule", "", at("2026-12-13T21:40:00"), "2026-12-13T18:40:00+08:00") == "skip"
    assert nm.decide("schedule", "", at("2026-12-13T21:40:01"), "2026-12-13T18:40:00+08:00") == "full"


def test_backup_full_when_unreadable_or_future():
    now = at("2026-12-13T21:40:00")
    for g in (None, "", "garbage", "2026-12-14T09:00:00+08:00"):
        assert nm.decide("schedule", "", now, g) == "full", g


def test_backup_handles_z_and_naive():
    now = at("2026-12-13T21:40:00")
    assert nm.decide("schedule", "", now, "2026-12-13T13:00:00Z") == "skip"
    assert nm.decide("schedule", "", now, "2026-12-13T21:00:00") == "skip"


def test_worker_2207_dispatch_is_full():
    assert nm.decide("workflow_dispatch", "", at("2026-12-13T22:07:30"), "2026-12-13T21:09:00+08:00") == "full"
    assert nm.decide("workflow_dispatch", "", at("2026-12-13T23:15:00"), None) == "full"


def test_daytime_dispatch_is_incremental():
    for h in ("06:07", "13:07", "21:07"):
        assert nm.decide("workflow_dispatch", "false", at(f"2026-12-13T{h}:30"), None) == "incr", h


def test_manual_full_input():
    assert nm.decide("workflow_dispatch", "true", at("2026-12-13T10:00:00"), None) == "full"
    assert nm.decide("workflow_dispatch", "TRUE", at("2026-12-13T10:00:00"), None) == "full"


def test_utc_now_converted_to_taipei():
    now = datetime(2026, 12, 13, 14, 7, tzinfo=timezone.utc)   # 台北 22:07
    assert nm.decide("workflow_dispatch", "", now, None) == "full"


def test_cli(tmp_path):
    f = tmp_path / "news.json"
    f.write_text(json.dumps({"generated_at": "2026-12-13T13:08:55+08:00"}), encoding="utf-8")
    env = dict(os.environ, EVENT="schedule", FULL="", NOW="2026-12-13T13:20:00+08:00")
    p = subprocess.run([sys.executable, str(ROOT / "tools/news_mode.py"), str(f)], env=env, capture_output=True, text=True)
    assert p.returncode == 0 and p.stdout.strip() == "skip"
    env["NOW"] = "2026-12-13T20:20:00+08:00"
    p = subprocess.run([sys.executable, str(ROOT / "tools/news_mode.py"), str(tmp_path / "missing.json")], env=env, capture_output=True, text=True)
    assert p.returncode == 0 and p.stdout.strip() == "full"


def test_workflow_wiring():
    wf = (ROOT / ".github/workflows/build-news.yml").read_text(encoding="utf-8")
    assert "python tools/news_mode.py news.json" in wf
    assert "EVENT: ${{ github.event_name }}" in wf
    assert "skip)" in wf and "exit 0" in wf
    assert "- cron: '37 13 * * *'" in wf


def test_overnight_late_cron_skips_after_worker_evening():
    # 8 小時延遲：21:37 → 隔日 05:37，Worker 前晚 22:07 已寫好 → 不可覆蓋
    assert nm.decide("schedule", "", at("2026-12-14T05:37:00"), "2026-12-13T22:12:00+08:00") == "skip"
    assert nm.decide("schedule", "", at("2026-12-14T01:30:00"), "2026-12-13T21:10:00+08:00") == "skip"


def test_overnight_late_cron_runs_when_worker_missed_evening():
    assert nm.decide("schedule", "", at("2026-12-14T05:37:00"), "2026-12-13T16:07:00+08:00") == "full"


def test_morning_after_worker_restarts_uses_freshness_rule():
    assert nm.decide("schedule", "", at("2026-12-14T07:30:00"), "2026-12-13T22:12:00+08:00") == "full"
    assert nm.decide("schedule", "", at("2026-12-14T07:30:00"), "2026-12-14T07:08:00+08:00") == "skip"


def test_cli_naive_now_is_taipei(tmp_path):
    f = tmp_path / "news.json"
    f.write_text(json.dumps({"generated_at": "2026-12-13T13:08:55+08:00"}), encoding="utf-8")
    env = dict(os.environ, EVENT="schedule", FULL="", NOW="2026-12-13T13:20:00")
    p = subprocess.run([sys.executable, str(ROOT / "tools/news_mode.py"), str(f)], env=env, capture_output=True, text=True)
    assert p.stdout.strip() == "skip"
