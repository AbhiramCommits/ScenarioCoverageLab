# ScenarioCoverageLab behavior test report

Generated: 2026-10-18T08:03:50+00:00

Campaign seed: **20270601** · Scenarios: **17** ·
Requirements: **12** · Fleet runs: **2,120**

## Fleet summary

| Metric | Value |
|---|---|
| Total simulated distance | 143.7 miles |
| Events emitted | 13,900 |
| Telemetry samples | 161,732 |
| Simulation wall-clock | 2.53 s |
| Overall scenario pass rate | 12/17 scenarios (70.6%) |
| Time to safe stop p50 / p95 | 3.33 s / 10.45 s |
| RA handoff latency p50 / p95 | 2.92 s / 9.94 s |
| Reaction time (fault → braking) p95 | 1.53 s |
| Degraded-mode dwell p95 | 9.60 s |
| Fleet fault rate | 14,755 per 1,000 miles |
| Weighted requirement coverage | 41.94% |

## Fault rate by category

| Category | Faults | Miles | Faults / 1k miles |
|---|---:|---:|---:|
| degraded_mode | 500 | 48.2 | 10,383 |
| remote_assistance | 480 | 16.5 | 29,112 |
| sensor_fault | 660 | 54.7 | 12,076 |
| stuck_blocked | 480 | 24.4 | 19,688 |

## Scenario results

| Scenario | Title | Category | Sev | TTS p95 (s) | Handoff p95 (s) | Reaction p95 (s) | Intervention rate | Dwell p95 (s) | Result |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| BLK-001 | Construction blockage requiring remote assistance | stuck_blocked | 2 | 3.09 | 3.11 | — | 1.000 | — | PASS |
| BLK-002 | Double-parked vehicle in a narrow lane | stuck_blocked | 2 | 2.55 | 3.71 | — | — | — | PASS |
| BLK-003 | Stuck in intersection after fault | stuck_blocked | 3 | 2.84 | 4.15 | — | 1.000 | — | PASS |
| BLK-004 | Debris blockage after minor collision | stuck_blocked | 2 | 3.23 | 6.76 | — | 1.000 | — | PASS |
| DEG-001 | Compute-node restart in degraded mode | degraded_mode | 3 | 6.05 | — | — | — | 5.60 | PASS |
| DEG-002 | Redundant-brake degraded stop | degraded_mode | 3 | 7.15 | — | — | — | 6.80 | PASS |
| DEG-003 | Degraded mode after GPS loss | degraded_mode | 2 | 5.58 | — | — | — | 5.00 | PASS |
| DEG-004 | Thermal derating at highway speed | degraded_mode | 3 | 10.88 | — | — | — | 9.80 | FAIL |
| FLT-001 | Lidar dropout at speed | sensor_fault | 2 | 3.80 | — | — | 0.079 | — | PASS |
| FLT-002 | Camera blinding at highway speed | sensor_fault | 3 | 9.20 | — | — | 0.121 | — | FAIL |
| FLT-003 | IMU bias fault | sensor_fault | 2 | 3.41 | — | 0.77 | 0.169 | — | PASS |
| FLT-004 | Radar dropout in heavy rain | sensor_fault | 2 | 3.97 | — | 0.84 | 0.062 | — | PASS |
| FLT-005 | Lidar fault during a lane change | sensor_fault | 3 | 5.56 | — | — | 0.200 | — | FAIL |
| RA-001 | Failed unprotected left needing RA guidance | remote_assistance | 2 | 2.99 | 2.36 | 0.74 | — | — | PASS |
| RA-002 | RA request with slow operator response | remote_assistance | 3 | 2.69 | 11.59 | — | — | — | FAIL |
| RA-003 | RA handoff while occluded at an intersection | remote_assistance | 2 | 3.02 | 3.68 | 1.02 | — | — | PASS |
| RA-004 | RA operator unreachable timeout | remote_assistance | 3 | 2.55 | — | — | — | — | FAIL |

## Failing scenarios (measured vs threshold)

| Scenario | Metric | Measured | Threshold | Margin |
|---|---|---:|---:|---:|
| DEG-004 | time_to_safe_stop_s | 10.882 | <= 8.000 | -2.882 |
| FLT-002 | time_to_safe_stop_s | 9.197 | <= 4.000 | -5.197 |
| FLT-005 | time_to_safe_stop_s | 5.559 | <= 4.500 | -1.059 |
| RA-002 | handoff_latency_p95_s | 11.590 | <= 8.000 | -3.590 |
| RA-004 | ra_resolution_rate | 0.000 | >= 0.900 | -0.900 |

## Requirement coverage

Weighted coverage score: **41.94%** ·
Passing **5**, failing **6**,
uncovered **1** of **12** requirements.

| Scenario category | Passing / requirements | Coverage |
|---|---:|---:|
| sensor_fault | 2/4 | 50.0% |
| degraded_mode | 0/2 | 0.0% |
| stuck_blocked | 2/2 | 100.0% |
| remote_assistance | 1/3 | 33.3% |

| Requirement | Criticality | Status | Covering scenarios |
|---|---|---|---|
| REQ-BL-01 | high | covered_and_passing | BLK-001, BLK-002, BLK-003, BLK-004 |
| REQ-BL-02 | high | covered_and_passing | BLK-001, BLK-002, BLK-003, BLK-004 |
| REQ-DM-01 | high | covered_but_failing | DEG-001, DEG-002, DEG-003, DEG-004 |
| REQ-DM-02 | medium | covered_but_failing | DEG-001, DEG-002, DEG-004 |
| REQ-FP-01 | high | covered_but_failing | FLT-001, FLT-002, FLT-004 |
| REQ-FP-02 | high | covered_and_passing | FLT-001, FLT-003, FLT-004 |
| REQ-FP-03 | medium | covered_and_passing | FLT-003 |
| REQ-FP-04 | high | covered_but_failing | FLT-005 |
| REQ-RA-01 | high | covered_but_failing | RA-001, RA-002, RA-003 |
| REQ-RA-02 | high | covered_but_failing | RA-001, RA-002, RA-004 |
| REQ-RA-03 | medium | covered_and_passing | RA-001, RA-003 |
| REQ-RA-04 | low | uncovered | — |

## Figures

![Scenario pass rates](figures/pass_rate_bar.png)

![Fleet fault-rate trend](figures/fault_rate_trend.png)

![Metric distributions](figures/latency_histogram.png)

![Coverage heatmap](figures/coverage_heatmap.png)

## Provenance

- Metrics and thresholds: `artifacts/metrics_by_scenario.csv` and `artifacts/metrics.json`.
- Coverage matrix and hash: `artifacts/coverage.json` and `coverage/baseline.json`.
- Simulation logs: `data/runs.csv`, `data/events.csv`, `data/telemetry.csv`.
- All metric definitions live in `sql/*.sql` and are executed by DuckDB.
