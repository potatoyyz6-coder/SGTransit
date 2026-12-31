# ETA forecast calibration against recorded data (local run)

This project is an independent research project and is not affiliated with,
endorsed by, or sponsored by the Land Transport Authority of Singapore,
Google, or Citymapper.

## Scope and method

- Offline only: reads git-ignored `data/recorded/raw` LTA BusArrival v3 recordings; zero API calls.
- **No ground-truth arrival exists in these recordings.** Entries of one monitored vehicle are
  chained with the repository's conservative temporal matcher (`sg_transit.eta_matching`, heuristic
  gates, identity unverified). The last forecast of a chain, if made <=120 s ahead, is used as a
  *proxy* for the realized arrival. Earlier forecasts are scored against it.
- Chains whose last forecast is farther ahead are censored (matching break, end of capture)
  and excluded, not imputed. Only monitored (GPS) entries can be chained; unmonitored are not scored.
- Error = forecast minus proxy, seconds; positive = forecast later than realized proxy.
- Rows of one chain are correlated; confidence intervals resample whole chains (1000 draws, seed 20261231).
- Chain counts are not independent buses or trips. Two capture days only; no weekend, no peak/off-peak split.

## 2026-10-04 14:30 (11 stops)

Files (sha256): `eta_pilot_20261004_1430.jsonl` 585c2b226d4f; `eta_pilot_20261004_1430_walk.jsonl` 05c4c20879bf

Chains: 870 inferred; scored 86; censored (last forecast not near) 727; too short 57.

### Forecast error by lead time

| Lead (min) | Rows | Chains | Bias (s) | MAE (s) | MAE 95% CI | P90 abs (s) | within 60 s | within 180 s | late >180 s |
| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 0-2 | 118 | 75 | -32 | 36 | 29-44 | 78 | 78% | 100% | 0.0% |
| 2-5 | 256 | 86 | -24 | 41 | 35-48 | 88 | 75% | 99% | 0.0% |
| 5-10 | 417 | 82 | -32 | 58 | 50-66 | 115 | 62% | 98% | 0.0% |
| 10-20 | 644 | 76 | -31 | 74 | 64-86 | 155 | 50% | 96% | 0.6% |
| >=20 | 652 | 50 | -34 | 85 | 67-105 | 178 | 47% | 91% | 1.8% |

### Observed ride time vs model (20 km/h distance estimate)

| Service | From -> To | Linked pairs | Observed median (min) | Observed IQR | Model (min) | Model - observed (min) |
| --- | --- | ---: | ---: | --- | ---: | ---: |
| 61 | 12061 -> 12071 | 1 | 0.8 | 0.8-0.8 | 0.9 | +0.1 |
| 61 | 12061 -> 42171 | 1 | 9.8 | 9.8-9.8 | 10.2 | +0.4 |
| 970 | 11261 -> 42171 | 1 | 16.5 | 16.5-16.5 | 18.6 | +2.1 |
| 985 | 42071 -> 42171 | 1 | 5.0 | 5.0-5.0 | 3.0 | -2.0 |

### LTA-predicted ride time (same-instant forecasts of one linked vehicle) vs model

A forecast gap between two stops, NOT an observed ride. Units are inferred chains, or single entries when no chain was formed, so counts overstate distinct buses.

| Service | From -> To | Linked units | LTA-predicted median (min) | IQR | Model (min) | Model - predicted (min) |
| --- | --- | ---: | ---: | --- | ---: | ---: |
| 151 | 12061 -> 12071 | 9 | 1.2 | 1.2-1.4 | 0.9 | -0.3 |
| 151 | 12061 -> 42059 | 7 | 6.5 | 6.5-6.9 | 7.8 | +1.3 |
| 151 | 12061 -> 42141 | 9 | 4.4 | 4.3-4.7 | 6.0 | +1.6 |
| 151 | 12071 -> 42059 | 7 | 5.4 | 5.2-5.7 | 6.9 | +1.5 |
| 151 | 12071 -> 42141 | 9 | 3.2 | 3.1-3.3 | 5.1 | +1.9 |
| 151 | 16189 -> 12061 | 8 | 10.0 | 9.8-10.0 | 9.6 | -0.4 |
| 151 | 16189 -> 12071 | 8 | 11.3 | 10.9-11.3 | 10.5 | -0.8 |
| 151 | 16189 -> 42059 | 7 | 16.6 | 16.2-17.0 | 17.4 | +0.8 |
| 151 | 16189 -> 42141 | 8 | 14.5 | 14.1-14.6 | 15.6 | +1.1 |
| 151 | 42141 -> 42059 | 8 | 2.2 | 2.1-2.4 | 1.8 | -0.4 |
| 157 | 42071 -> 42171 | 13 | 4.8 | 4.7-4.8 | 3.0 | -1.8 |
| 174 | 42061 -> 42071 | 9 | 1.8 | 1.7-1.8 | 1.2 | -0.6 |
| 174 | 42061 -> 42171 | 9 | 6.4 | 6.1-6.4 | 4.2 | -2.2 |
| 174 | 42071 -> 42171 | 11 | 4.6 | 4.5-4.7 | 3.0 | -1.6 |
| 184 | 12061 -> 42071 | 11 | 6.1 | 6.0-6.2 | 7.2 | +1.1 |
| 52 | 12061 -> 42071 | 10 | 6.0 | 5.9-6.1 | 7.2 | +1.2 |
| 61 | 12061 -> 12071 | 38 | 0.8 | 0.8-0.8 | 0.9 | +0.1 |
| 61 | 12061 -> 42071 | 37 | 5.0 | 5.0-5.0 | 7.2 | +2.2 |
| 61 | 12061 -> 42141 | 36 | 3.9 | 3.9-3.9 | 6.0 | +2.1 |
| 61 | 12061 -> 42171 | 37 | 9.7 | 9.6-9.7 | 10.2 | +0.5 |
| 61 | 12071 -> 42071 | 42 | 4.2 | 4.1-4.2 | 6.3 | +2.1 |
| 61 | 12071 -> 42141 | 39 | 3.1 | 3.1-3.1 | 5.1 | +2.0 |
| 61 | 12071 -> 42171 | 38 | 8.8 | 8.7-8.8 | 9.3 | +0.5 |
| 61 | 42071 -> 42171 | 51 | 4.6 | 4.6-4.6 | 3.0 | -1.6 |
| 61 | 42141 -> 42071 | 49 | 1.1 | 1.1-1.1 | 1.2 | +0.1 |
| 61 | 42141 -> 42171 | 49 | 5.7 | 5.7-5.7 | 4.2 | -1.5 |
| 75 | 12061 -> 42071 | 10 | 5.2 | 5.2-5.4 | 7.2 | +2.0 |
| 95 | 16189 -> 11261 | 8 | 17.9 | 17.7-18.1 | 14.7 | -3.2 |
| 970 | 11261 -> 42171 | 8 | 18.5 | 18.3-18.6 | 18.6 | +0.1 |
| 985 | 42071 -> 42171 | 22 | 4.3 | 4.2-4.3 | 3.0 | -1.3 |

### Sensitivity to the arrival-proxy window

| Window (s) | Scored chains | 5-10 min MAE (s) | 10-20 min MAE (s) | 5-10 bias (s) |
| ---: | ---: | ---: | ---: | ---: |
| 60 | 72 | 59 | 72 | -33 |
| 120 | 86 | 58 | 74 | -32 |
| 300 | 118 | 51 | 73 | -23 |

### Observed headway vs assumed 15 min

| Stop | Service | Gaps | Median (min) | Mean (min) | Max (min) |
| --- | --- | ---: | ---: | ---: | ---: |
| 12061 | 61 | 3 | 24.1 | 31.5 | 59.1 |
| 42059 | 151 | 3 | 13.3 | 18.0 | 28.9 |
| 42071 | 961M | 3 | 18.9 | 26.9 | 51.1 |
| 42171 | 970 | 3 | 17.5 | 26.1 | 47.0 |

## 2026-10-07 10:00 (8 stops)

Files (sha256): `eta_pilot_20261007_1000.jsonl` d1d5f4fa2fc0

Chains: 799 inferred; scored 75; censored (last forecast not near) 682; too short 42.

### Forecast error by lead time

| Lead (min) | Rows | Chains | Bias (s) | MAE (s) | MAE 95% CI | P90 abs (s) | within 60 s | within 180 s | late >180 s |
| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 0-2 | 112 | 70 | -29 | 34 | 27-42 | 71 | 83% | 100% | 0.0% |
| 2-5 | 226 | 73 | -27 | 43 | 35-51 | 85 | 77% | 99% | 0.0% |
| 5-10 | 339 | 69 | -41 | 60 | 48-72 | 126 | 62% | 96% | 0.0% |
| 10-20 | 570 | 61 | -51 | 90 | 74-106 | 203 | 44% | 87% | 0.0% |
| >=20 | 464 | 42 | -53 | 119 | 98-143 | 253 | 30% | 78% | 1.9% |

### Observed ride time vs model (20 km/h distance estimate)

| Service | From -> To | Linked pairs | Observed median (min) | Observed IQR | Model (min) | Model - observed (min) |
| --- | --- | ---: | ---: | --- | ---: | ---: |
| 61 | 12061 -> 12071 | 1 | 0.8 | 0.8-0.8 | 0.9 | +0.1 |
| 61 | 12061 -> 42071 | 1 | 6.2 | 6.2-6.2 | 7.2 | +1.0 |
| 61 | 12061 -> 42141 | 1 | 5.0 | 5.0-5.0 | 6.0 | +1.0 |
| 61 | 42141 -> 42071 | 1 | 1.1 | 1.1-1.1 | 1.2 | +0.1 |

### LTA-predicted ride time (same-instant forecasts of one linked vehicle) vs model

A forecast gap between two stops, NOT an observed ride. Units are inferred chains, or single entries when no chain was formed, so counts overstate distinct buses.

| Service | From -> To | Linked units | LTA-predicted median (min) | IQR | Model (min) | Model - predicted (min) |
| --- | --- | ---: | ---: | --- | ---: | ---: |
| 151 | 12061 -> 12071 | 12 | 1.5 | 1.3-1.5 | 0.9 | -0.6 |
| 151 | 12061 -> 42141 | 12 | 5.4 | 5.3-6.2 | 6.0 | +0.6 |
| 151 | 12071 -> 42141 | 13 | 3.9 | 3.9-4.7 | 5.1 | +1.2 |
| 151 | 16189 -> 12061 | 11 | 9.6 | 9.3-10.8 | 9.6 | +0.0 |
| 151 | 16189 -> 12071 | 11 | 10.9 | 10.9-12.4 | 10.5 | -0.4 |
| 151 | 16189 -> 42141 | 11 | 14.8 | 14.8-17.1 | 15.6 | +0.8 |
| 157 | 42071 -> 42171 | 21 | 4.2 | 4.2-4.4 | 3.0 | -1.2 |
| 174 | 42071 -> 42171 | 66 | 4.4 | 4.4-4.5 | 3.0 | -1.4 |
| 184 | 12061 -> 42071 | 17 | 7.0 | 6.8-7.3 | 7.2 | +0.2 |
| 52 | 12061 -> 42071 | 11 | 6.9 | 6.8-7.2 | 7.2 | +0.3 |
| 61 | 12061 -> 12071 | 66 | 0.8 | 0.8-0.8 | 0.9 | +0.1 |
| 61 | 12061 -> 42071 | 61 | 5.8 | 5.8-5.8 | 7.2 | +1.4 |
| 61 | 12061 -> 42141 | 62 | 4.8 | 4.8-4.8 | 6.0 | +1.2 |
| 61 | 12061 -> 42171 | 57 | 10.2 | 10.1-10.2 | 10.2 | +0.0 |
| 61 | 12071 -> 42071 | 65 | 5.0 | 5.0-5.1 | 6.3 | +1.2 |
| 61 | 12071 -> 42141 | 67 | 4.0 | 4.0-4.0 | 5.1 | +1.1 |
| 61 | 12071 -> 42171 | 60 | 9.4 | 9.3-9.4 | 9.3 | -0.1 |
| 61 | 42071 -> 42171 | 62 | 4.3 | 4.3-4.3 | 3.0 | -1.3 |
| 61 | 42141 -> 42071 | 58 | 1.0 | 1.0-1.0 | 1.2 | +0.2 |
| 61 | 42141 -> 42171 | 60 | 5.4 | 5.3-5.4 | 4.2 | -1.2 |
| 75 | 12061 -> 42071 | 11 | 6.0 | 5.8-6.0 | 7.2 | +1.2 |
| 95 | 16189 -> 11261 | 8 | 20.4 | 19.7-21.1 | 14.7 | -5.7 |
| 970 | 11261 -> 42171 | 11 | 18.3 | 18.0-18.4 | 18.6 | +0.3 |
| 985 | 42071 -> 42171 | 25 | 4.1 | 4.1-4.2 | 3.0 | -1.1 |

### Sensitivity to the arrival-proxy window

| Window (s) | Scored chains | 5-10 min MAE (s) | 10-20 min MAE (s) | 5-10 bias (s) |
| ---: | ---: | ---: | ---: | ---: |
| 60 | 72 | 60 | 90 | -41 |
| 120 | 75 | 60 | 90 | -41 |
| 300 | 105 | 55 | 92 | -38 |

### Observed headway vs assumed 15 min

| Stop | Service | Gaps | Median (min) | Mean (min) | Max (min) |
| --- | --- | ---: | ---: | ---: | ---: |
| 11401 | 970 | 4 | 25.7 | 27.3 | 40.9 |
| 12071 | 184 | 3 | 37.0 | 30.7 | 37.0 |
| 42171 | 174 | 3 | 15.2 | 27.4 | 53.0 |

## Pooled across both days

| Lead (min) | Rows | Chains | Bias (s) | MAE (s) | P90 abs (s) | within 60 s | within 180 s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0-2 | 230 | 145 | -31 | 36 | 77 | 80% | 100% |
| 2-5 | 482 | 159 | -25 | 42 | 87 | 76% | 99% |
| 5-10 | 756 | 151 | -36 | 59 | 118 | 62% | 97% |
| 10-20 | 1214 | 137 | -40 | 82 | 167 | 47% | 92% |
| >=20 | 1116 | 92 | -42 | 99 | 217 | 40% | 85% |

## Limits

- The proxy is a short-lead forecast, not an observed arrival; errors of the proxy itself (<=120 s lead) are not removed.
- Only monitored vehicles on 8-11 stops of one corridor on two days; do not generalize to the island or to peak/weekend.
- Matching gates are heuristics; identity swaps can hide or inflate errors. Chain counts are not independent trials.
- Ride-time rows use the same proxy at both stops; each carries about the forecast error of both ends.
- Observed headways are lower bounds on service frequency coverage only where chains were not censored; gaps >60 min are dropped.
- This does not calibrate a catch/miss probability: no boarding or alighting outcomes were recorded.

Reproduce: `python -m experiments.eta_calibration` (needs local `data/recorded`).
