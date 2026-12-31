from datetime import datetime, timedelta, timezone

from sg_transit.eta_calibration import chains_from_associations, lead_bin, score_chains, summarize
from sg_transit.eta_matching import Entry

T0 = datetime(2026, 10, 7, 10, 0, tzinfo=timezone(timedelta(hours=8)))


def entry(name, received_s, eta_s):
    return Entry(name, "11111", "61", "A", "B", "1", T0 + timedelta(seconds=received_s),
                 T0 + timedelta(seconds=eta_s), 1.3, 103.8, "NextBus")


def result(edges):
    return {"accepted": [{"kind": "temporal", "source": a, "target": b} for a, b in edges]}


def test_chain_follows_edges_and_ignores_cross_stop():
    res = result([("a", "b"), ("b", "c")])
    res["accepted"].append({"kind": "cross_stop", "source": "x", "target": "a"})
    assert chains_from_associations(res) == [["a", "b", "c"]]


def test_errors_are_scored_against_the_last_near_forecast():
    entries = {"a": entry("a", 0, 600), "b": entry("b", 60, 640), "c": entry("c", 540, 660)}
    rows, counts = score_chains(entries, [["a", "b", "c"]])
    assert counts["scored_chains"] == 1
    assert [r["error_s"] for r in rows] == [-60, -20]  # proxy is c.eta = +660 s
    assert [r["lead_s"] for r in rows] == [600, 580]


def test_far_last_forecast_and_short_chains_are_censored_not_imputed():
    entries = {"a": entry("a", 0, 900), "b": entry("b", 60, 900), "c": entry("c", 120, 900)}
    rows, counts = score_chains(entries, [["a", "b", "c"], ["a", "b"]])
    assert rows == []
    assert counts["censored_last_forecast_not_near"] == 1 and counts["too_short"] == 1


def test_negative_lead_is_skipped():
    entries = {"a": entry("a", 100, 50), "b": entry("b", 160, 200), "c": entry("c", 190, 210)}
    rows, _ = score_chains(entries, [["a", "b", "c"]])
    assert len(rows) == 1


def test_summary_bins_and_shares():
    rows = [{"chain": "k", "lead_s": 90, "error_s": e} for e in (-30, 30, 200)]
    table = summarize(rows, bootstrap=20)
    first = table[0]
    assert first["rows"] == 3 and lead_bin(90) == (0, 2)
    assert first["within_60s"] == 2 / 3 and first["late_over_180s"] == 1 / 3
    assert table[1]["rows"] == 0
