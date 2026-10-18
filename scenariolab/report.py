"""Static Markdown + matplotlib report generation."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.colors import BoundaryNorm, ListedColormap  # noqa: E402

from .coverage import STATUS_UNCOVERED, build_matrix
from .db import SQL_DIR, run_sql_file
from .metrics import load_scenario_results
from .scenarios import REPO_ROOT, Scenario
from .schema import Requirement
from .simulator import load_simulation_summary

DEFAULT_ARTIFACTS_DIR = REPO_ROOT / "artifacts"
PASS_COLOR = "#2e7d32"
FAIL_COLOR = "#c62828"
DAY_SIZE = 60


def _fmt(value: Any, digits: int = 2, suffix: str = "") -> str:
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if math.isnan(number):
        return "—"
    return f"{number:,.{digits}f}{suffix}"


def _fault_trend(conn: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    return conn.execute(
        f"""
        WITH per_day AS (
            SELECT 1 + CAST(run_index / {DAY_SIZE} AS INTEGER) AS fleet_day,
                   COUNT(*) AS runs,
                   SUM(distance_m) AS distance_m
            FROM runs
            GROUP BY 1
        ),
        faults AS (
            SELECT 1 + CAST(r.run_index / {DAY_SIZE} AS INTEGER) AS fleet_day,
                   COUNT(*) AS faults
            FROM events e
            JOIN runs r ON e.run_id = r.run_id
            WHERE e.event_type = 'fault_injected'
            GROUP BY 1
        )
        SELECT d.fleet_day, d.runs, f.faults,
               d.distance_m / 1609.344 AS distance_miles,
               f.faults * 1609344.0 / d.distance_m AS fault_rate_per_1k_miles
        FROM per_day d
        JOIN faults f USING (fleet_day)
        ORDER BY d.fleet_day
        """
    ).fetch_df()


def _plot_pass_rates(pass_df: pd.DataFrame, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(10, max(4.5, 0.32 * len(pass_df))))
    colors = [PASS_COLOR if passed else FAIL_COLOR for passed in pass_df["all_passed"]]
    bars = ax.barh(pass_df["scenario_id"], pass_df["pass_rate"], color=colors)
    ax.set_xlim(0, 1.05)
    ax.set_xlabel("Share of threshold checks passing")
    ax.set_title("Scenario pass rates (red = at least one failed expectation)")
    ax.invert_yaxis()
    ax.grid(axis="x", alpha=0.25)
    for bar, rate in zip(bars, pass_df["pass_rate"], strict=False):
        ax.text(
            min(float(rate) + 0.01, 1.02),
            bar.get_y() + bar.get_height() / 2,
            f"{float(rate) * 100:.0f}%",
            va="center",
            fontsize=8,
        )
    fig.tight_layout()
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def _plot_fault_trend(trend: pd.DataFrame, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(9, 4.2))
    ax.plot(
        trend["fleet_day"],
        trend["fault_rate_per_1k_miles"],
        marker="o",
        markersize=3,
        color="#6a1b9a",
    )
    ax.set_xlabel(f"Simulated fleet day ({DAY_SIZE} runs/day)")
    ax.set_ylabel("Fault injections per 1,000 miles")
    ax.set_title("Fleet fault-rate trend across simulated days")
    ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def _plot_latency_histograms(
    tts: pd.Series, handoff: pd.Series, tts_p95: float, handoff_p95: float, path: Path
) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(12, 4))
    axes[0].hist(tts, bins=36, color="#1565c0", alpha=0.85)
    axes[0].axvline(
        tts_p95, color=FAIL_COLOR, linestyle="--", label=f"p95 = {tts_p95:.2f} s"
    )
    axes[0].set_title("Time to safe stop")
    axes[0].set_xlabel("seconds")
    axes[0].set_ylabel("runs")
    axes[0].legend(fontsize=8)

    axes[1].hist(handoff, bins=30, color="#6a1b9a", alpha=0.85)
    axes[1].axvline(
        handoff_p95,
        color=FAIL_COLOR,
        linestyle="--",
        label=f"p95 = {handoff_p95:.2f} s",
    )
    axes[1].set_title("Remote-assistance handoff latency")
    axes[1].set_xlabel("seconds")
    axes[1].set_ylabel("requests")
    axes[1].legend(fontsize=8)

    for ax in axes:
        ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def _plot_coverage_heatmap(matrix: dict[str, Any], path: Path) -> None:
    scenario_ids = [row["scenario_id"] for row in matrix["scenarios"]]
    scenario_passed = {row["scenario_id"]: row["passed"] for row in matrix["scenarios"]}
    requirement_ids = sorted(matrix["requirements"])
    links = {
        (scenario["scenario_id"], requirement_id)
        for scenario in matrix["scenarios"]
        for requirement_id in scenario["requirement_ids"]
    }

    values = np.full((len(requirement_ids), len(scenario_ids)), np.nan)
    for row_index, requirement_id in enumerate(requirement_ids):
        status = matrix["requirements"][requirement_id]["status"]
        for column_index, scenario_id in enumerate(scenario_ids):
            if status == STATUS_UNCOVERED:
                values[row_index, column_index] = -1
            elif (scenario_id, requirement_id) in links:
                values[row_index, column_index] = 1 if scenario_passed[scenario_id] else 0

    fig, ax = plt.subplots(figsize=(14, 5.8))
    cmap = ListedColormap(["#f4b183", FAIL_COLOR, PASS_COLOR]).with_extremes(bad="#eeeeee")
    norm = BoundaryNorm([-1.5, -0.5, 0.5, 1.5], cmap.N)
    masked = np.ma.masked_invalid(values)
    image = ax.imshow(masked, aspect="auto", cmap=cmap, norm=norm)
    ax.set_xticks(range(len(scenario_ids)), scenario_ids, rotation=90, fontsize=6)
    labels = [
        f"{rid}{' (U)' if matrix['requirements'][rid]['status'] == STATUS_UNCOVERED else ''}"
        for rid in requirement_ids
    ]
    ax.set_yticks(range(len(requirement_ids)), labels, fontsize=7)
    ax.set_title(
        "Requirement x scenario coverage (green = passing, red = failing, "
        "orange = uncovered requirement, grey = not linked)"
    )
    colorbar = fig.colorbar(image, ax=ax, ticks=[-1, 0, 1], fraction=0.025, pad=0.01)
    colorbar.ax.set_yticklabels(["Uncovered", "Fail", "Pass"], fontsize=7)
    fig.tight_layout()
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def write_report(
    conn: duckdb.DuckDBPyConnection,
    scenarios: list[Scenario],
    requirements: list[Requirement],
    artifacts_dir: str | Path = DEFAULT_ARTIFACTS_DIR,
    data_dir: str | Path = REPO_ROOT / "data",
) -> dict[str, Any]:
    """Generate artifacts/report.md plus four PNG charts from SQL results."""
    artifacts_dir = Path(artifacts_dir)
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    scenario_results = load_scenario_results(conn, scenarios)
    matrix = build_matrix(scenarios, requirements, scenario_results)
    result_by_id = {row["scenario_id"]: row for row in scenario_results}

    tts_table = run_sql_file(conn, SQL_DIR / "time_to_safe_stop.sql")
    handoff_table = run_sql_file(conn, SQL_DIR / "handoff_latency.sql")
    reaction_table = run_sql_file(conn, SQL_DIR / "reaction_time.sql")
    dwell_table = run_sql_file(conn, SQL_DIR / "degraded_mode_dwell.sql")
    fault_table = run_sql_file(conn, SQL_DIR / "fault_rate_per_1k_miles.sql")
    pass_fail = run_sql_file(conn, SQL_DIR / "scenario_pass_fail.sql")

    tts_fleet = tts_table[tts_table["scope"] == "fleet"].iloc[0]
    handoff_fleet = handoff_table[handoff_table["scope"] == "fleet"].iloc[0]
    reaction_fleet = reaction_table[reaction_table["scope"] == "fleet"].iloc[0]
    dwell_fleet = dwell_table[dwell_table["scope"] == "fleet"].iloc[0]
    fault_fleet = fault_table[fault_table["scope"] == "fleet"].iloc[0]
    pass_rate = pass_fail.groupby("scenario_id", as_index=False).agg(
        pass_rate=("passed", "mean"), all_passed=("passed", "all"), checks=("passed", "size")
    )
    pass_rate = pass_rate.merge(
        pass_fail[["scenario_id", "title", "category", "severity"]].drop_duplicates(),
        on="scenario_id",
        how="left",
    ).sort_values(["category", "scenario_id"])

    counts = conn.execute(
        "SELECT (SELECT COUNT(*) FROM runs) AS runs, "
        "(SELECT COUNT(*) FROM events) AS events, "
        "(SELECT COUNT(*) FROM telemetry) AS telemetry_samples, "
        "(SELECT SUM(distance_m) FROM runs) AS distance_m, "
        "(SELECT MIN(seed) FROM runs) AS seed"
    ).fetch_df().iloc[0]
    simulation = load_simulation_summary(data_dir)

    trend = _fault_trend(conn)
    tts_runs = conn.execute(
        "SELECT safe_stop_t - fault_t AS tts FROM v_run_timeline "
        "WHERE fault_t IS NOT NULL AND safe_stop_t IS NOT NULL"
    ).fetch_df()["tts"]
    handoff_runs = conn.execute(
        "SELECT ra_connected_t - ra_request_t AS handoff FROM v_run_timeline "
        "WHERE ra_request_t IS NOT NULL AND ra_connected_t IS NOT NULL"
    ).fetch_df()["handoff"]

    figure_paths = {
        "pass_rate_bar": artifacts_dir / "pass_rate_bar.png",
        "fault_rate_trend": artifacts_dir / "fault_rate_trend.png",
        "latency_histogram": artifacts_dir / "latency_histogram.png",
        "coverage_heatmap": artifacts_dir / "coverage_heatmap.png",
    }
    _plot_pass_rates(pass_rate, figure_paths["pass_rate_bar"])
    _plot_fault_trend(trend, figure_paths["fault_rate_trend"])
    _plot_latency_histograms(
        tts_runs,
        handoff_runs,
        float(tts_fleet["p95_s"]),
        float(handoff_fleet["handoff_p95_s"]),
        figure_paths["latency_histogram"],
    )
    _plot_coverage_heatmap(matrix, figure_paths["coverage_heatmap"])

    generated_at = datetime.now(UTC).isoformat(timespec="seconds")
    scenario_rows = []
    for scenario in sorted(scenarios, key=lambda item: item.id):
        result = result_by_id.get(scenario.id, {})
        checks = result.get("checks", {})
        scenario_rows.append(
            "| {sid} | {title} | {cat} | {sev} | {tts} | {hand} | {react} | "
            "{interv} | {dwell} | {status} |".format(
                sid=scenario.id,
                title=scenario.title,
                cat=scenario.category,
                sev=scenario.severity,
                tts=_fmt(checks.get("time_to_safe_stop_s", {}).get("measured"), 2),
                hand=_fmt(checks.get("handoff_latency_p95_s", {}).get("measured"), 2),
                react=_fmt(checks.get("reaction_time_p95_s", {}).get("measured"), 2),
                interv=_fmt(checks.get("intervention_rate", {}).get("measured"), 3),
                dwell=_fmt(checks.get("degraded_mode_dwell_s", {}).get("measured"), 2),
                status="PASS" if result.get("passed") else "FAIL",
            )
        )

    failing_rows = []
    for row in scenario_results:
        if row["passed"]:
            continue
        for metric in row["failed_metrics"]:
            check = row["checks"][metric]
            failing_rows.append(
                f"| {row['scenario_id']} | {metric} | "
                f"{_fmt(check['measured'], 3)} | {check['op']} "
                f"{_fmt(check['threshold'], 3)} | {_fmt(check['margin'], 3)} |"
            )

    requirement_rows = []
    for requirement_id, row in sorted(matrix["requirements"].items()):
        requirement_rows.append(
            f"| {requirement_id} | {row['criticality']} | {row['status']} | "
            f"{', '.join(row['covering_scenarios']) or '—'} |"
        )

    def _coverage_pct(stats: dict[str, Any]) -> str:
        if stats["coverage_pct"] is None:
            return "—"
        return f"{stats['coverage_pct']:.1f}%"

    passing_scenarios = sum(1 for result in scenario_results if result["passed"])
    scenario_pass_rate = 100.0 * passing_scenarios / len(scenarios) if scenarios else 0.0
    category_rows = [
        f"| {category} | {stats['passing']}/{stats['requirements']} | "
        f"{_coverage_pct(stats)} |"
        for category, stats in matrix["coverage_by_scenario_category"].items()
    ]
    fault_category_rows = [
        f"| {row['category']} | {int(row['faults']):,} | "
        f"{float(row['distance_miles']):,.1f} | "
        f"{float(row['fault_rate_per_1k_miles']):,.0f} |"
        for _, row in fault_table[fault_table["scope"] == "category"].iterrows()
    ]

    markdown = f"""# ScenarioCoverageLab behavior test report

Generated: {generated_at}

Campaign seed: **{int(counts["seed"])}** · Scenarios: **{len(scenarios)}** ·
Requirements: **{len(requirements)}** · Fleet runs: **{int(counts["runs"]):,}**

## Fleet summary

| Metric | Value |
|---|---|
| Total simulated distance | {float(counts["distance_m"]) / 1609.344:,.1f} miles |
| Events emitted | {int(counts["events"]):,} |
| Telemetry samples | {int(counts["telemetry_samples"]):,} |
| Simulation wall-clock | {_fmt(simulation.get("wall_clock_s"), 2, " s")} |
| Overall scenario pass rate | {passing_scenarios}/{len(scenarios)} scenarios ({scenario_pass_rate:.1f}%) |
| Time to safe stop p50 / p95 | {_fmt(tts_fleet["p50_s"])} s / {_fmt(tts_fleet["p95_s"])} s |
| RA handoff latency p50 / p95 | {_fmt(handoff_fleet["handoff_p50_s"])} s / {_fmt(handoff_fleet["handoff_p95_s"])} s |
| Reaction time (fault → braking) p95 | {_fmt(reaction_fleet["reaction_p95_s"])} s |
| Degraded-mode dwell p95 | {_fmt(dwell_fleet["p95_s"])} s |
| Fleet fault rate | {float(fault_fleet["fault_rate_per_1k_miles"]):,.0f} per 1,000 miles |
| Weighted requirement coverage | {matrix["coverage_score_percent"]:.2f}% |

## Fault rate by category

| Category | Faults | Miles | Faults / 1k miles |
|---|---:|---:|---:|
{chr(10).join(fault_category_rows)}

## Scenario results

| Scenario | Title | Category | Sev | TTS p95 (s) | Handoff p95 (s) | Reaction p95 (s) | Intervention rate | Dwell p95 (s) | Result |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
{chr(10).join(scenario_rows)}

## Failing scenarios (measured vs threshold)

| Scenario | Metric | Measured | Threshold | Margin |
|---|---|---:|---:|---:|
{chr(10).join(failing_rows) if failing_rows else "| — | — | — | — | — |"}

## Requirement coverage

Weighted coverage score: **{matrix["coverage_score_percent"]:.2f}%** ·
Passing **{matrix["passing_count"]}**, failing **{matrix["failing_count"]}**,
uncovered **{matrix["uncovered_count"]}** of **{matrix["requirement_count"]}** requirements.

| Scenario category | Passing / requirements | Coverage |
|---|---:|---:|
{chr(10).join(category_rows)}

| Requirement | Criticality | Status | Covering scenarios |
|---|---|---|---|
{chr(10).join(requirement_rows)}

## Figures

![Scenario pass rates](pass_rate_bar.png)

![Fleet fault-rate trend](fault_rate_trend.png)

![Metric distributions](latency_histogram.png)

![Coverage heatmap](coverage_heatmap.png)

## Provenance

- Metrics and thresholds: `artifacts/metrics_by_scenario.csv` and `artifacts/metrics.json`.
- Coverage matrix and hash: `artifacts/coverage.json` and `coverage/baseline.json`.
- Simulation logs: `data/runs.csv`, `data/events.csv`, `data/telemetry.csv`.
- All metric definitions live in `sql/*.sql` and are executed by DuckDB.
"""

    report_path = artifacts_dir / "report.md"
    report_path.write_text(markdown, encoding="utf-8")
    return {
        "report": str(report_path),
        "figures": {name: str(path) for name, path in figure_paths.items()},
        "matrix": matrix,
        "scenario_results": scenario_results,
    }
