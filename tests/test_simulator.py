"""Determinism, physics sanity, and event-contract tests for the simulator."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace

import pytest

from scenariolab.scenarios import (
    DEFAULT_REQUIREMENTS,
    DEFAULT_SCENARIO_DIR,
    load_requirements,
    load_scenarios,
)
from scenariolab.simulator import derive_run_seed, simulate_fleet, simulate_run

CORE_EVENTS = {"fault_injected", "fault_detected", "braking_started", "safe_stop_reached"}


@pytest.fixture(scope="module")
def library():
    requirements = load_requirements(DEFAULT_REQUIREMENTS)
    return load_scenarios(DEFAULT_SCENARIO_DIR, requirements)


def _log_hash(log) -> str:
    payload = json.dumps(
        {"run": log.run, "events": log.events, "telemetry": log.telemetry},
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def test_same_seed_produces_identical_run_log(library):
    scenario = next(item for item in library if item.id == "FLT-001")
    first = simulate_run(scenario, run_index=3, seed=20270601)
    second = simulate_run(scenario, run_index=3, seed=20270601)
    assert _log_hash(first) == _log_hash(second)
    assert first.events == second.events
    assert first.telemetry == second.telemetry


def test_different_seed_produces_different_run_log(library):
    scenario = next(item for item in library if item.id == "FLT-001")
    first = simulate_run(scenario, run_index=3, seed=20270601)
    second = simulate_run(scenario, run_index=3, seed=20270602)
    assert _log_hash(first) != _log_hash(second)


def test_run_seed_derivation_is_stable_and_distinct():
    assert derive_run_seed(1, "FLT-001", 0) == derive_run_seed(1, "FLT-001", 0)
    assert derive_run_seed(1, "FLT-001", 0) != derive_run_seed(1, "FLT-001", 1)
    assert derive_run_seed(2, "FLT-001", 0) != derive_run_seed(1, "FLT-001", 0)
    assert 0 <= derive_run_seed(20270601, "RA-004", 119) < 2**64


def test_physics_sanity_across_scenarios(library):
    for scenario in library:
        for run_index in (0, 5, 17):
            log = simulate_run(scenario, run_index, seed=9)
            telemetry = log.telemetry
            speeds = [row[2] for row in telemetry]
            accelerations = [row[3] for row in telemetry]
            assert min(speeds) >= 0.0, scenario.id
            assert max(speeds) <= scenario.params["initial_speed_mps"] + 0.1, scenario.id
            decel_limit = float(scenario.params.get("decel_limit_mps2", 8.0))
            assert min(accelerations) >= -(decel_limit + 0.6), scenario.id
            assert max(accelerations) <= 1.6, scenario.id
            assert log.run["distance_m"] > 0
            assert log.run["ended_in_safe_stop"] is True
            assert 0.0 <= min(row[5] for row in telemetry) <= 100.0


def test_safe_stop_event_matches_zero_speed(library):
    for scenario in library:
        log = simulate_run(scenario, 0, seed=11)
        stop_event = next(
            event for event in log.events if event["event_type"] == "safe_stop_reached"
        )
        at_or_after = [row for row in log.telemetry if row[1] >= stop_event["t_s"]]
        assert at_or_after, scenario.id
        assert at_or_after[0][2] <= 0.01, scenario.id


def test_every_scenario_emits_core_event_types(library):
    for scenario in library:
        log = simulate_run(scenario, 0, seed=20270601)
        event_types = {event["event_type"] for event in log.events}
        assert CORE_EVENTS <= event_types, scenario.id
        times = [event["t_s"] for event in log.events]
        assert times == sorted(times), scenario.id


def test_ra_scenarios_always_request_remote_assistance(library):
    for scenario in library:
        if scenario.category != "remote_assistance" and scenario.behavior != "blocked_ra":
            continue
        for run_index in range(4):
            log = simulate_run(scenario, run_index, seed=20270601)
            types = {event["event_type"] for event in log.events}
            assert log.run["ra_requested"] is True, scenario.id
            assert "ra_requested" in types, scenario.id


def test_blocked_scenarios_clear_and_resolve(library):
    for scenario in library:
        if scenario.behavior != "blocked_ra":
            continue
        log = simulate_run(scenario, 0, seed=5)
        types = {event["event_type"] for event in log.events}
        assert {"blockage_cleared", "ra_resolved"} <= types
        assert log.run["outcome"] == "blocked_resolved"


def test_timeout_scenario_holds_without_operator(library):
    scenario = next(item for item in library if item.behavior == "timeout_hold")
    log = simulate_run(scenario, 0, seed=5)
    types = {event["event_type"] for event in log.events}
    assert "timeout" in types
    assert "ra_operator_connected" not in types
    assert log.run["ra_resolved"] is False
    assert log.run["outcome"] == "timeout_hold"


def test_degraded_scenarios_enter_degraded_mode(library):
    for scenario in library:
        if scenario.category != "degraded_mode":
            continue
        log = simulate_run(scenario, 0, seed=5)
        types = {event["event_type"] for event in log.events}
        assert "degraded_mode_entered" in types


def test_fleet_logs_are_byte_reproducible(tmp_path, library):
    subset = [
        replace(next(item for item in library if item.id == "FLT-001"), runs=3),
        replace(next(item for item in library if item.id == "BLK-001"), runs=3),
    ]
    first = simulate_fleet(subset, seed=1234, out_dir=tmp_path / "first", verbose=False)
    second = simulate_fleet(subset, seed=1234, out_dir=tmp_path / "second", verbose=False)
    third = simulate_fleet(subset, seed=9999, out_dir=tmp_path / "third", verbose=False)
    assert first["log_sha256"] == second["log_sha256"]
    assert first["log_sha256"] != third["log_sha256"]
    assert first["runs"] == 6
    assert first["total_distance_m"] > 0
