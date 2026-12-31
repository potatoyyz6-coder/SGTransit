"""Daily Pei Hwa evening ETA window: one dated plan per day, run once by a scheduler.

Collects LTA ETA predictions (not actual arrivals) for 17:30-18:28 Singapore time.
The window ends at 18:28 so one run fits a one-hour scheduler timeout.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, time, timedelta, timezone
import json
import os
from pathlib import Path
import sys

if __package__ in (None, ""):  # allow `python F:\SGTransit\experiments\daily_eta.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.scheduled_eta import ROOT, run_window
from sg_transit.lta import DATAMALL_API_KEY_ENV

SGT = timezone(timedelta(hours=8))
ORIGIN, DESTINATION = "16189", "42171"
STOPS = ["16189", "12061", "12071", "42141", "42071", "11401", "11261", "42171"]
START, UNTIL = time(17, 30), time(18, 28)
DEPARTURES = (time(17, 30), time(17, 45), time(18, 0), time(18, 15))


def build_plan(day: date) -> dict:
    at = lambda clock: datetime.combine(day, clock, SGT).isoformat()
    stem = f"eta_daily_{day:%Y%m%d}_1730"
    return {
        "schema_version": 1,
        "start": at(START), "until": at(UNTIL),
        "departures": [at(t) for t in DEPARTURES],
        "origin": ORIGIN, "destination": DESTINATION, "stops": STOPS,
        "interval_seconds": 60, "max_requests": 480, "start_grace_seconds": 90,
        "raw_output": f"data/recorded/raw/{stem}.jsonl",
        "query_index_output": f"data/recorded/cleaned/{stem}_queries.json",
        "data_kind": "LTA_ETA_predictions_not_actual_arrivals",
        "analysis_rules": [
            "Four virtual departure demands, not independent observed passenger journeys.",
            "Decisions may use only responses already received at the decision time.",
            "Unmatched vehicles, missing data and journeys past capture are unknown.",
            "No automatic retries or additional windows.",
        ],
    }


def run_today(*, root=ROOT, now=lambda: datetime.now(timezone.utc), runner=run_window):
    current = now().astimezone(SGT)
    plan = build_plan(current.date())
    if not os.getenv(DATAMALL_API_KEY_ENV):
        return {"status": "key_missing", "requests": 0}
    if (Path(root) / plan["raw_output"]).exists():
        return {"status": "already_collected", "requests": 0}
    start = datetime.fromisoformat(plan["start"])
    if (current - start).total_seconds() > plan["start_grace_seconds"]:
        return {"status": "too_late", "requests": 0}
    if (start - current).total_seconds() > 600:
        return {"status": "too_early", "requests": 0}
    return runner(plan, root=root)


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        result = run_today()
    except Exception as exc:
        result = {"status": "failed_to_start", "error_type": type(exc).__name__}
    print(json.dumps(result), flush=True)
    ok = {"deadline", "request_budget", "user_stop", "user_stop_before_start", "already_collected"}
    return 0 if result["status"] in ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
