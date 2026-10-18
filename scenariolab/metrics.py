"""Compute and persist the SQL metric layer.

All metric definitions live in ``sql/*.sql``; this module only orchestrates
queries, evaluates threshold margins, and writes presentation artifacts.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from .db import SQL_DIR, run_sql_file
from .scenarios import REPO_ROOT, Scenario
from .simulator import load_simulation_summary

METRIC_FILES = (
    "intervention_rate",
    "time_to_safe_stop",
    "handoff_latency",
    "reaction_time",
    "fault_rate_per_1k_miles",
    "degraded_mode_dwell",
    "scenario_pass_fail",
)

DEFAULT_ARTIFACTS_DIR = REPO_ROOT / "artifacts"


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int,)):
        return int(value)
    if isinstance(value, float):
        return None if math.isnan(value) or math.isinf(value) else round(float(value), 6)
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(value, "item"):
        return _jsonable(value.item())
    return value


def _records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    return [_jsonable(record) for record in frame.to_dict(orient="records")]


def _scope_row(frame: pd.DataFrame, scope: str) -> dict[str, Any]:
    rows = frame[frame["scope"] == scope]
    if rows.empty:
        return {}
    return _jsonable(rows.iloc[0].to_dict())


def _build_scenario_results(
    pass_fail: pd.DataFrame, scenarios: list[Scenario]
) -> list[dict[str, Any]]:
    scenario_by_id = {scenario.id: scenario for scenario in scenarios}
    scenario_results: list[dict[str, Any]] = []
    for scenario_id in sorted(pass_fail["scenario_id"].unique()):
        rows = pass_fail[pass_fail["scenario_id"] == scenario_id]
        scenario = scenario_by_id.get(str(scenario_id))
        checks: dict[str, Any] = {}
        for row in rows.to_dict(orient="records"):
            checks[str(row["metric"])] = {
                "measured": _jsonable(row["measured_value"]),
                "op": str(row["op"]),
                "threshold": _jsonable(row["threshold_value"]),
                "passed": bool(row["passed"]),
                "margin": _jsonable(row["margin"]),
            }
        failed = [metric for metric, check in checks.items() if not check["passed"]]
        scenario_results.append(
            {
                "scenario_id": str(scenario_id),
                "title": scenario.title if scenario else "",
                "category": scenario.category if scenario else "",
                "severity": scenario.severity if scenario else None,
                "version": scenario.version if scenario else None,
                "passed": not failed,
                "failed_metrics": failed,
                "checks": checks,
            }
        )
    return scenario_results


def load_scenario_results(
    conn: duckdb.DuckDBPyConnection, scenarios: list[Scenario]
) -> list[dict[str, Any]]:
    """Evaluate scenario thresholds without rewriting metric artifacts."""
    pass_fail = run_sql_file(conn, SQL_DIR / "scenario_pass_fail.sql")
    return _build_scenario_results(pass_fail, scenarios)


def compute_all(
    conn: duckdb.DuckDBPyConnection,
    scenarios: list[Scenario],
    artifacts_dir: str | Path = DEFAULT_ARTIFACTS_DIR,
    data_dir: str | Path = REPO_ROOT / "data",
) -> dict[str, Any]:
    """Run every metric SQL file and write metrics.json + metrics_by_scenario.csv."""
    artifacts_dir = Path(artifacts_dir)
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    metric_tables: dict[str, pd.DataFrame] = {}
    for name in METRIC_FILES:
        metric_tables[name] = run_sql_file(conn, SQL_DIR / f"{name}.sql")

    pass_fail = metric_tables["scenario_pass_fail"]
    scenario_results = _build_scenario_results(pass_fail, scenarios)

    passing = [result for result in scenario_results if result["passed"]]
    failing = [result for result in scenario_results if not result["passed"]]
    overall_pass_rate = len(passing) / len(scenario_results) if scenario_results else 0.0

    fleet = {
        "time_to_safe_stop_s": _scope_row(metric_tables["time_to_safe_stop"], "fleet"),
        "handoff_latency": _scope_row(metric_tables["handoff_latency"], "fleet"),
        "reaction_time": _scope_row(metric_tables["reaction_time"], "fleet"),
        "intervention_rate": _scope_row(metric_tables["intervention_rate"], "fleet"),
        "degraded_mode_dwell_s": _scope_row(metric_tables["degraded_mode_dwell"], "fleet"),
    }
    fault_rows = metric_tables["fault_rate_per_1k_miles"]
    fleet["fault_rate"] = _scope_row(fault_rows, "fleet")
    fleet["fault_rate_by_category"] = _records(fault_rows[fault_rows["scope"] == "category"])

    counts = conn.execute(
        "SELECT (SELECT COUNT(*) FROM runs) AS runs, "
        "(SELECT COUNT(*) FROM events) AS events, "
        "(SELECT COUNT(*) FROM telemetry) AS telemetry_samples, "
        "(SELECT COUNT(DISTINCT scenario_id) FROM runs) AS scenario_count"
    ).fetch_df().iloc[0]
    simulation = load_simulation_summary(data_dir)

    result = {
        "schema_version": 1,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "seed": int(simulation.get("seed", 0)) or None,
        "source": "SQL metric layer on DuckDB",
        "counts": {
            "scenarios": int(counts["scenario_count"]),
            "runs": int(counts["runs"]),
            "events": int(counts["events"]),
            "telemetry_samples": int(counts["telemetry_samples"]),
        },
        "simulation": _jsonable(simulation),
        "overall": {
            "scenarios": len(scenario_results),
            "passing_scenarios": len(passing),
            "failing_scenarios": len(failing),
            "pass_rate": round(overall_pass_rate, 6),
            "passing_scenario_ids": [row["scenario_id"] for row in passing],
            "failing_scenario_ids": [row["scenario_id"] for row in failing],
        },
        "fleet": fleet,
        "scenario_results": scenario_results,
        "metric_tables": {name: _records(frame) for name, frame in metric_tables.items()},
    }

    (artifacts_dir / "metrics.json").write_text(
        json.dumps(_jsonable(result), indent=2) + "\n", encoding="utf-8"
    )

    csv_frame = pass_fail.copy()
    for column in ("measured_value", "threshold_value", "margin"):
        csv_frame[column] = csv_frame[column].astype(float).round(6)
    csv_frame.to_csv(
        artifacts_dir / "metrics_by_scenario.csv",
        index=False,
        float_format="%.6f",
        lineterminator="\n",
    )
    return result


def _fmt_metric(checks: dict[str, Any], metric: str, pattern: str = "{:.2f}") -> str:
    check = checks.get(metric)
    if not check or check["measured"] is None:
        return "-"
    return pattern.format(check["measured"])


def format_summary(result: dict[str, Any]) -> str:
    """Render the per-scenario metric table printed by the CLI."""
    scenario_results = result["scenario_results"]
    header = (
        f"{'SCENARIO':10} {'CATEGORY':17} {'TTSp95':>7} {'HANDp95':>8} "
        f"{'REACp95':>8} {'INTERV':>7} {'DWELLp95':>9} {'RESULT':>6}"
    )
    lines = [header, "-" * len(header)]
    for row in scenario_results:
        checks = row["checks"]
        lines.append(
            f"{row['scenario_id']:10} {row['category']:17} "
            f"{_fmt_metric(checks, 'time_to_safe_stop_s'):>7} "
            f"{_fmt_metric(checks, 'handoff_latency_p95_s'):>8} "
            f"{_fmt_metric(checks, 'reaction_time_p95_s'):>8} "
            f"{_fmt_metric(checks, 'intervention_rate'):>7} "
            f"{_fmt_metric(checks, 'degraded_mode_dwell_s'):>9} "
            f"{'PASS' if row['passed'] else 'FAIL':>6}"
        )
    lines.append("")
    overall = result["overall"]
    lines.append(
        f"Overall scenario pass rate: {overall['pass_rate'] * 100:.1f}% "
        f"({overall['passing_scenarios']}/{overall['scenarios']} scenarios passed)"
    )
    if overall["failing_scenario_ids"]:
        lines.append("Failing scenarios:")
        for row in scenario_results:
            if row["passed"]:
                continue
            details = []
            for metric in row["failed_metrics"]:
                check = row["checks"][metric]
                measured = check["measured"]
                measured_text = "NULL" if measured is None else f"{measured:.3f}"
                details.append(
                    f"{metric}={measured_text} ({check['op']} {check['threshold']:.3f})"
                )
            lines.append(f"  - {row['scenario_id']}: " + "; ".join(details))
    return "\n".join(lines)
