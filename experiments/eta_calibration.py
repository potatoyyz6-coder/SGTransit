"""Offline calibration check of recorded LTA ETA data against model assumptions.

Reads git-ignored raw recordings in data/recorded/raw (no API calls) and writes a
summary report. Three comparisons, all against a PROXY for realized arrival (the last
near-term forecast of an inferred vehicle chain; see sg_transit.eta_calibration):

1. forecast error by lead time (how far ahead the ETA was made);
2. observed ride time between two stops vs the model's 20 km/h distance estimate;
3. observed headway vs the uniform 15 min headway the model assumes.

Raw rows stay in data/recorded; only aggregates are written under results/.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import statistics

from data.real.build_subset import estimated_ride_minutes, load_rows, select_pattern
from experiments.match_eta_pilot import PATTERNS, directed_pairs
from sg_transit.eta_calibration import chains_from_associations, score_chains, summarize
from sg_transit.eta_matching import build_associations

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/recorded/raw"
DATASETS = {
    "2026-10-04 14:30 (11 stops)": ["eta_pilot_20261004_1430.jsonl", "eta_pilot_20261004_1430_walk.jsonl"],
    "2026-10-07 10:00 (8 stops)": ["eta_pilot_20261007_1000.jsonl"],
}
ASSUMED_HEADWAY_MIN = 15.0  # data/real/derived/pei_hwa_offline_20261001.json uniform_headway_minutes


def load(files):
    snapshots, hashes = [], {}
    for name in files:
        raw = (RAW / name).read_bytes()
        hashes[name] = hashlib.sha256(raw).hexdigest()
        for number, line in enumerate(raw.decode("utf-8").splitlines(), 1):
            row = json.loads(line)
            if row["type"] == "observation":
                snapshots.append((f"{name}:{number}", row))
    return snapshots, hashes


def model_ride_minutes(routes, service, direction, up, down):
    pattern = select_pattern(routes, service, direction, up, down)
    return sum(estimated_ride_minutes(pattern))


def analyse(files, routes, pairs):
    snapshots, hashes = load(files)
    result = build_associations(snapshots, pairs)
    entries = result["entries"]
    chains = chains_from_associations(result)
    rows, counts = score_chains(entries, chains)
    chain_of = {key: chain[0] for chain in chains for key in chain}
    proxy = {r["chain"]: r["proxy"] for r in rows}
    scored_chain_last = {}
    for chain in chains:
        last = entries[chain[-1]]
        if chain[0] in proxy:
            scored_chain_last[chain[0]] = last
    # 2. ride times between stops, same vehicle linked by accepted cross-stop edges
    directions = {(s, d): (s, d) for s, d, _ in PATTERNS}
    ride = {}
    for edge in result["accepted"]:
        if edge["kind"] != "cross_stop":
            continue
        a, b = entries[edge["source"]], entries[edge["target"]]
        ca, cb = chain_of.get(a.id), chain_of.get(b.id)
        if ca in proxy and cb in proxy and a.stop != b.stop:
            ride[(a.service, a.stop, b.stop, ca, cb)] = (proxy[cb] - proxy[ca]).total_seconds() / 60
    ride_rows = []
    for (service, up, down, _, _), observed in ride.items():
        direction = next((d for s, d, stops in PATTERNS if s == service and up in stops and down in stops), None)
        if direction is None:
            continue
        try:
            model = model_ride_minutes(routes, service, direction, up, down)
        except ValueError:
            continue
        ride_rows.append({"service": service, "from": up, "to": down, "observed_min": observed, "model_min": model})
    # 2b. same-instant LTA forecast gap between two stops for one linked vehicle (a prediction, not an observation)
    predicted = defaultdict(dict)
    for edge in result["accepted"]:
        if edge["kind"] == "cross_stop":
            a, b = entries[edge["source"]], entries[edge["target"]]
            predicted[(a.service, a.stop, b.stop)][chain_of.get(a.id, a.id)] = (b.eta - a.eta).total_seconds() / 60
    predicted_rows = []
    for (service, up, down), per_chain in predicted.items():
        direction = next((d for s, d, stops in PATTERNS if s == service and up in stops and down in stops), None)
        if direction is None:
            continue
        try:
            model = model_ride_minutes(routes, service, direction, up, down)
        except ValueError:
            continue
        predicted_rows.append(dict(service=service, up=up, down=down, values=list(per_chain.values()), model=model))
    sensitivity = {}
    for window in (60.0, 120.0, 300.0):
        rows_w, counts_w = score_chains(entries, chains, arrival_window=window)
        sensitivity[window] = dict(counts=counts_w, by_lead=summarize(rows_w, bootstrap=200))
    # 3. observed headways from deduplicated proxy arrival times
    arrivals = defaultdict(list)
    for chain_id, last in scored_chain_last.items():
        arrivals[(last.stop, last.service, last.origin, last.destination, last.visit)].append(last.eta)
    headways = defaultdict(list)
    for key, times in arrivals.items():
        times.sort()
        kept = [times[0]]
        for t in times[1:]:
            if (t - kept[-1]).total_seconds() > 60:  # merge chain fragments of one bus
                kept.append(t)
        for earlier, later in zip(kept, kept[1:]):
            gap = (later - earlier).total_seconds() / 60
            if gap <= 60:  # longer gaps are mostly capture/matching holes, not headways
                headways[key[:2]].append(gap)
    return dict(predicted_rows=predicted_rows, sensitivity=sensitivity, hashes=hashes, counts=counts, entries=len(entries), rows=rows, ride_rows=ride_rows,
                headways=headways, accepted=len(result["accepted"]))


def fmt(value, digits=1):
    return "unknown" if value is None else f"{value:.{digits}f}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "results/eta_calibration_20261231")
    args = parser.parse_args()
    topology = ROOT / "data/real/raw/BusRoutes.csv"
    routes, pairs = load_rows(topology), directed_pairs(topology)
    summary, lines = {}, []
    lines += ["# ETA forecast calibration against recorded data (local run)", "",
              "This project is an independent research project and is not affiliated with,",
              "endorsed by, or sponsored by the Land Transport Authority of Singapore,",
              "Google, or Citymapper.", "", "## Scope and method", "",
              "- Offline only: reads git-ignored `data/recorded/raw` LTA BusArrival v3 recordings; zero API calls.",
              "- **No ground-truth arrival exists in these recordings.** Entries of one monitored vehicle are",
              "  chained with the repository's conservative temporal matcher (`sg_transit.eta_matching`, heuristic",
              "  gates, identity unverified). The last forecast of a chain, if made <=120 s ahead, is used as a",
              "  *proxy* for the realized arrival. Earlier forecasts are scored against it.",
              "- Chains whose last forecast is farther ahead are censored (matching break, end of capture)",
              "  and excluded, not imputed. Only monitored (GPS) entries can be chained; unmonitored are not scored.",
              "- Error = forecast minus proxy, seconds; positive = forecast later than realized proxy.",
              "- Rows of one chain are correlated; confidence intervals resample whole chains (1000 draws, seed 20261231).",
              "- Chain counts are not independent buses or trips. Two capture days only; no weekend, no peak/off-peak split.", ""]
    all_rows = []
    for label, files in DATASETS.items():
        res = analyse(files, routes, pairs)
        all_rows += res["rows"]
        table = summarize(res["rows"])
        summary[label] = dict(files=res["hashes"], counts=res["counts"], entries=res["entries"],
                              by_lead=table, ride_pairs=len(res["ride_rows"]))
        lines += [f"## {label}", "",
                  f"Files (sha256): " + "; ".join(f"`{n}` {h[:12]}" for n, h in res["hashes"].items()), "",
                  f"Chains: {res['counts'].get('chains', 0)} inferred; scored {res['counts'].get('scored_chains', 0)}; "
                  f"censored (last forecast not near) {res['counts'].get('censored_last_forecast_not_near', 0)}; "
                  f"too short {res['counts'].get('too_short', 0)}.", "",
                  "### Forecast error by lead time", "",
                  "| Lead (min) | Rows | Chains | Bias (s) | MAE (s) | MAE 95% CI | P90 abs (s) | within 60 s | within 180 s | late >180 s |",
                  "| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |"]
        for r in table:
            lo, hi = r["lead_min"]
            name = f"{lo}-{hi}" if hi else f">={lo}"
            if not r["rows"]:
                lines.append(f"| {name} | 0 | 0 | unknown | unknown | unknown | unknown | unknown | unknown | unknown |")
                continue
            lines.append(f"| {name} | {r['rows']} | {r['chains']} | {r['bias_s']:+.0f} | {r['mae_s']:.0f} | "
                         f"{r['mae_ci95_s'][0]:.0f}-{r['mae_ci95_s'][1]:.0f} | {r['p90_abs_s']:.0f} | "
                         f"{r['within_60s']:.0%} | {r['within_180s']:.0%} | {r['late_over_180s']:.1%} |")
        # ride time
        by_pair = defaultdict(list)
        for r in res["ride_rows"]:
            by_pair[(r["service"], r["from"], r["to"])].append(r)
        lines += ["", "### Observed ride time vs model (20 km/h distance estimate)", ""]
        if by_pair:
            lines += ["| Service | From -> To | Linked pairs | Observed median (min) | Observed IQR | Model (min) | Model - observed (min) |",
                      "| --- | --- | ---: | ---: | --- | ---: | ---: |"]
            ratios = []
            for (service, up, down), group in sorted(by_pair.items()):
                obs = sorted(g["observed_min"] for g in group)
                med = statistics.median(obs)
                q = statistics.quantiles(obs, n=4) if len(obs) >= 4 else [obs[0], med, obs[-1]]
                model = group[0]["model_min"]
                ratios.append(med / model if model else None)
                lines.append(f"| {service} | {up} -> {down} | {len(obs)} | {med:.1f} | {q[0]:.1f}-{q[2]:.1f} | "
                             f"{model:.1f} | {model - med:+.1f} |")
            summary[label]["ride"] = [dict(service=s, up=u, down=d, n=len(g),
                                           observed_median=statistics.median(x["observed_min"] for x in g),
                                           model=g[0]["model_min"]) for (s, u, d), g in sorted(by_pair.items())]
        else:
            lines.append("No vehicle was linked across two stops by both matcher and proxy criteria: unknown.")
        lines += ["", "### LTA-predicted ride time (same-instant forecasts of one linked vehicle) vs model", "",
                  "A forecast gap between two stops, NOT an observed ride. Units are inferred chains, or single entries when no chain was formed, so counts overstate distinct buses.", ""]
        if res["predicted_rows"]:
            lines += ["| Service | From -> To | Linked units | LTA-predicted median (min) | IQR | Model (min) | Model - predicted (min) |",
                      "| --- | --- | ---: | ---: | --- | ---: | ---: |"]
            summary[label]["predicted_ride"] = []
            for r in sorted(res["predicted_rows"], key=lambda r: (r["service"], r["up"], r["down"])):
                v = sorted(r["values"]); med = statistics.median(v)
                q = statistics.quantiles(v, n=4) if len(v) >= 4 else [v[0], med, v[-1]]
                lines.append(f"| {r['service']} | {r['up']} -> {r['down']} | {len(v)} | {med:.1f} | {q[0]:.1f}-{q[2]:.1f} | "
                             f"{r['model']:.1f} | {r['model'] - med:+.1f} |")
                summary[label]["predicted_ride"].append(dict(service=r["service"], up=r["up"], down=r["down"], n=len(v),
                                                             median=med, model=r["model"]))
        lines += ["", "### Sensitivity to the arrival-proxy window", "",
                  "| Window (s) | Scored chains | 5-10 min MAE (s) | 10-20 min MAE (s) | 5-10 bias (s) |", "| ---: | ---: | ---: | ---: | ---: |"]
        for w, sres in res["sensitivity"].items():
            t = sres["by_lead"]
            lines.append(f"| {w:.0f} | {sres['counts'].get('scored_chains', 0)} | {fmt(t[2].get('mae_s'), 0)} | "
                         f"{fmt(t[3].get('mae_s'), 0)} | {fmt(t[2].get('bias_s'), 0)} |")
        # headways
        lines += ["", f"### Observed headway vs assumed {ASSUMED_HEADWAY_MIN:.0f} min", ""]
        if res["headways"]:
            lines += ["| Stop | Service | Gaps | Median (min) | Mean (min) | Max (min) |", "| --- | --- | ---: | ---: | ---: | ---: |"]
            for (stop, service), gaps in sorted(res["headways"].items()):
                if len(gaps) >= 3:
                    lines.append(f"| {stop} | {service} | {len(gaps)} | {statistics.median(gaps):.1f} | "
                                 f"{statistics.mean(gaps):.1f} | {max(gaps):.1f} |")
            summary[label]["headway"] = [dict(stop=s, service=v, n=len(g), median=statistics.median(g))
                                         for (s, v), g in sorted(res["headways"].items()) if len(g) >= 3]
        lines.append("")
    pooled = summarize(all_rows)
    summary["pooled_by_lead"] = pooled
    lines += ["## Pooled across both days", "",
              "| Lead (min) | Rows | Chains | Bias (s) | MAE (s) | P90 abs (s) | within 60 s | within 180 s |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for r in pooled:
        lo, hi = r["lead_min"]
        name = f"{lo}-{hi}" if hi else f">={lo}"
        if r["rows"]:
            lines.append(f"| {name} | {r['rows']} | {r['chains']} | {r['bias_s']:+.0f} | {r['mae_s']:.0f} | "
                         f"{r['p90_abs_s']:.0f} | {r['within_60s']:.0%} | {r['within_180s']:.0%} |")
    lines += ["", "## Limits", "",
              "- The proxy is a short-lead forecast, not an observed arrival; errors of the proxy itself (<=120 s lead) are not removed.",
              "- Only monitored vehicles on 8-11 stops of one corridor on two days; do not generalize to the island or to peak/weekend.",
              "- Matching gates are heuristics; identity swaps can hide or inflate errors. Chain counts are not independent trials.",
              "- Ride-time rows use the same proxy at both stops; each carries about the forecast error of both ends.",
              "- Observed headways are lower bounds on service frequency coverage only where chains were not censored; gaps >60 min are dropped.",
              "- This does not calibrate a catch/miss probability: no boarding or alighting outcomes were recorded.", "",
              "Reproduce: `python -m experiments.eta_calibration` (needs local `data/recorded`).", ""]
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "report.md").write_text("\n".join(lines), encoding="utf-8")
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2, default=str) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()


