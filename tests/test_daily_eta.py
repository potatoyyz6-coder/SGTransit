from datetime import date, datetime, timezone

from experiments.daily_eta import SGT, build_plan, run_today
from experiments.scheduled_eta import validate


def at(hour, minute):
    return lambda: datetime(2026, 12, 10, hour, minute, tzinfo=SGT).astimezone(timezone.utc)


def test_plan_is_valid_dated_and_fits_one_hour():
    plan = build_plan(date(2026, 12, 10))
    start, until = validate(plan)
    assert (until - start).total_seconds() < 3600
    assert plan["raw_output"] == "data/recorded/raw/eta_daily_20261210_1730.jsonl"
    assert len(plan["stops"]) == 8


def test_runs_only_near_start_and_only_once(tmp_path, monkeypatch):
    monkeypatch.setenv("LTA_DATAMALL_API_KEY", "x")
    calls = []
    runner = lambda plan, root: calls.append(plan) or {"status": "deadline"}
    assert run_today(root=tmp_path, now=at(21, 0), runner=runner)["status"] == "too_late"
    assert run_today(root=tmp_path, now=at(12, 0), runner=runner)["status"] == "too_early"
    assert run_today(root=tmp_path, now=at(17, 29), runner=runner)["status"] == "deadline"
    raw = tmp_path / calls[0]["raw_output"]
    raw.parent.mkdir(parents=True)
    raw.touch()
    assert run_today(root=tmp_path, now=at(17, 29), runner=runner)["status"] == "already_collected"
    assert len(calls) == 1


def test_missing_key_makes_no_call(tmp_path, monkeypatch):
    monkeypatch.delenv("LTA_DATAMALL_API_KEY", raising=False)
    result = run_today(root=tmp_path, now=at(17, 29), runner=lambda *a, **k: 1 / 0)
    assert result["status"] == "key_missing"
