"""Command line interface for ScenarioCoverageLab."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .scenarios import (
    DEFAULT_REQUIREMENTS,
    DEFAULT_SCENARIO_DIR,
    REPO_ROOT,
    ScenarioValidationError,
    load_requirements,
    load_scenarios,
    scenario_summary,
)


def _common_paths(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--scenarios-dir",
        type=Path,
        default=DEFAULT_SCENARIO_DIR,
        help="directory containing scenario YAML files",
    )
    parser.add_argument(
        "--requirements",
        type=Path,
        default=DEFAULT_REQUIREMENTS,
        help="requirement catalog YAML",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m scenariolab.cli",
        description="Off-nominal AV behavior test framework: scenarios -> simulation -> SQL metrics -> coverage gate.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser("validate", help="validate the scenario library and requirement catalog")
    _common_paths(validate)

    simulate = subparsers.add_parser("simulate", help="run the deterministic off-nominal fleet simulation")
    _common_paths(simulate)
    simulate.add_argument("--seed", type=int, default=20270601)
    simulate.add_argument("--out", type=Path, default=REPO_ROOT / "data")

    metrics = subparsers.add_parser("metrics", help="build DuckDB and compute SQL behavior metrics")
    _common_paths(metrics)
    metrics.add_argument("--data-dir", type=Path, default=REPO_ROOT / "data")
    metrics.add_argument("--db-path", type=Path, default=REPO_ROOT / "data" / "scenariolab.duckdb")
    metrics.add_argument("--artifacts-dir", type=Path, default=REPO_ROOT / "artifacts")

    coverage = subparsers.add_parser("coverage", help="build the requirement coverage matrix")
    _common_paths(coverage)
    coverage.add_argument("--data-dir", type=Path, default=REPO_ROOT / "data")
    coverage.add_argument("--db-path", type=Path, default=REPO_ROOT / "data" / "scenariolab.duckdb")
    coverage.add_argument("--artifacts-dir", type=Path, default=REPO_ROOT / "artifacts")
    coverage.add_argument("--baseline", type=Path, default=REPO_ROOT / "coverage" / "baseline.json")
    coverage.add_argument("--write-baseline", action="store_true")
    coverage.add_argument("--check", action="store_true")
    coverage.add_argument(
        "--allow-drop",
        type=float,
        default=0.0,
        help="allowed weighted coverage-score drop as a fraction (0.0 = no drop)",
    )

    report = subparsers.add_parser("report", help="write Markdown report and PNG charts")
    _common_paths(report)
    report.add_argument("--data-dir", type=Path, default=REPO_ROOT / "data")
    report.add_argument("--db-path", type=Path, default=REPO_ROOT / "data" / "scenariolab.duckdb")
    report.add_argument("--artifacts-dir", type=Path, default=REPO_ROOT / "artifacts")

    run_all = subparsers.add_parser("all", help="validate -> simulate -> metrics -> coverage gate -> report")
    _common_paths(run_all)
    run_all.add_argument("--seed", type=int, default=20270601)
    run_all.add_argument("--out", type=Path, default=REPO_ROOT / "data")
    run_all.add_argument("--data-dir", type=Path, default=REPO_ROOT / "data")
    run_all.add_argument("--db-path", type=Path, default=REPO_ROOT / "data" / "scenariolab.duckdb")
    run_all.add_argument("--artifacts-dir", type=Path, default=REPO_ROOT / "artifacts")
    run_all.add_argument("--baseline", type=Path, default=REPO_ROOT / "coverage" / "baseline.json")
    run_all.add_argument("--allow-drop", type=float, default=0.0)

    return parser


def cmd_validate(args: argparse.Namespace) -> int:
    try:
        requirements = load_requirements(args.requirements)
        scenarios = load_scenarios(args.scenarios_dir, requirements)
    except ScenarioValidationError as exc:
        print(f"VALIDATION FAILED\n{exc}", file=sys.stderr)
        return 1
    print(f"Loaded {len(scenarios)} scenarios and {len(requirements)} requirements.")
    print(scenario_summary(scenarios))
    req_ids = {req.id for req in requirements}
    covered = {rid for scenario in scenarios for rid in scenario.requirement_ids}
    print(f"Requirements referenced by scenarios: {len(covered & req_ids)}/{len(req_ids)}")
    return 0


def cmd_simulate(args: argparse.Namespace) -> int:
    from .simulator import simulate_fleet

    try:
        requirements = load_requirements(args.requirements)
        scenarios = load_scenarios(args.scenarios_dir, requirements)
    except ScenarioValidationError as exc:
        print(f"VALIDATION FAILED\n{exc}", file=sys.stderr)
        return 1
    print(f"Loaded {len(scenarios)} scenarios; simulating with seed {args.seed}.")
    simulate_fleet(scenarios, seed=args.seed, out_dir=args.out)
    return 0


def cmd_metrics(args: argparse.Namespace) -> int:
    from .db import build_db
    from .metrics import compute_all, format_summary

    try:
        requirements = load_requirements(args.requirements)
        scenarios = load_scenarios(args.scenarios_dir, requirements)
    except ScenarioValidationError as exc:
        print(f"VALIDATION FAILED\n{exc}", file=sys.stderr)
        return 1

    db = build_db(args.data_dir, args.db_path, scenarios, requirements)
    try:
        result = compute_all(
            db, scenarios, artifacts_dir=args.artifacts_dir, data_dir=args.data_dir
        )
    finally:
        db.close()
    print(format_summary(result))
    print()
    print(f"Wrote {args.artifacts_dir / 'metrics.json'}")
    print(f"Wrote {args.artifacts_dir / 'metrics_by_scenario.csv'}")
    return 0


def cmd_coverage(args: argparse.Namespace) -> int:
    from .coverage import (
        build_matrix,
        compare,
        format_matrix,
        gate,
        load_snapshot,
        publish_to_db,
        write_snapshot,
    )
    from .db import build_db
    from .metrics import load_scenario_results

    try:
        requirements = load_requirements(args.requirements)
        scenarios = load_scenarios(args.scenarios_dir, requirements)
    except ScenarioValidationError as exc:
        print(f"VALIDATION FAILED\n{exc}", file=sys.stderr)
        return 1

    db = build_db(args.data_dir, args.db_path, scenarios, requirements)
    try:
        scenario_results = load_scenario_results(db, scenarios)
        matrix = build_matrix(scenarios, requirements, scenario_results)
        publish_to_db(db, matrix)
    finally:
        db.close()

    print(format_matrix(matrix))
    written = write_snapshot(
        matrix,
        artifacts_dir=args.artifacts_dir,
        baseline_path=args.baseline if args.write_baseline else None,
    )
    print(f"Wrote {written['artifact']}")
    if "baseline" in written:
        print(f"Wrote baseline {written['baseline']}")

    if not args.check:
        return 0

    baseline = load_snapshot(args.baseline)
    if baseline is None:
        written = write_snapshot(
            matrix,
            artifacts_dir=args.artifacts_dir,
            baseline_path=args.baseline,
        )
        print(f"No baseline found; wrote initial baseline {written['baseline']}.")
        return 0

    diff = compare(baseline, matrix)
    return gate(diff, allow_drop=args.allow_drop)


def cmd_report(args: argparse.Namespace) -> int:
    from .db import build_db
    from .report import write_report

    try:
        requirements = load_requirements(args.requirements)
        scenarios = load_scenarios(args.scenarios_dir, requirements)
    except ScenarioValidationError as exc:
        print(f"VALIDATION FAILED\n{exc}", file=sys.stderr)
        return 1

    db = build_db(args.data_dir, args.db_path, scenarios, requirements)
    try:
        result = write_report(
            db,
            scenarios,
            requirements,
            artifacts_dir=args.artifacts_dir,
            data_dir=args.data_dir,
        )
    finally:
        db.close()
    print(f"Wrote {result['report']}")
    for name, path in result["figures"].items():
        print(f"Wrote {path} ({name})")
    return 0


def cmd_all(args: argparse.Namespace) -> int:
    stages = [
        ("1/5 validate", cmd_validate),
        ("2/5 simulate", cmd_simulate),
        ("3/5 metrics", cmd_metrics),
        ("4/5 coverage --check", cmd_coverage),
        ("5/5 report", cmd_report),
    ]
    args.check = True
    args.write_baseline = False
    for label, command in stages:
        print(f"\n=== {label} ===")
        code = command(args)
        if code != 0:
            print(f"Stage failed: {label} (exit {code})", file=sys.stderr)
            return code
    print("\nAll stages completed successfully.")
    return 0


COMMANDS = {
    "validate": cmd_validate,
    "simulate": cmd_simulate,
    "metrics": cmd_metrics,
    "coverage": cmd_coverage,
    "report": cmd_report,
    "all": cmd_all,
}


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return COMMANDS[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
