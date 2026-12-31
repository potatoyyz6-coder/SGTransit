"""Forecast-error statistics from recorded LTA ETA chains.

There is no ground-truth arrival in the recordings. A chain of temporally
associated entries at one stop (see ``eta_matching``) ends when the vehicle stops
appearing. If the last forecast of a chain was already close (<= ``arrival_window``
seconds ahead), that last forecast is used as a PROXY for the realized arrival.
Earlier forecasts of the same chain are scored against it. Positive error means the
forecast was later than the proxy.

The proxy is itself a forecast and chains are inferred, so results describe forecast
self-consistency, not verified accuracy. Chains whose last forecast is far ahead are
censored (matching break or end of recording) and are excluded, not imputed.
"""
from __future__ import annotations

import math
import random
from collections import defaultdict

LEAD_BINS = ((0, 2), (2, 5), (5, 10), (10, 20), (20, math.inf))


def chains_from_associations(result):
    """Return lists of entry ids following accepted temporal edges only."""
    successor, has_predecessor = {}, set()
    for edge in result["accepted"]:
        if edge["kind"] != "temporal":
            continue
        successor[edge["source"]] = edge["target"]
        has_predecessor.add(edge["target"])
    chains = []
    for start in successor:
        if start in has_predecessor:
            continue
        chain, current = [start], start
        while current in successor:
            current = successor[current]
            chain.append(current)
        chains.append(chain)
    return chains


def score_chains(entries, chains, *, arrival_window=120.0, min_length=3):
    """Score chains. Returns (rows, counts); each row is one earlier forecast."""
    rows, counts = [], defaultdict(int)
    for chain in chains:
        counts["chains"] += 1
        if len(chain) < min_length:
            counts["too_short"] += 1
            continue
        last = entries[chain[-1]]
        lead_last = (last.eta - last.received).total_seconds()
        if not 0 <= lead_last <= arrival_window:
            counts["censored_last_forecast_not_near"] += 1
            continue
        counts["scored_chains"] += 1
        proxy = last.eta
        for key in chain[:-1]:
            entry = entries[key]
            lead = (entry.eta - entry.received).total_seconds()
            if lead < 0:
                continue
            rows.append({"chain": chain[0], "stop": entry.stop, "service": entry.service,
                         "received": entry.received, "lead_s": lead,
                         "error_s": (entry.eta - proxy).total_seconds(),
                         "proxy": proxy})
    return rows, dict(counts)


def lead_bin(lead_seconds):
    minutes = lead_seconds / 60
    for low, high in LEAD_BINS:
        if low <= minutes < high:
            return (low, high)
    return None


def _quantile(sorted_values, q):
    return sorted_values[max(0, math.ceil(len(sorted_values) * q) - 1)]


def summarize(rows, *, bootstrap=1000, seed=20261231):
    """Per-lead-bin error statistics with a chain-level bootstrap interval for MAE.

    Rows from one chain are correlated, so resampling is by chain.
    """
    by_bin = defaultdict(list)
    for row in rows:
        b = lead_bin(row["lead_s"])
        if b:
            by_bin[b].append(row)
    out = []
    for b in LEAD_BINS:
        group = by_bin.get(b, [])
        if not group:
            out.append({"lead_min": list(b), "rows": 0, "chains": 0})
            continue
        errors = sorted(r["error_s"] for r in group)
        absolute = sorted(abs(e) for e in errors)
        by_chain = defaultdict(list)
        for r in group:
            by_chain[r["chain"]].append(abs(r["error_s"]))
        keys, rng = sorted(by_chain), random.Random(seed)
        maes = []
        for _ in range(bootstrap):
            sample = [v for k in (rng.choice(keys) for _ in keys) for v in by_chain[k]]
            maes.append(sum(sample) / len(sample))
        maes.sort()
        n = len(errors)
        out.append({
            "lead_min": [b[0], None if math.isinf(b[1]) else b[1]],
            "rows": n, "chains": len(keys),
            "bias_s": sum(errors) / n, "median_error_s": _quantile(errors, .5),
            "mae_s": sum(absolute) / n, "p90_abs_s": _quantile(absolute, .9),
            "p95_abs_s": _quantile(absolute, .95),
            "mae_ci95_s": [_quantile(maes, .025), _quantile(maes, .975)],
            "within_60s": sum(a <= 60 for a in absolute) / n,
            "within_180s": sum(a <= 180 for a in absolute) / n,
            "late_over_180s": sum(e > 180 for e in errors) / n,
            "early_over_180s": sum(e < -180 for e in errors) / n,
        })
    return out
