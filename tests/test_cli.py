"""End-to-end CLI smoke tests on isolated tiny scenario libraries."""

from __future__ import annotations

from pathlib import Path

import yaml

from scenariolab.cli import main
from scenariolab.scenarios import (
    DEFAULT_REQUIREMENTS,
    DEFAULT_SCENARIO_DIR,
    load_requirements,
    load_scenarios,
)
from tests.helpers import make_requirement, make_scenario, write_requirements_file


def test_validate_full_library(capsys):
    exit_code = main(
        [
            "validate",
            "--scenarios-dir",
            str(DEFAULT_SCENARIO_DIR),
            "--requirements",
            str(DEFAULT_REQUIREMENTS),
        ]
    )
    output = capsys.readouterr().out
    assert exit_code == 0
    assert "Loaded 17 scenarios and 12 requirements." in output
    assert "2120 planned fleet runs" in output


def test_validate_reports_corrupt_yaml(tmp_path, capsys):
    requirements = [make_requirement()]
    requirements_path = write_requirements_file(tmp_path / "requirements.yaml", requirements)
    scenarios_dir = tmp_path / "scenarios"
    scenarios_dir.mkdir()
    data = make_scenario().to_dict()
    data["category"] = "not_a_category"
    (scenarios_dir / "bad.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")

    exit_code = main(
        [
            "validate",
            "--scenarios-dir",
            str(scenarios_dir),
            "--requirements",
            str(requirements_path),
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "VALIDATION FAILED" in captured.err
    assert "not_a_category" in captured.err


def _tiny_library(tmp_path):
    requirement = make_requirement()
    second_requirement = make_requirement("REQ-TS-02")
    requirements_path = write_requirements_file(
        tmp_path / "requirements.yaml", [requirement, second_requirement]
    )
    scenarios_dir = tmp_path / "scenarios"
    scenarios_dir.mkdir()
    scenario = make_scenario(
        runs=4,
        expectations={"time_to_safe_stop_s": {"op": "<=", "value": 10.0}},
    )
    second = make_scenario(
        scenario_id="TST-002",
        requirement_ids=["REQ-TS-02"],
        runs=3,
        expectations={"time_to_safe_stop_s": {"op": "<=", "value": 10.0}},
    )
    scenario_path = scenarios_dir / "TST-001.yaml"
    scenario_path.write_text(yaml.safe_dump(scenario.to_dict()), encoding="utf-8")
    (scenarios_dir / "TST-002.yaml").write_text(
        yaml.safe_dump(second.to_dict()), encoding="utf-8"
    )
    return requirements_path, scenarios_dir, scenario_path


def _all_args(tmp_path, requirements_path, scenarios_dir):
    return [
        "all",
        "--scenarios-dir",
        str(scenarios_dir),
        "--requirements",
        str(requirements_path),
        "--seed",
        "424242",
        "--out",
        str(tmp_path / "data"),
        "--data-dir",
        str(tmp_path / "data"),
        "--db-path",
        str(tmp_path / "data" / "test.duckdb"),
        "--artifacts-dir",
        str(tmp_path / "artifacts"),
        "--baseline",
        str(tmp_path / "coverage" / "baseline.json"),
    ]


def test_all_subcommand_runs_end_to_end(tmp_path, capsys):
    requirements_path, scenarios_dir, _ = _tiny_library(tmp_path)
    exit_code = main(_all_args(tmp_path, requirements_path, scenarios_dir))
    output = capsys.readouterr().out
    assert exit_code == 0, output
    assert "All stages completed successfully." in output

    data_dir = tmp_path / "data"
    assert (data_dir / "runs.csv").exists()
    assert (data_dir / "events.csv").exists()
    assert (data_dir / "telemetry.csv").exists()
    assert (data_dir / "test.duckdb").exists()

    artifacts = tmp_path / "artifacts"
    assert (artifacts / "metrics.json").exists()
    assert (artifacts / "metrics_by_scenario.csv").exists()
    assert (artifacts / "coverage.json").exists()
    assert (artifacts / "report.md").exists()
    for figure in (
        "pass_rate_bar.png",
        "fault_rate_trend.png",
        "latency_histogram.png",
        "coverage_heatmap.png",
    ):
        assert (artifacts / figure).exists()

    baseline = tmp_path / "coverage" / "baseline.json"
    assert baseline.exists()
    report = (artifacts / "report.md").read_text(encoding="utf-8")
    assert "424242" in report
    assert "Weighted coverage score" in report


def test_all_is_repeatable_and_coverage_check_is_green(tmp_path, capsys):
    requirements_path, scenarios_dir, _ = _tiny_library(tmp_path)
    assert main(_all_args(tmp_path, requirements_path, scenarios_dir)) == 0
    capsys.readouterr()
    assert main(_all_args(tmp_path, requirements_path, scenarios_dir)) == 0
    output = capsys.readouterr().out
    assert "Coverage gate: PASS" in output


def test_coverage_check_fails_after_scenario_removal(tmp_path, capsys):
    requirements_path, scenarios_dir, scenario_path = _tiny_library(tmp_path)
    assert main(_all_args(tmp_path, requirements_path, scenarios_dir)) == 0
    capsys.readouterr()

    scenario_path.unlink()
    exit_code = main(
        [
            "coverage",
            "--check",
            "--scenarios-dir",
            str(scenarios_dir),
            "--requirements",
            str(requirements_path),
            "--data-dir",
            str(tmp_path / "data"),
            "--db-path",
            str(tmp_path / "data" / "test.duckdb"),
            "--artifacts-dir",
            str(tmp_path / "artifacts"),
            "--baseline",
            str(tmp_path / "coverage" / "baseline.json"),
        ]
    )
    output = capsys.readouterr().out
    assert exit_code == 1
    assert "REQ-TS-01" in output
    assert "Coverage gate: FAIL" in output


def test_loaded_tiny_library_is_valid(tmp_path):
    requirements_path, scenarios_dir, _ = _tiny_library(tmp_path)
    requirements = load_requirements(requirements_path)
    scenarios = load_scenarios(scenarios_dir, requirements)
    assert [scenario.id for scenario in scenarios] == ["TST-001", "TST-002"]
    assert Path(scenarios_dir).is_dir()
