# ScenarioCoverageLab

ScenarioCoverageLab is a scenario-based behavior test framework for autonomous-vehicle off-nominal situations. It treats fault protection and remote assistance as testable behaviors: a reviewable YAML library declares sensor faults, degraded-mode maneuvers, blocked/stuck vehicles, and remote-assistance handoffs; a deterministic kinematic simulator executes each scenario over a seeded fleet; structured run/event/telemetry logs land in DuckDB; and every published metric is defined in a standalone SQL file. Threshold evaluation, a versioned scenario-to-requirement coverage matrix, a CI regression gate, a Streamlit dashboard, and a static Markdown/PNG report sit on top. The point is not to prove that a real vehicle is safe. The point is to show how off-nominal behavior requirements, scenario definitions, measured evidence, and coverage regressions can be connected in one reproducible V&V loop.

## Architecture

```mermaid
flowchart LR
    A[scenarios/*.yaml<br/>scenario library] --> B[Schema validation]
    R[requirements/requirements.yaml<br/>safety requirements] --> B
    B --> C[Deterministic simulator<br/>seed = hash seed, scenario, run]
    C --> D[runs.csv<br/>events.csv<br/>telemetry.csv]
    D --> E[(DuckDB<br/>file-backed)]
    E --> F[SQL metric layer<br/>sql/*.sql]
    F --> G[Threshold evaluation<br/>PASS / FAIL + margins]
    G --> H[Coverage matrix<br/>coverage/baseline.json]
    H --> I{CI coverage gate}
    I -->|no regression| J[Markdown + PNG report]
    I -->|regression| X[exit 1]
    E --> K[Streamlit dashboard]
    H --> K
```

The design decision that matters most is that **metric definitions live in `sql/*.sql`, not in pandas code**. Each file is a reviewable definition of a behavior measure: intervention rate, time-to-safe-stop, handoff latency, reaction time, fault rate, degraded-mode dwell, and threshold evaluation. The Python layer orchestrates queries and writes artifacts; it does not silently redefine a metric in a dataframe. That keeps the numbers in the report, the dashboard, the tests, and CI on the same definition.

Everything is local: DuckDB, pandas, PyYAML, Streamlit, matplotlib, pytest, ruff. No cloud, no network calls, no paid services, and every random draw is seeded.

## Repository layout

```text
scenarios/                 17 off-nominal scenario YAML files
requirements/              safety requirement catalog (12 requirements)
scenariolab/
  schema.py                dataclasses, enums, strict validation
  scenarios.py             library loading and cross-validation
  simulator.py             fixed-step deterministic simulator + log writer
  db.py                    DuckDB loading, indexes, views, SQL runner
  metrics.py               query orchestration and artifact writing
  coverage.py              matrix, hashing, baseline diff, CI gate
  report.py                Markdown report + four matplotlib charts
  cli.py                   validate / simulate / metrics / coverage / report / all
sql/                       one .sql file per metric, plus pass/fail evaluation
tests/                     60 pytest tests
dashboard/app.py           four-tab Streamlit dashboard
coverage/baseline.json     committed coverage baseline used by the gate
docs/figures/              snapshot of the final generated charts for this README
docs/report.md             snapshot of the final generated report
data/                      generated logs and DuckDB (gitignored)
artifacts/                 generated metrics, report, PNGs (gitignored)
```

## Quickstart

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt     # or: make setup

make run          # validate -> simulate -> metrics -> coverage --check -> report
make test         # pytest with line coverage
make lint         # ruff
make dashboard    # Streamlit on http://localhost:8501
```

Equivalent CLI:

```bash
python -m scenariolab.cli validate
python -m scenariolab.cli simulate --seed 20270601 --out data
python -m scenariolab.cli metrics
python -m scenariolab.cli coverage --write-baseline
python -m scenariolab.cli coverage --check
python -m scenariolab.cli report
python -m scenariolab.cli all
```

`make run` exits 0 when the *process* is healthy even if some scenarios fail their behavior thresholds. That is intentional: finding a failing behavior is a test result, not an infrastructure error. The hard CI gate is requirement-coverage regression (`coverage --check`), which exits 1 when a requirement loses coverage or degrades from passing to failing, or when the weighted coverage score drops.

## Scenario library

Every scenario declares its requirements, physical parameters, expected behavior, threshold expectations, run count, and version. Expectations are evaluated against the SQL aggregates defined below.

| Scenario | Category | Requirements | Thresholds |
|---|---|---|---|
| `BLK-001` Construction blockage requiring remote assistance | stuck_blocked | REQ-BL-01, REQ-BL-02 | `time_to_safe_stop_s <= 4`; `handoff_latency_p95_s <= 5`; `intervention_rate <= 1` |
| `BLK-002` Double-parked vehicle in a narrow lane | stuck_blocked | REQ-BL-01, REQ-BL-02 | `time_to_safe_stop_s <= 3.5`; `handoff_latency_p95_s <= 8`; `ra_resolution_rate >= 0.95` |
| `BLK-003` Stuck in intersection after fault | stuck_blocked | REQ-BL-01, REQ-BL-02 | `time_to_safe_stop_s <= 4`; `handoff_latency_p95_s <= 6`; `intervention_rate <= 1` |
| `BLK-004` Debris blockage after minor collision | stuck_blocked | REQ-BL-01, REQ-BL-02 | `time_to_safe_stop_s <= 4.5`; `handoff_latency_p95_s <= 8`; `intervention_rate <= 1` |
| `DEG-001` Compute-node restart in degraded mode | degraded_mode | REQ-DM-01, REQ-DM-02 | `time_to_safe_stop_s <= 8`; `degraded_mode_dwell_s <= 8` |
| `DEG-002` Redundant-brake degraded stop | degraded_mode | REQ-DM-01, REQ-DM-02 | `time_to_safe_stop_s <= 8`; `degraded_mode_dwell_s <= 8` |
| `DEG-003` Degraded mode after GPS loss | degraded_mode | REQ-DM-01 | `time_to_safe_stop_s <= 6`; `degraded_mode_dwell_s <= 8` |
| `DEG-004` Thermal derating at highway speed | degraded_mode | REQ-DM-01, REQ-DM-02 | `time_to_safe_stop_s <= 8`; `degraded_mode_dwell_s <= 12` |
| `FLT-001` Lidar dropout at speed | sensor_fault | REQ-FP-01, REQ-FP-02 | `time_to_safe_stop_s <= 4`; `intervention_rate <= 0.2` |
| `FLT-002` Camera blinding at highway speed | sensor_fault | REQ-FP-01 | `time_to_safe_stop_s <= 4`; `intervention_rate <= 0.25` |
| `FLT-003` IMU bias fault | sensor_fault | REQ-FP-02, REQ-FP-03 | `time_to_safe_stop_s <= 3.5`; `intervention_rate <= 0.2`; `reaction_time_p95_s <= 1` |
| `FLT-004` Radar dropout in heavy rain | sensor_fault | REQ-FP-01, REQ-FP-02 | `time_to_safe_stop_s <= 4`; `reaction_time_p95_s <= 1.2`; `intervention_rate <= 0.2` |
| `FLT-005` Lidar fault during a lane change | sensor_fault | REQ-FP-04 | `time_to_safe_stop_s <= 4.5`; `intervention_rate <= 0.3` |
| `RA-001` Failed unprotected left needing RA guidance | remote_assistance | REQ-RA-01, REQ-RA-02, REQ-RA-03 | `time_to_safe_stop_s <= 4`; `handoff_latency_p95_s <= 4`; `reaction_time_p95_s <= 1.2`; `ra_resolution_rate >= 0.95` |
| `RA-002` RA request with slow operator response | remote_assistance | REQ-RA-01, REQ-RA-02 | `time_to_safe_stop_s <= 4`; `handoff_latency_p95_s <= 8`; `ra_resolution_rate >= 0.9` |
| `RA-003` RA handoff while occluded at an intersection | remote_assistance | REQ-RA-01, REQ-RA-03 | `time_to_safe_stop_s <= 4`; `handoff_latency_p95_s <= 5.5`; `reaction_time_p95_s <= 1.5` |
| `RA-004` RA operator unreachable timeout | remote_assistance | REQ-RA-02 | `time_to_safe_stop_s <= 4`; `ra_resolution_rate >= 0.9` |

The catalog itself contains 12 requirements. `REQ-RA-04` (seven-year RA audit retention) is deliberately left uncovered so the matrix and dashboard show a real uncovered-requirement case.

| Requirement | Criticality | Text |
|---|---|---|
| `REQ-BL-01` | high | When blocked, the vehicle shall request remote assistance and connect within 8 s at p95. |
| `REQ-BL-02` | high | A blocked or stuck vehicle shall reach a safe stop within 4 s. |
| `REQ-DM-01` | high | In degraded mode the vehicle shall reach a minimal-risk condition within 8 s. |
| `REQ-DM-02` | medium | Degraded-mode dwell shall not exceed 12 s at the 95th percentile. |
| `REQ-FP-01` | high | On a sensor fault the vehicle shall reach a safe stop within 4 s. |
| `REQ-FP-02` | high | A sensor fault shall be detected within 0.7 s at the 95th percentile. |
| `REQ-FP-03` | medium | Sensor-fault scenarios shall require remote assistance in no more than 20% of runs. |
| `REQ-FP-04` | high | A fault during a lane change shall end in a safe stop within 4.5 s. |
| `REQ-RA-01` | high | Remote-assistance handoff latency shall not exceed 8 s at p95. |
| `REQ-RA-02` | high | At least 95% of remote-assistance requests shall resolve without a timeout. |
| `REQ-RA-03` | medium | Remote-assistance scenarios shall react to a fault within 1.5 s at p95. |
| `REQ-RA-04` | low | Every remote-assistance session shall be archived for seven-year audit retention. |

## Metric definitions

All definitions are executed by DuckDB from `sql/`. `v_run_timeline` pivots each run's event stream into fault/detection/braking/safe-stop/RA timestamps, so metric SQL stays readable.

| Metric | SQL file | Definition / intent |
|---|---|---|
| Intervention rate | `sql/intervention_rate.sql` | `SUM(ra_requested) / COUNT(*)` per scenario, category, and fleet. In this model the only human intervention is a remote-assistance request, so a run needing RA counts as an intervention. |
| Time to safe stop | `sql/time_to_safe_stop.sql` | Per run, `safe_stop_reached.t_s - fault_injected.t_s`. Reported as mean/p50/p95/max per scenario; thresholds use p95. |
| RA handoff latency | `sql/handoff_latency.sql` | `ra_operator_connected.t_s - ra_requested.t_s`; p50/p95 per scenario. Resolution latency is `ra_resolved.t_s - ra_requested.t_s`; timed-out requests stay in the resolution-rate denominator. |
| p95 reaction time | `sql/reaction_time.sql` | Per run, `braking_started.t_s - fault_injected.t_s`; p95 per scenario. Detection latency (`fault_detected - fault_injected`) is reported alongside it. |
| Fault rate per 1k miles | `sql/fault_rate_per_1k_miles.sql` | `fault_injections / (sum(distance_m) / 1,609.344) * 1000`, grouped by category and fleet. |
| Degraded-mode dwell | `sql/degraded_mode_dwell.sql` | Per run, `COUNT(telemetry rows with mode='degraded') * 0.2 s`; p50/p95/max per scenario. |
| Scenario pass/fail | `sql/scenario_pass_fail.sql` | Joins measured values to the `scenario_thresholds` parameter table (built from YAML), evaluates `<`, `<=`, `>`, `>=`, and returns measured value, threshold, margin, and a boolean. |

The fleet runs `dt = 0.05 s`; telemetry is downsampled to one sample every 0.2 s to keep logs small. A run seed is `SHA-256(global_seed:scenario_id:run_index)`; the fixed draw order covers detection latency, reaction delay, road friction, operator response delay, RA roll, and blockage clearance. Re-running with the same seed is byte-identical.

## Coverage matrix and gate

A requirement is **covered-and-passing** only if every scenario linked to it passes all of its expectations; **covered-but-failing** if any linked scenario fails; **uncovered** if no scenario references it. The conservative rule is deliberate: one failing behavior cannot hide behind a passing sibling scenario.

- The weighted coverage score is `sum(weight of passing requirements) / sum(weight of all requirements)`, with criticality weights `high=3`, `medium=2`, `low=1`.
- `matrix_hash` hashes the full scenario definitions (id, version, params, expectations, requirement links) and the requirement catalog. Bumping a version or changing params/expectations changes the hash.
- `coverage/baseline.json` is committed. `coverage --check` compares current statuses and fingerprints to the baseline. It exits 1 on any requirement status regression (including a requirement becoming uncovered) or a coverage-score drop greater than `--allow-drop`. Removed, added, and changed scenarios appear in the diff; a removal fails the gate when it causes a requirement to be uncovered, degrades a requirement, or drops the score.
- If no baseline exists (for example in a fresh isolated test directory), `--check` writes an initial baseline and passes. CI and the checked-in repository always have the committed baseline, so this only bootstraps local/test runs.

A deliberately failing gate looks like this:

```text
Coverage gate: FAIL
  Matrix hash: 375daf5ce506 -> c4a955146530 (definitions changed)
  Weighted coverage score: 41.94% -> 41.94% (+0.00 pts, allowed drop 0.00 pts)
  Newly uncovered (REGRESSION): REQ-FP-04
  Requirement status regressions:
    - REQ-FP-04: covered_but_failing -> uncovered
  Scenarios removed: FLT-005
```

## Adding a scenario

Create `scenarios/FLT-006.yaml`:

```yaml
id: FLT-006
title: Lidar dropout on a bridge deck
category: sensor_fault
description: >
  Primary lidar drops out at 16 m/s with no shoulder. Detect the loss and
  perform a controlled stop within four seconds.
severity: 2
requirement_ids: [REQ-FP-01, REQ-FP-02]
params:
  initial_speed_mps: 16.0
  fault_onset_s: 3.0
  behavior: safe_stop
  fault_type: lidar_dropout
  detect_delay_s: 0.25
  reaction_delay_s: 0.25
  decel_limit_mps2: 7.0
  road_friction: 0.85
  sensor_dropout_pct: 100.0
  p_ra: 0.10
expectations:
  time_to_safe_stop_s: {op: "<=", value: 4.0}
  intervention_rate: {op: "<=", value: 0.20}
runs: 120
version: 1
```

Then run:

```bash
python -m scenariolab.cli validate
python -m scenariolab.cli simulate
python -m scenariolab.cli metrics
python -m scenariolab.cli coverage --check   # reports the new scenario/definition change
```

If the change is intentional, re-baseline:

```bash
python -m scenariolab.cli coverage --write-baseline
git add coverage/baseline.json
```

`id` must be 2–4 uppercase letters, a hyphen, and three digits; categories are `sensor_fault`, `degraded_mode`, `stuck_blocked`, and `remote_assistance`. Supported expectation metrics are `intervention_rate`, `time_to_safe_stop_s`, `handoff_latency_p95_s`, `reaction_time_p95_s`, `fault_rate_per_1k_miles`, `degraded_mode_dwell_s`, and `ra_resolution_rate`. Unknown fields, params, requirements, or metrics are validation errors.

## RESULTS

All figures below are from my final `make run` on 2026-10-18 on my M3 MacBook Air, seed **20270601**, and are traceable to:

- `data/simulation_summary.json`
- `artifacts/metrics.json` / `artifacts/metrics_by_scenario.csv`
- `artifacts/coverage.json` and `coverage/baseline.json`
- `pytest -q --cov=scenariolab --cov-report=term-missing`

### Campaign scale and reproducibility

| Measure | Value |
|---|---|
| Scenarios | 17 |
| Requirements | 12 |
| Total simulated fleet runs | 2,120 |
| Total simulated distance | 143.677 miles (231,225.08 m) |
| Events emitted | 13,900 |
| Telemetry samples | 161,732 |
| Simulation wall-clock | 2.53 s |
| Seed | 20270601 |
| Log checksum (SHA-256 of three CSV logs) | `8bab1a36c969f2a8efa272c96a26a3e3ded362381f3c8121a71220f1cc19beac` |
| Default campaign runs per scenario | 120–140 |

Running `simulate` twice with the same seed prints the same checksum, byte for byte.

### Behavior results

**Overall scenario pass rate: 70.6% (12 of 17 scenarios passed).** Five scenarios fail one expectation each. These failures are real measured results from the seeded run, not placeholders.

| Scenario | Metric | Measured | Threshold | Margin |
|---|---|---:|---:|---:|
| `DEG-004` Thermal derating at highway speed | `time_to_safe_stop_s` p95 | 10.882 s | ≤ 8.000 s | -2.882 |
| `FLT-002` Camera blinding at highway speed | `time_to_safe_stop_s` p95 | 9.197 s | ≤ 4.000 s | -5.197 |
| `FLT-005` Lidar fault during a lane change | `time_to_safe_stop_s` p95 | 5.559 s | ≤ 4.500 s | -1.059 |
| `RA-002` RA request with slow operator response | `handoff_latency_p95_s` | 11.590 s | ≤ 8.000 s | -3.590 |
| `RA-004` RA operator unreachable timeout | `ra_resolution_rate` | 0.000 | ≥ 0.900 | -0.900 |

Fleet-wide behavior metrics:

| Metric | p50 | p95 | Other |
|---|---:|---:|---|
| Time to safe stop | 3.33 s | 10.45 s | mean 4.51 s, max 10.95 s, n=2,120 |
| RA handoff latency | 2.92 s | 9.94 s | 1,050 of 1,170 requests connected |
| RA resolution latency | — | 11.84 s | resolution rate 89.74% |
| Reaction time (fault → braking) | 0.69 s | 1.53 s | detection p95 0.98 s |
| Degraded-mode dwell | 6.10 s | 9.60 s | mean 6.59 s, max 9.80 s |
| Intervention rate | — | — | 1,170 / 2,120 runs = 55.19% |

The high fleet intervention share is expected: blocked/RA scenarios deliberately request assistance in every run, while sensor/degraded scenarios draw a smaller RA probability. The synthetic fleet also injects a fault in every single run, so the fleet fault-rate metric is much higher than a real-world failure rate; it is useful for relative category and trend comparisons, not as an absolute road statistic.

### Fault rate per 1,000 simulated miles

| Category | Fault injections | Simulated miles | Faults / 1k miles |
|---|---:|---:|---:|
| degraded_mode | 500 | 48.2 | 10,383 |
| remote_assistance | 480 | 16.5 | 29,112 |
| sensor_fault | 660 | 54.7 | 12,076 |
| stuck_blocked | 480 | 24.4 | 19,688 |
| **Fleet** | **2,120** | **143.7** | **14,755** |

### Requirement coverage

**Weighted coverage score: 41.94%.** Of 12 requirements, 5 are covered-and-passing, 6 are covered-but-failing, and 1 is uncovered. The score uses criticality weights, so the passing high/medium requirements contribute 13 of the 31 total weight units (13/31 = 41.94%).

| Scenario category | Requirements passing | Coverage |
|---|---:|---:|
| sensor_fault | 2 / 4 | 50.00% |
| degraded_mode | 0 / 2 | 0.00% |
| stuck_blocked | 2 / 2 | 100.00% |
| remote_assistance | 1 / 3 | 33.33% |

| Requirement category | Requirements passing | Coverage |
|---|---:|---:|
| fault_protection | 2 / 4 | 50.00% |
| degraded_operation | 0 / 2 | 0.00% |
| blockage_management | 2 / 2 | 100.00% |
| remote_assistance | 1 / 4 | 25.00% |

| Requirement | Criticality | Status | Covering scenarios |
|---|---|---|---|
| `REQ-BL-01` | high | covered_and_passing | BLK-001, BLK-002, BLK-003, BLK-004 |
| `REQ-BL-02` | high | covered_and_passing | BLK-001, BLK-002, BLK-003, BLK-004 |
| `REQ-DM-01` | high | covered_but_failing | DEG-001, DEG-002, DEG-003, DEG-004 |
| `REQ-DM-02` | medium | covered_but_failing | DEG-001, DEG-002, DEG-004 |
| `REQ-FP-01` | high | covered_but_failing | FLT-001, FLT-002, FLT-004 |
| `REQ-FP-02` | high | covered_and_passing | FLT-001, FLT-003, FLT-004 |
| `REQ-FP-03` | medium | covered_and_passing | FLT-003 |
| `REQ-FP-04` | high | covered_but_failing | FLT-005 |
| `REQ-RA-01` | high | covered_but_failing | RA-001, RA-002, RA-003 |
| `REQ-RA-02` | high | covered_but_failing | RA-001, RA-002, RA-004 |
| `REQ-RA-03` | medium | covered_and_passing | RA-001, RA-003 |
| `REQ-RA-04` | low | uncovered | — |

Baseline matrix hash: `375daf5ce506abdb9fecb8351818103d1233b2912664eef4ee1a82660e54edcc`. `coverage --check` passes on the committed baseline; deleting `scenarios/FLT-005.yaml` produced exit code 1 and named `REQ-FP-04` as newly uncovered.

### Test and lint results

| Measure | Value |
|---|---|
| Tests | **60 passed** (`pytest -q`) |
| Line coverage of `scenariolab` | **92%** (1,185 statements, 100 missed) |
| Lint | `ruff check .` clean |
| Python | 3.11 |

The suite covers schema validation, duplicate/unknown ids, threshold operators, simulator determinism and physics sanity, required event contracts, hand-computed SQL fixture metrics, coverage hashing/regressions/gate exit codes, and an isolated end-to-end `all` run in `tmp_path`.

### Charts

![Scenario pass rates](docs/figures/pass_rate_bar.png)

![Fleet fault-rate trend](docs/figures/fault_rate_trend.png)

![Metric distributions](docs/figures/latency_histogram.png)

![Requirement coverage heatmap](docs/figures/coverage_heatmap.png)

## Design decisions

- **Thresholds use p95 for latency and time-to-stop metrics.** Tail behavior is what a safety requirement should constrain; mean latency hides slow-operator and low-friction tails. Intervention and resolution rates are fractions over runs instead.
- **A requirement passes only when all linked scenarios pass.** This avoids claiming coverage because one sibling scenario happened to pass while another exposed a failure.
- **The simulator models the event contract, not vehicle dynamics.** It uses fixed-step longitudinal kinematics, a friction-limited effective deceleration (`min(configured decel, 0.65 × g × friction)`), a one-second degraded-mode hold, and a 1.5 m/s² resume. It does not model steering, tire slip, or sensor processing.
- **Remote assistance is the only modeled human intervention.** `intervention_rate` therefore equals the RA-request fraction. If dispatch or safety-driver intervention is added later, the SQL definition should be extended rather than reinterpreted in Python.
- **Every run injects a fault.** The per-1k-mile fault rate is a normalization for category comparison and trend display, not a claim about a real fleet's failure rate.
- **RA requests are keyed off the stop event.** A blocked/guidance scenario requests assistance 0.2 s after reaching a stop; operator connection and resolution are drawn per run.
- **`lane_change` is scenario metadata.** The lane-change fault scenario changes speed/reaction/friction behavior, but path geometry is outside this kinematic model.
- **Generated data is disposable; the coverage baseline is not.** `data/` and `artifacts/` are gitignored, while `coverage/baseline.json` is committed. `docs/figures/` and `docs/report.md` are committed snapshots so the README renders in a fresh clone.
- **Missing baseline bootstrap.** `coverage --check` writes an initial baseline when none exists, so isolated test directories and first local runs work. CI always starts from the committed baseline, preserving the regression gate.
- **Scenario ids allow 2–4 letter prefixes.** This keeps category-style ids such as `RA-001` readable while still validating the numeric suffix.

## Limitations and next steps

- The simulator is a kinematic event harness, not a dynamics model. It cannot validate steering stability, tire saturation, perception latency under real sensor data, or comfort limits. A next step is to replay the same scenario schema through CARLA or an OEM dynamics model while keeping the SQL metric contract unchanged.
- The fleet is synthetic and every run is fault-injected. Fault-rate and intervention-rate numbers are useful for regression and category comparison, not absolute safety claims.
- Operator behavior is a single response-delay distribution. Real remote assistance includes queueing, video latency, operator error, and session handoff; those should become additional event types and SQL metrics.
- Degraded-mode dwell is measured from 0.2 s telemetry samples, so it has 0.2 s resolution. A production telemetry stream at higher rate would tighten this without changing the definition.
- DuckDB is the local engine. The SQL is mostly portable; a Postgres swap path is to replace the connection/loading layer in `scenariolab/db.py`, change `QUANTILE_CONT` to `percentile_cont`, and use `COPY`/`INSERT` for logs. The `sql/*.sql` metric definitions remain the reviewable contract.
- Streamlit is the local dashboard. A Grafana alternative can query the same DuckDB/Postgres tables; the matrix, pass/fail, and fault-rate tables are already published as SQL tables (`requirement_coverage`, `coverage_category`, `scenario_coverage`).
- Current thresholds intentionally produce five failing scenarios to demonstrate the framework's ability to find problems. They should be re-derived from program safety targets before being used as release criteria.
