# Changelog

## Unreleased

Source development changes, not a new versioned GitHub release. Dates follow `git log`
and the dated verification documents; nothing below has a new tag or release.

### 2026-12-31 (branch `kiro-sprint-20261231`)

- Recorded-ETA calibration check: `python -m experiments.eta_calibration` compares forecasts
  with a near-arrival proxy, and the model's 20 km/h ride times and 15 min headway with the
  local LTA ETA recordings. Local data only (not in Git); summary in
  [results/eta_calibration_20261231](results/eta_calibration_20261231/report.md). A proxy, not
  observed arrivals: no catch or long-wait probability follows from it.
- Ruff lint configuration (`pyproject.toml`) and a lint step in CI. Removed unused imports
  and a duplicated dictionary literal in `experiments/fair_benchmark.py` (output unchanged).
  `ruff format` is not applied (it would rewrite most files).
- Boundary tests for loops, reverse direction, unreachable pairs and extreme headways
  (`tests/test_edge_cases.py`) and unit tests for the calibration statistics.
- README top section (summary, key numbers, how to run, evidence levels), documentation index
  with naming and per-document status ([docs/README.md](docs/README.md)),
  [interview notes](docs/INTERVIEW_NOTES.md). Stale test counts in the resume document are
  scoped to v0.1.0; path notes added to two Agent-application verification records.
- 2026-12-10 scheduled ETA run (`experiments/daily_eta.py`) stopped after 4 successful
  responses when LTA returned an error; no usable data from that day.

### 2026-10-27 to 2026-11-03 (committed together on 2026-12-31 as `8d129f4`)

These changes were developed locally under the dated documents linked in each bullet and
were first committed in the 2026-12-31 snapshot; commit dates therefore do not match work dates.

- Separate algorithm and Agent edit ownership within one repository and environment.
  Backend owns versioned `sg_transit.api` v1 tool schemas, CSV access and route evidence;
  chat/PWA/provider files and their tests moved under `apps/SGTransit-Agent`. Packaging is now
  `0.2.0.dev0` (unpublished), including declared historical resources, not private captures.
  [Ownership and migration](docs/PROJECT_SPLIT.md). Transit decision RL is scoped to
  the backend but has not been trained or implemented by this change.
- Key-free city station CLI (`python -m experiments.city_demo`) and a ten-input
  offline showcase: full-candidate evidence checks, prefix-compatible alternatives,
  continuation versus transfer accounting, and explicit bounded/no-candidate results.
  [Usage and example](docs/CITY_SHOWCASE.md); not live navigation or calibrated timing.
- Separate full-island preprocessing benchmark: unchanged candidates, roughly 4%
  lower measured search time with structural indexes and compact states in that
  workload, with higher retained index memory. Production search is unchanged.
  [Benchmark](results/city_presearch/report.md).
- All-source offline station planning (`city`): ordered stop events including loops,
  blocked missing-sequence links, bounded boarding-round candidate search and original
  route combinations. Chat defaults to city coverage; primary route text uses public
  service numbers. No new API collection or address/walking integration.
  Scope and local measurements: [city station planning](docs/CITY_STATION_PLANNING.md).
- Bounded DeepSeek natural-language planning host and loopback chat UI: stop lookup,
  offline route preferences, contextual alternatives, evidence-rendered answers,
  explicit provider consent and request budgets. No LTA calls or journey actions.
  Application files now have their own directory; see [migration](docs/PROJECT_SPLIT.md).
- Model-independent agent instructions, seven executable offline read-only tools,
  data-access documentation and three repository-local skills. Model-host action
  authorization remains a design, not a registered tool or deployed agent service.
- Separate personal companion experiment: manual boarding/alighting, in-memory
  two-hour sessions, bounded opt-in ETA checks while waiting, model-based reminders,
  and optional PWA/Web Push. Private LAN access requires TLS and a password;
  no GPS, passenger-vehicle matching, public deployment or verified iPhone delivery.
- Provenance-preserving route combination view with prefix selection, shared
  physical corridors, path-dependent continuation, paging and original detail links.
- Read-only loopback `/api/route-combinations` using existing request and expiry guards.
- Offline custom endpoints and nearby-stop discovery inside declared local networks;
  separate fragment-index benchmark, without replacing the routing algorithm.
- Archived the old route map, split the experiment guide from README and documented
  generation of the previously assumed Central Library comparison artifact.

Acceptance and limitations: [local verification](docs/COMBINATIONS_VERIFICATION.md).

## Publication Evidence (Not A New Version)

The [2026-10-23 audit](docs/PUBLICATION_AUDIT_20261023.md) observed a non-draft
`v0.1.0` GitHub release while the repository was private. That audit date is not
the release creation date or a public-visibility change date. Local commit
`35bdab47079b0db0082d2767539993f50e9d3639` (2026-10-24) records public-research
documentation preparation; a documentation commit alone does not prove when
visibility changed. No additional release has been created by this work.

## 0.1.0 - 2026-10-12

Initial private source release in `potatoyyz6-coder/SGTransit`.
Windows/Linux CI on Python 3.10 and 3.12 passed for the initial source commit;
see [publication evidence](docs/RELEASE_VERIFICATION.md#github-publication).

- Reproducible synthetic routing, simulation and reliability baselines.
- Historical directed bus topology with bounded candidate search, transfer
  variants and shared onward choices, including remaining onboard.
- Loopback-only Chinese UI for two local case networks, with offline estimates,
  optional explicitly confirmed ETA requests and private saved-snapshot support.
- Strict ETA evidence analysis kept separate from model-based references.
- MIT project code license, separate dataset/vendor attribution, offline test
  guard, CI configuration and publication audit/export utility.

Limitations: local bus-only cases, historical topology, assumed ride times and
headways without calibrated catch probabilities, no full distance-fare engine,
no citywide completeness or demonstrated superiority over external planners.
