"""SQL metric layer tests against a small, hand-computed fixture database."""

from __future__ import annotations

import pandas as pd
import pytest

from scenariolab.db import SQL_DIR, build_db, run_sql_file
from scenariolab.metrics import METRIC_FILES, compute_all
from scenariolab.simulator import EVENT_COLUMNS, RUN_COLUMNS, TELEMETRY_COLUMNS
from tests.helpers import make_requirement, make_scenario


def _fixture_frames():
    run_rows = []
    event_rows = []
    telemetry_rows = []
    for index in range(20):
        run_id = f"TST-001-R{index:04d}-S7"
        safe_stop_t = 4.2
        requests_ra = index % 2 == 0
        run_rows.append(
            {
                "run_id": run_id,
                "run_index": index,
                "scenario_id": "TST-001",
                "scenario_version": 1,
                "category": "sensor_fault",
                "severity": 2,
                "seed": 7,
                "sim_duration_s": 8.0,
                "distance_m": 100.0,
                "ended_in_safe_stop": True,
                "ra_requested": requests_ra,
                "ra_resolved": requests_ra,
                "outcome": "safe_stop_ra_resolved" if requests_ra else "safe_stop",
            }
        )
        events = [
            (1.0, "fault_injected", "test fault"),
            (1.3, "fault_detected", "detected"),
            (1.6, "braking_started", "braking"),
            (safe_stop_t, "safe_stop_reached", "stopped"),
        ]
        if requests_ra:
            events.extend(
                [
                    (4.5, "ra_requested", "assist"),
                    (6.5, "ra_operator_connected", "operator"),
                    (6.9, "ra_guidance_applied", "guidance"),
                    (7.5, "ra_resolved", "resolved"),
                ]
            )
        for sequence, (t_s, event_type, detail) in enumerate(events):
            event_rows.append(
                {
                    "event_id": f"{run_id}-E{sequence:04d}",
                    "run_id": run_id,
                    "t_s": t_s,
                    "event_type": event_type,
                    "detail": detail,
                }
            )
        for sample in range(11):
            telemetry_rows.append(
                {
                    "run_id": run_id,
                    "t_s": round(sample * 0.2, 3),
                    "speed_mps": 0.0,
                    "accel_mps2": 0.0,
                    "mode": "degraded" if sample < 10 else "nominal",
                    "sensor_health_pct": 80.0,
                }
            )
    runs = pd.DataFrame(run_rows, columns=RUN_COLUMNS)
    events = pd.DataFrame(event_rows, columns=EVENT_COLUMNS)
    telemetry = pd.DataFrame(telemetry_rows, columns=TELEMETRY_COLUMNS)
    return runs, events, telemetry


@pytest.fixture
def fixture_db(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    runs, events, telemetry = _fixture_frames()
    runs.to_csv(data_dir / "runs.csv", index=False)
    events.to_csv(data_dir / "events.csv", index=False)
    telemetry.to_csv(data_dir / "telemetry.csv", index=False)

    scenario = make_scenario(
        expectations={
            "time_to_safe_stop_s": {"op": "<=", "value": 3.2},
            "handoff_latency_p95_s": {"op": "<", "value": 2.0},
            "intervention_rate": {"op": ">=", "value": 0.5},
            "reaction_time_p95_s": {"op": ">", "value": 0.65},
            "fault_rate_per_1k_miles": {"op": ">", "value": 1000.0},
            "degraded_mode_dwell_s": {"op": "<=", "value": 2.0},
            "ra_resolution_rate": {"op": ">=", "value": 0.99},
        }
    )
    requirement = make_requirement()
    conn = build_db(data_dir, tmp_path / "fixture.duckdb", [scenario], [requirement])
    yield {"conn": conn, "scenario": scenario, "tmp": tmp_path, "data": data_dir}
    conn.close()


def _scenario_row(frame: pd.DataFrame):
    return frame[(frame["scope"] == "scenario") & (frame["scenario_id"] == "TST-001")].iloc[0]


def test_time_to_safe_stop_known_values(fixture_db):
    frame = run_sql_file(fixture_db["conn"], SQL_DIR / "time_to_safe_stop.sql")
    row = _scenario_row(frame)
    assert row["runs"] == 20
    assert row["mean_s"] == pytest.approx(3.2)
    assert row["p50_s"] == pytest.approx(3.2)
    assert row["p95_s"] == pytest.approx(3.2)
    assert row["max_s"] == pytest.approx(3.2)
    fleet = frame[frame["scope"] == "fleet"].iloc[0]
    assert fleet["p95_s"] == pytest.approx(3.2)


def test_intervention_rate_is_two_levels(fixture_db):
    frame = run_sql_file(fixture_db["conn"], SQL_DIR / "intervention_rate.sql")
    scenario = _scenario_row(frame)
    assert scenario["intervention_runs"] == 10
    assert scenario["intervention_rate"] == pytest.approx(0.5)
    category = frame[(frame["scope"] == "category")].iloc[0]
    assert category["intervention_rate"] == pytest.approx(0.5)
    fleet = frame[frame["scope"] == "fleet"].iloc[0]
    assert fleet["intervention_rate"] == pytest.approx(0.5)


def test_handoff_and_resolution_latency(fixture_db):
    frame = run_sql_file(fixture_db["conn"], SQL_DIR / "handoff_latency.sql")
    row = _scenario_row(frame)
    assert row["requests"] == 10
    assert row["connected"] == 10
    assert row["handoff_p50_s"] == pytest.approx(2.0)
    assert row["handoff_p95_s"] == pytest.approx(2.0)
    assert row["resolution_p95_s"] == pytest.approx(3.0)
    assert row["resolution_rate"] == pytest.approx(1.0)


def test_reaction_time_uses_fault_to_braking(fixture_db):
    frame = run_sql_file(fixture_db["conn"], SQL_DIR / "reaction_time.sql")
    row = _scenario_row(frame)
    assert row["detection_p95_s"] == pytest.approx(0.3)
    assert row["reaction_p50_s"] == pytest.approx(0.6)
    assert row["reaction_p95_s"] == pytest.approx(0.6)


def test_degraded_mode_dwell_from_telemetry(fixture_db):
    frame = run_sql_file(fixture_db["conn"], SQL_DIR / "degraded_mode_dwell.sql")
    row = _scenario_row(frame)
    assert row["runs_with_degraded_mode"] == 20
    assert row["p50_s"] == pytest.approx(2.0)
    assert row["p95_s"] == pytest.approx(2.0)
    assert row["max_s"] == pytest.approx(2.0)


def test_fault_rate_per_1k_miles(fixture_db):
    frame = run_sql_file(fixture_db["conn"], SQL_DIR / "fault_rate_per_1k_miles.sql")
    row = frame[frame["scope"] == "category"].iloc[0]
    assert row["faults"] == 20
    assert row["distance_miles"] == pytest.approx(2000 / 1609.344)
    assert row["fault_rate_per_1k_miles"] == pytest.approx(16093.44)


def test_scenario_pass_fail_evaluates_all_operators(fixture_db):
    frame = run_sql_file(fixture_db["conn"], SQL_DIR / "scenario_pass_fail.sql")
    assert len(frame) == 7
    by_metric = frame.set_index("metric")
    expected = {
        "time_to_safe_stop_s": True,          # <= boundary passes
        "handoff_latency_p95_s": False,       # < boundary fails
        "intervention_rate": True,            # >= boundary passes
        "reaction_time_p95_s": False,         # measured 0.6 is not > 0.65
        "fault_rate_per_1k_miles": True,
        "degraded_mode_dwell_s": True,
        "ra_resolution_rate": True,
    }
    assert by_metric["passed"].to_dict() == expected
    assert by_metric.loc["time_to_safe_stop_s", "measured_value"] == pytest.approx(3.2)
    assert by_metric.loc["handoff_latency_p95_s", "margin"] == pytest.approx(0.0)
    assert by_metric.loc["intervention_rate", "margin"] == pytest.approx(0.0)


def test_pass_fail_view_is_available_in_duckdb(fixture_db):
    row = fixture_db["conn"].execute(
        "SELECT COUNT(*) AS n, SUM(CAST(passed AS INTEGER)) AS passed "
        "FROM v_scenario_pass_fail"
    ).fetch_df().iloc[0]
    assert int(row["n"]) == 7
    assert int(row["passed"]) == 5


def test_every_metric_sql_file_executes(fixture_db):
    for name in METRIC_FILES:
        frame = run_sql_file(fixture_db["conn"], SQL_DIR / f"{name}.sql")
        assert not frame.empty, name


def test_compute_all_writes_artifacts(fixture_db):
    artifacts = fixture_db["tmp"] / "artifacts"
    result = compute_all(
        fixture_db["conn"],
        [fixture_db["scenario"]],
        artifacts_dir=artifacts,
        data_dir=fixture_db["data"],
    )
    assert (artifacts / "metrics.json").exists()
    assert (artifacts / "metrics_by_scenario.csv").exists()
    assert result["overall"]["scenarios"] == 1
    assert result["overall"]["passing_scenarios"] == 0
    assert result["overall"]["failing_scenarios"] == 1
    assert result["counts"]["runs"] == 20
    checks = result["scenario_results"][0]["checks"]
    assert checks["time_to_safe_stop_s"]["measured"] == pytest.approx(3.2)
    assert checks["handoff_latency_p95_s"]["passed"] is False
    assert set(result["scenario_results"][0]["failed_metrics"]) == {
        "handoff_latency_p95_s",
        "reaction_time_p95_s",
    }
    csv = pd.read_csv(artifacts / "metrics_by_scenario.csv")
    assert len(csv) == 7
