"""Coverage matrix, hashing, diff, and gate tests."""

from __future__ import annotations

import json

from scenariolab.coverage import (
    STATUS_FAIL,
    STATUS_PASS,
    STATUS_UNCOVERED,
    build_matrix,
    compare,
    gate,
    load_snapshot,
    write_snapshot,
)
from tests.helpers import make_requirement, make_scenario


def _library():
    req_a = make_requirement("REQ-AA-01", criticality="high")
    req_b = make_requirement("REQ-BB-01", criticality="high")
    scenario_a = make_scenario(scenario_id="SNS-001", requirement_ids=["REQ-AA-01"])
    scenario_b = make_scenario(scenario_id="SNS-002", requirement_ids=["REQ-BB-01"])
    metrics = [
        {"scenario_id": "SNS-001", "passed": True},
        {"scenario_id": "SNS-002", "passed": True},
    ]
    return [scenario_a, scenario_b], [req_a, req_b], metrics


def test_matrix_builds_requirement_statuses_and_weighted_score():
    scenarios, requirements, metrics = _library()
    matrix = build_matrix(scenarios, requirements, metrics)
    assert matrix["requirement_count"] == 2
    assert matrix["coverage_score"] == 1.0
    assert matrix["coverage_score_percent"] == 100.0
    assert matrix["requirements"]["REQ-AA-01"]["status"] == STATUS_PASS
    assert matrix["coverage_by_scenario_category"]["sensor_fault"] == {
        "requirements": 2,
        "covered": 2,
        "passing": 2,
        "coverage_pct": 100.0,
    }


def test_matrix_hash_is_stable_for_same_definitions():
    scenarios, requirements, metrics = _library()
    first = build_matrix(scenarios, requirements, metrics)
    second = build_matrix(scenarios, requirements, metrics)
    assert first["matrix_hash"] == second["matrix_hash"]
    assert first["scenario_fingerprints"] == second["scenario_fingerprints"]


def test_matrix_hash_changes_with_version_params_and_expectations():
    scenarios, requirements, metrics = _library()
    baseline = build_matrix(scenarios, requirements, metrics)

    versioned = make_scenario(
        scenario_id="SNS-001", requirement_ids=["REQ-AA-01"], version=2
    )
    assert (
        build_matrix([versioned, scenarios[1]], requirements, metrics)["matrix_hash"]
        != baseline["matrix_hash"]
    )

    changed_params = make_scenario(
        scenario_id="SNS-001",
        requirement_ids=["REQ-AA-01"],
        params={"initial_speed_mps": 12.0},
    )
    assert (
        build_matrix([changed_params, scenarios[1]], requirements, metrics)["matrix_hash"]
        != baseline["matrix_hash"]
    )

    changed_expectations = make_scenario(
        scenario_id="SNS-001",
        requirement_ids=["REQ-AA-01"],
        expectations={"time_to_safe_stop_s": {"op": "<=", "value": 5.0}},
    )
    assert (
        build_matrix([changed_expectations, scenarios[1]], requirements, metrics)[
            "matrix_hash"
        ]
        != baseline["matrix_hash"]
    )


def test_removing_scenario_marks_requirement_uncovered_and_gate_fails(capsys):
    scenarios, requirements, _ = _library()
    baseline = build_matrix(
        scenarios,
        requirements,
        [
            {"scenario_id": "SNS-001", "passed": True},
            {"scenario_id": "SNS-002", "passed": True},
        ],
    )
    current = build_matrix(
        [scenarios[0]],
        requirements,
        [{"scenario_id": "SNS-001", "passed": True}],
    )
    assert current["requirements"]["REQ-BB-01"]["status"] == STATUS_UNCOVERED
    diff = compare(baseline, current)
    assert diff["newly_uncovered"] == ["REQ-BB-01"]
    assert diff["scenarios_removed"] == ["SNS-002"]
    assert diff["coverage_score_delta"] == -0.5
    exit_code = gate(diff)
    output = capsys.readouterr().out
    assert exit_code == 1
    assert "REQ-BB-01" in output
    assert "Coverage gate: FAIL" in output


def test_failing_scenario_degrades_requirement_and_gate_fails(capsys):
    scenarios, requirements, _ = _library()
    baseline = build_matrix(
        scenarios,
        requirements,
        [
            {"scenario_id": "SNS-001", "passed": True},
            {"scenario_id": "SNS-002", "passed": True},
        ],
    )
    current = build_matrix(
        scenarios,
        requirements,
        [
            {"scenario_id": "SNS-001", "passed": True},
            {"scenario_id": "SNS-002", "passed": False},
        ],
    )
    assert current["requirements"]["REQ-BB-01"]["status"] == STATUS_FAIL
    diff = compare(baseline, current)
    assert diff["requirements_degraded"] == [
        {
            "requirement_id": "REQ-BB-01",
            "before": STATUS_PASS,
            "after": STATUS_FAIL,
        }
    ]
    assert gate(diff) == 1
    assert "REQ-BB-01" in capsys.readouterr().out


def test_score_drop_alone_fails_gate_but_allow_drop_can_pass(capsys):
    scenarios, requirements, metrics = _library()
    baseline = build_matrix(scenarios, requirements, metrics)
    extra = make_requirement("REQ-CC-01", criticality="high")
    current = build_matrix(scenarios, requirements + [extra], metrics)
    diff = compare(baseline, current)
    assert diff["requirements_degraded"] == []
    assert diff["coverage_score_delta"] < 0
    assert gate(diff) == 1
    capsys.readouterr()
    assert gate(diff, allow_drop=0.5) == 0
    assert "Coverage gate: PASS" in capsys.readouterr().out


def test_uncovered_requirement_is_visible():
    scenarios, requirements, metrics = _library()
    extra = make_requirement("REQ-CC-01", criticality="low")
    matrix = build_matrix(scenarios, requirements + [extra], metrics)
    assert matrix["requirements"]["REQ-CC-01"]["status"] == STATUS_UNCOVERED
    assert matrix["uncovered_count"] == 1
    assert matrix["failing_count"] == 0


def test_snapshot_round_trip(tmp_path):
    scenarios, requirements, metrics = _library()
    matrix = build_matrix(scenarios, requirements, metrics)
    written = write_snapshot(
        matrix,
        artifacts_dir=tmp_path / "artifacts",
        baseline_path=tmp_path / "coverage" / "baseline.json",
    )
    assert (tmp_path / "artifacts" / "coverage.json").exists()
    loaded = load_snapshot(written["baseline"])
    assert loaded is not None
    assert loaded["matrix_hash"] == matrix["matrix_hash"]
    payload = json.loads((tmp_path / "artifacts" / "coverage.json").read_text())
    assert payload["coverage_score"] == 1.0


def test_gate_passes_when_nothing_changed(capsys):
    scenarios, requirements, metrics = _library()
    matrix = build_matrix(scenarios, requirements, metrics)
    diff = compare(matrix, matrix)
    assert diff["has_regression"] is False
    assert gate(diff) == 0
    assert "No coverage or definition changes detected." in capsys.readouterr().out


def test_scenario_change_without_status_change_reports_definition_change(capsys):
    scenarios, requirements, metrics = _library()
    baseline = build_matrix(scenarios, requirements, metrics)
    changed = make_scenario(
        scenario_id="SNS-001", requirement_ids=["REQ-AA-01"], version=2
    )
    current = build_matrix([changed, scenarios[1]], requirements, metrics)
    diff = compare(baseline, current)
    assert diff["definitions_changed"] is True
    assert diff["scenarios_changed"] == ["SNS-001"]
    assert gate(diff) == 0
    assert "Scenario definitions changed: SNS-001" in capsys.readouterr().out
