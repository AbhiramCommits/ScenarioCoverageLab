"""Scenario and requirement schema validation tests."""

from __future__ import annotations

import pytest
import yaml

from scenariolab.scenarios import (
    ScenarioValidationError,
    load_requirements,
    load_scenarios,
)
from scenariolab.schema import Expectation
from tests.helpers import (
    make_requirement,
    scenario_data,
    write_requirements_file,
    write_scenario_files,
)


def _library(tmp_path, scenarios, requirements=None):
    requirements = requirements or [make_requirement()]
    requirements_path = write_requirements_file(tmp_path / "requirements.yaml", requirements)
    scenarios_dir = write_scenario_files(tmp_path / "scenarios", scenarios)
    return scenarios_dir, requirements_path, requirements


def test_load_valid_scenario_library(tmp_path):
    scenarios_dir, _, requirements = _library(tmp_path, [scenario_data()])
    scenarios = load_scenarios(scenarios_dir, requirements)
    assert len(scenarios) == 1
    scenario = scenarios[0]
    assert scenario.id == "TST-001"
    assert scenario.category == "sensor_fault"
    assert scenario.params["initial_speed_mps"] == 10.0
    assert scenario.expectations["time_to_safe_stop_s"].op == "<="
    assert scenario.source_file.endswith(".yaml")


def test_scenario_list_document_is_supported(tmp_path):
    requirements = [make_requirement(), make_requirement("REQ-TS-02")]
    second = scenario_data("TST-002", requirement_ids=["REQ-TS-02"])
    requirements_path = write_requirements_file(tmp_path / "requirements.yaml", requirements)
    scenarios_dir = tmp_path / "scenarios"
    scenarios_dir.mkdir()
    (scenarios_dir / "library.yaml").write_text(
        yaml.safe_dump({"scenarios": [scenario_data(), second]}), encoding="utf-8"
    )
    scenarios = load_scenarios(scenarios_dir, requirements_path)
    assert [scenario.id for scenario in scenarios] == ["TST-001", "TST-002"]


def test_unknown_category_is_reported(tmp_path):
    data = scenario_data()
    data["category"] = "sensor_failure"
    scenarios_dir, _, requirements = _library(tmp_path, [data])
    with pytest.raises(ScenarioValidationError, match="category"):
        load_scenarios(scenarios_dir, requirements)


def test_missing_expectations_is_reported(tmp_path):
    data = scenario_data()
    del data["expectations"]
    scenarios_dir, _, requirements = _library(tmp_path, [data])
    with pytest.raises(ScenarioValidationError, match="expectations must be a non-empty mapping"):
        load_scenarios(scenarios_dir, requirements)


def test_invalid_threshold_operator_is_reported(tmp_path):
    data = scenario_data(expectations={"time_to_safe_stop_s": {"op": "=<", "value": 4.0}})
    scenarios_dir, _, requirements = _library(tmp_path, [data])
    with pytest.raises(ScenarioValidationError, match="op must be one of"):
        load_scenarios(scenarios_dir, requirements)


def test_non_numeric_threshold_is_reported(tmp_path):
    data = scenario_data(expectations={"time_to_safe_stop_s": {"op": "<=", "value": "fast"}})
    scenarios_dir, _, requirements = _library(tmp_path, [data])
    with pytest.raises(ScenarioValidationError, match="finite number"):
        load_scenarios(scenarios_dir, requirements)


def test_unknown_expectation_metric_is_reported(tmp_path):
    data = scenario_data(expectations={"stopping_power": {"op": "<=", "value": 1.0}})
    scenarios_dir, _, requirements = _library(tmp_path, [data])
    with pytest.raises(ScenarioValidationError, match="unknown expectation metric"):
        load_scenarios(scenarios_dir, requirements)


def test_duplicate_scenario_ids_are_reported(tmp_path):
    first = scenario_data("TST-001")
    second = scenario_data("TST-001")
    scenarios_dir, _, requirements = _library(tmp_path, [first, second])
    with pytest.raises(ScenarioValidationError, match="duplicate scenario id TST-001"):
        load_scenarios(scenarios_dir, requirements)


def test_unknown_requirement_id_is_reported(tmp_path):
    data = scenario_data(requirement_ids=["REQ-NO-99"])
    scenarios_dir, _, requirements = _library(tmp_path, [data])
    with pytest.raises(ScenarioValidationError, match="unknown requirement id REQ-NO-99"):
        load_scenarios(scenarios_dir, requirements)


def test_invalid_severity_runs_and_version_are_reported(tmp_path):
    data = scenario_data()
    data["severity"] = 7
    data["runs"] = 0
    data["version"] = 0
    scenarios_dir, _, requirements = _library(tmp_path, [data])
    with pytest.raises(ScenarioValidationError) as excinfo:
        load_scenarios(scenarios_dir, requirements)
    message = str(excinfo.value)
    assert "severity must be an integer" in message
    assert "runs must be a positive integer" in message
    assert "version must be a positive integer" in message


def test_unknown_param_is_reported(tmp_path):
    data = scenario_data()
    data["params"]["turbo_mode"] = True
    scenarios_dir, _, requirements = _library(tmp_path, [data])
    with pytest.raises(ScenarioValidationError, match="unknown param 'turbo_mode'"):
        load_scenarios(scenarios_dir, requirements)


def test_invalid_yaml_syntax_has_readable_error(tmp_path):
    requirements = [make_requirement()]
    requirements_path = write_requirements_file(tmp_path / "requirements.yaml", requirements)
    scenarios_dir = tmp_path / "scenarios"
    scenarios_dir.mkdir()
    (scenarios_dir / "broken.yaml").write_text("id: [unterminated\n", encoding="utf-8")
    with pytest.raises(ScenarioValidationError, match="invalid YAML"):
        load_scenarios(scenarios_dir, requirements_path)


def test_duplicate_requirement_ids_are_reported(tmp_path):
    requirements = [make_requirement("REQ-TS-01"), make_requirement("REQ-TS-01")]
    path = write_requirements_file(tmp_path / "requirements.yaml", requirements)
    with pytest.raises(ScenarioValidationError, match="duplicate requirement id REQ-TS-01"):
        load_requirements(path)


def test_invalid_requirement_criticality_is_reported(tmp_path):
    requirement = make_requirement(criticality="urgent")
    path = write_requirements_file(tmp_path / "requirements.yaml", [requirement])
    with pytest.raises(ScenarioValidationError, match="criticality"):
        load_requirements(path)


def test_actual_catalog_loads():
    from scenariolab.scenarios import DEFAULT_REQUIREMENTS, DEFAULT_SCENARIO_DIR

    requirements = load_requirements(DEFAULT_REQUIREMENTS)
    scenarios = load_scenarios(DEFAULT_SCENARIO_DIR, requirements)
    assert len(scenarios) >= 14
    assert len(requirements) >= 10
    assert {scenario.category for scenario in scenarios} == {
        "sensor_fault",
        "degraded_mode",
        "stuck_blocked",
        "remote_assistance",
    }


@pytest.mark.parametrize(
    ("op", "threshold", "measured", "expected"),
    [
        ("<=", 3.2, 3.2, True),
        ("<=", 3.2, 3.3, False),
        ("<", 3.2, 3.1, True),
        ("<", 3.2, 3.2, False),
        (">=", 3.2, 3.2, True),
        (">=", 3.2, 3.1, False),
        (">", 3.2, 3.3, True),
        (">", 3.2, 3.2, False),
    ],
)
def test_expectation_operators(op, threshold, measured, expected):
    assert Expectation(op=op, value=threshold).evaluate(measured) is expected
