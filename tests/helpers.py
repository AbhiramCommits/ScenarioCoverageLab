"""Shared test factories for ScenarioCoverageLab."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import yaml

from scenariolab.schema import Requirement, Scenario, validate_scenario_dict


def make_requirement(
    requirement_id: str = "REQ-TS-01",
    criticality: str = "high",
    category: str = "test",
    text: str | None = None,
) -> Requirement:
    return Requirement(
        id=requirement_id,
        text=text or f"Test requirement {requirement_id}",
        category=category,
        criticality=criticality,
    )


def scenario_data(
    scenario_id: str = "TST-001",
    requirement_ids: list[str] | None = None,
    version: int = 1,
    runs: int = 5,
    expectations: dict[str, dict[str, Any]] | None = None,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    default_params = {
        "initial_speed_mps": 10.0,
        "fault_onset_s": 2.0,
        "behavior": "safe_stop",
        "fault_type": "lidar_dropout",
        "detect_delay_s": 0.2,
        "reaction_delay_s": 0.2,
        "decel_limit_mps2": 6.0,
        "road_friction": 0.9,
        "p_ra": 0.0,
    }
    if params:
        default_params.update(params)
    return {
        "id": scenario_id,
        "title": f"Test scenario {scenario_id}",
        "category": "sensor_fault",
        "description": "A synthetic scenario used by the automated test suite.",
        "severity": 2,
        "requirement_ids": requirement_ids or ["REQ-TS-01"],
        "params": default_params,
        "expectations": expectations
        or {"time_to_safe_stop_s": {"op": "<=", "value": 6.0}},
        "runs": runs,
        "version": version,
    }


def make_scenario(**kwargs: Any) -> Scenario:
    data = scenario_data(**kwargs)
    scenario, problems = validate_scenario_dict(data, source="factory")
    if scenario is None:
        raise AssertionError(f"invalid test scenario: {problems}")
    assert isinstance(scenario, Scenario)
    return scenario


def write_requirements_file(path, requirements: list[Requirement]):
    payload = {
        "requirements": [
            {
                "id": requirement.id,
                "text": requirement.text,
                "category": requirement.category,
                "criticality": requirement.criticality,
            }
            for requirement in requirements
        ]
    }
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return path


def write_scenario_files(directory, scenarios: list[dict[str, Any]]):
    directory.mkdir(parents=True, exist_ok=True)
    for index, data in enumerate(scenarios):
        path = directory / f"scenario_{index}.yaml"
        path.write_text(yaml.safe_dump(deepcopy(data), sort_keys=False), encoding="utf-8")
    return directory
