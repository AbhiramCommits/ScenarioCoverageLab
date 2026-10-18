"""Versioned scenario-to-requirement coverage matrix and CI regression gate."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from .scenarios import REPO_ROOT
from .schema import CATEGORIES, CRITICALITY_WEIGHTS, Requirement, Scenario

SCHEMA_VERSION = 1
STATUS_PASS = "covered_and_passing"
STATUS_FAIL = "covered_but_failing"
STATUS_UNCOVERED = "uncovered"
STATUS_RANK = {STATUS_UNCOVERED: 0, STATUS_FAIL: 1, STATUS_PASS: 2}

DEFAULT_ARTIFACTS_DIR = REPO_ROOT / "artifacts"
DEFAULT_BASELINE_PATH = REPO_ROOT / "coverage" / "baseline.json"


def _canonical_hash(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _scenario_fingerprints(scenarios: list[Scenario]) -> dict[str, str]:
    return {
        scenario.id: _canonical_hash({"schema_version": SCHEMA_VERSION, **scenario.fingerprint_payload()})
        for scenario in scenarios
    }


def _requirement_fingerprints(requirements: list[Requirement]) -> dict[str, str]:
    return {
        requirement.id: _canonical_hash(
            {
                "schema_version": SCHEMA_VERSION,
                "id": requirement.id,
                "text": requirement.text,
                "category": requirement.category,
                "criticality": requirement.criticality,
            }
        )
        for requirement in requirements
    }


def _coverage_breakdown(
    requirement_ids: list[str], statuses: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    linked = [rid for rid in requirement_ids if rid in statuses]
    passing = [rid for rid in linked if statuses[rid]["status"] == STATUS_PASS]
    covered = [rid for rid in linked if statuses[rid]["status"] != STATUS_UNCOVERED]
    return {
        "requirements": len(linked),
        "covered": len(covered),
        "passing": len(passing),
        "coverage_pct": round(100.0 * len(passing) / len(linked), 2) if linked else None,
    }


def build_matrix(
    scenarios: list[Scenario],
    requirements: list[Requirement],
    metrics: dict[str, Any] | list[dict[str, Any]],
) -> dict[str, Any]:
    """Build per-requirement status, category coverage, and a weighted score.

    A requirement is covered-and-passing only when every scenario linked to it
    passes its expectations.  This conservative rule makes a single failing
    behavior visible in the requirement matrix.
    """
    if isinstance(metrics, dict):
        scenario_results = metrics.get("scenario_results", [])
    else:
        scenario_results = metrics
    pass_map = {row["scenario_id"]: bool(row["passed"]) for row in scenario_results}

    requirement_statuses: dict[str, dict[str, Any]] = {}
    for requirement in requirements:
        covering = [
            scenario for scenario in scenarios if requirement.id in scenario.requirement_ids
        ]
        passing = [scenario.id for scenario in covering if pass_map.get(scenario.id, False)]
        failing = [scenario.id for scenario in covering if not pass_map.get(scenario.id, False)]
        if not covering:
            status = STATUS_UNCOVERED
        elif not failing:
            status = STATUS_PASS
        else:
            status = STATUS_FAIL
        requirement_statuses[requirement.id] = {
            "requirement_id": requirement.id,
            "text": requirement.text,
            "category": requirement.category,
            "criticality": requirement.criticality,
            "weight": CRITICALITY_WEIGHTS[requirement.criticality],
            "status": status,
            "covering_scenarios": [scenario.id for scenario in covering],
            "passing_scenarios": passing,
            "failing_scenarios": failing,
        }

    total_weight = sum(item["weight"] for item in requirement_statuses.values())
    passing_weight = sum(
        item["weight"]
        for item in requirement_statuses.values()
        if item["status"] == STATUS_PASS
    )
    coverage_score = passing_weight / total_weight if total_weight else 0.0
    passing_count = sum(
        1 for item in requirement_statuses.values() if item["status"] == STATUS_PASS
    )
    covered_count = sum(
        1 for item in requirement_statuses.values() if item["status"] != STATUS_UNCOVERED
    )
    failing_count = sum(
        1 for item in requirement_statuses.values() if item["status"] == STATUS_FAIL
    )

    by_scenario_category: dict[str, Any] = {}
    for category in CATEGORIES:
        linked_ids = sorted(
            {
                requirement_id
                for scenario in scenarios
                if scenario.category == category
                for requirement_id in scenario.requirement_ids
            }
        )
        by_scenario_category[category] = _coverage_breakdown(linked_ids, requirement_statuses)

    by_requirement_category: dict[str, Any] = {}
    for category in sorted({requirement.category for requirement in requirements}):
        linked_ids = [
            requirement.id
            for requirement in requirements
            if requirement.category == category
        ]
        by_requirement_category[category] = _coverage_breakdown(
            linked_ids, requirement_statuses
        )

    scenario_fingerprints = _scenario_fingerprints(scenarios)
    requirement_fingerprints = _requirement_fingerprints(requirements)
    hash_payload = {
        "schema_version": SCHEMA_VERSION,
        "scenarios": [
            scenario.fingerprint_payload() for scenario in sorted(scenarios, key=lambda s: s.id)
        ],
        "requirements": [
            {
                "id": requirement.id,
                "text": requirement.text,
                "category": requirement.category,
                "criticality": requirement.criticality,
            }
            for requirement in sorted(requirements, key=lambda r: r.id)
        ],
    }

    scenario_rows = [
        {
            "scenario_id": scenario.id,
            "title": scenario.title,
            "category": scenario.category,
            "severity": scenario.severity,
            "version": scenario.version,
            "requirement_ids": list(scenario.requirement_ids),
            "fingerprint": scenario_fingerprints[scenario.id],
            "passed": pass_map.get(scenario.id, False),
        }
        for scenario in sorted(scenarios, key=lambda s: s.id)
    ]

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "matrix_hash": _canonical_hash(hash_payload),
        "coverage_score": round(coverage_score, 6),
        "coverage_score_percent": round(100.0 * coverage_score, 2),
        "requirement_count": len(requirement_statuses),
        "covered_count": covered_count,
        "passing_count": passing_count,
        "failing_count": failing_count,
        "uncovered_count": len(requirement_statuses) - covered_count,
        "requirements": requirement_statuses,
        "coverage_by_scenario_category": by_scenario_category,
        "coverage_by_requirement_category": by_requirement_category,
        "scenarios": scenario_rows,
        "scenario_fingerprints": scenario_fingerprints,
        "requirement_fingerprints": requirement_fingerprints,
        "requirement_by_id": {
            requirement.id: {
                "text": requirement.text,
                "category": requirement.category,
                "criticality": requirement.criticality,
            }
            for requirement in requirements
        },
    }


def write_snapshot(
    matrix: dict[str, Any],
    artifacts_dir: str | Path = DEFAULT_ARTIFACTS_DIR,
    baseline_path: str | Path | None = None,
) -> dict[str, str]:
    """Write artifacts/coverage.json and, when requested, the committed baseline."""
    artifacts_dir = Path(artifacts_dir)
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = artifacts_dir / "coverage.json"
    artifact_path.write_text(json.dumps(matrix, indent=2) + "\n", encoding="utf-8")
    written = {"artifact": str(artifact_path)}
    if baseline_path is not None:
        baseline_path = Path(baseline_path)
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(json.dumps(matrix, indent=2) + "\n", encoding="utf-8")
        written["baseline"] = str(baseline_path)
    return written


def load_snapshot(path: str | Path = DEFAULT_BASELINE_PATH) -> dict[str, Any] | None:
    path = Path(path)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def compare(baseline: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """Structured diff between baseline and current coverage matrices."""
    baseline_reqs = baseline.get("requirements", {})
    current_reqs = current.get("requirements", {})
    all_ids = sorted(set(baseline_reqs) | set(current_reqs))

    status_changes: list[dict[str, Any]] = []
    newly_covered: list[str] = []
    newly_uncovered: list[str] = []
    degraded: list[dict[str, Any]] = []
    improved: list[dict[str, Any]] = []
    for requirement_id in all_ids:
        before = baseline_reqs.get(requirement_id, {}).get("status", STATUS_UNCOVERED)
        after = current_reqs.get(requirement_id, {}).get("status", STATUS_UNCOVERED)
        if before == after:
            continue
        change = {"requirement_id": requirement_id, "before": before, "after": after}
        status_changes.append(change)
        if before == STATUS_UNCOVERED and after != STATUS_UNCOVERED:
            newly_covered.append(requirement_id)
        if before != STATUS_UNCOVERED and after == STATUS_UNCOVERED:
            newly_uncovered.append(requirement_id)
        if STATUS_RANK[after] < STATUS_RANK[before]:
            degraded.append(change)
        if STATUS_RANK[after] > STATUS_RANK[before]:
            improved.append(change)

    baseline_scenarios = baseline.get("scenario_fingerprints") or {
        row["scenario_id"]: row.get("fingerprint", "") for row in baseline.get("scenarios", [])
    }
    current_scenarios = current.get("scenario_fingerprints") or {
        row["scenario_id"]: row.get("fingerprint", "") for row in current.get("scenarios", [])
    }
    scenarios_removed = sorted(set(baseline_scenarios) - set(current_scenarios))
    scenarios_added = sorted(set(current_scenarios) - set(baseline_scenarios))
    scenarios_changed = sorted(
        scenario_id
        for scenario_id in set(baseline_scenarios) & set(current_scenarios)
        if baseline_scenarios[scenario_id] != current_scenarios[scenario_id]
    )

    score_before = float(baseline.get("coverage_score", 0.0))
    score_after = float(current.get("coverage_score", 0.0))
    regressions = [
        f"{change['requirement_id']}: {change['before']} -> {change['after']}"
        for change in degraded
    ]

    return {
        "schema_version": SCHEMA_VERSION,
        "baseline_hash": baseline.get("matrix_hash"),
        "current_hash": current.get("matrix_hash"),
        "definitions_changed": baseline.get("matrix_hash") != current.get("matrix_hash"),
        "coverage_score_before": score_before,
        "coverage_score_after": score_after,
        "coverage_score_delta": round(score_after - score_before, 6),
        "coverage_score_before_percent": round(100.0 * score_before, 2),
        "coverage_score_after_percent": round(100.0 * score_after, 2),
        "status_changes": status_changes,
        "newly_covered": newly_covered,
        "newly_uncovered": newly_uncovered,
        "requirements_degraded": degraded,
        "requirements_improved": improved,
        "scenarios_added": scenarios_added,
        "scenarios_removed": scenarios_removed,
        "scenarios_changed": scenarios_changed,
        "regressions": regressions,
        "has_regression": bool(regressions),
    }


def describe_diff(diff: dict[str, Any], allow_drop: float = 0.0) -> str:
    failed = (
        bool(diff["regressions"])
        or bool(diff["newly_uncovered"])
        or diff["coverage_score_delta"] < -allow_drop - 1e-9
    )
    lines = [
        f"Coverage gate: {'FAIL' if failed else 'PASS'}",
        f"  Matrix hash: {diff['baseline_hash'][:12] if diff['baseline_hash'] else 'none'} -> "
        f"{diff['current_hash'][:12] if diff['current_hash'] else 'none'}"
        f" ({'definitions changed' if diff['definitions_changed'] else 'definitions unchanged'})",
        f"  Weighted coverage score: {diff['coverage_score_before_percent']:.2f}% -> "
        f"{diff['coverage_score_after_percent']:.2f}% "
        f"({diff['coverage_score_delta'] * 100:+.2f} pts, allowed drop "
        f"{allow_drop * 100:.2f} pts)",
    ]
    if diff["newly_covered"]:
        lines.append("  Newly covered: " + ", ".join(diff["newly_covered"]))
    if diff["newly_uncovered"]:
        lines.append("  Newly uncovered (REGRESSION): " + ", ".join(diff["newly_uncovered"]))
    if diff["requirements_degraded"]:
        lines.append("  Requirement status regressions:")
        for change in diff["requirements_degraded"]:
            lines.append(
                f"    - {change['requirement_id']}: {change['before']} -> {change['after']}"
            )
    if diff["requirements_improved"]:
        lines.append("  Requirement status improvements:")
        for change in diff["requirements_improved"]:
            lines.append(
                f"    - {change['requirement_id']}: {change['before']} -> {change['after']}"
            )
    if diff["scenarios_removed"]:
        lines.append("  Scenarios removed: " + ", ".join(diff["scenarios_removed"]))
    if diff["scenarios_added"]:
        lines.append("  Scenarios added: " + ", ".join(diff["scenarios_added"]))
    if diff["scenarios_changed"]:
        lines.append(
            "  Scenario definitions changed: " + ", ".join(diff["scenarios_changed"])
        )
    if not (
        diff["status_changes"]
        or diff["scenarios_added"]
        or diff["scenarios_removed"]
        or diff["scenarios_changed"]
    ):
        lines.append("  No coverage or definition changes detected.")
    return "\n".join(lines)


def gate(diff: dict[str, Any], allow_drop: float = 0.0, stream=None) -> int:
    """Print a human-readable diff and return a CI exit code.

    Fails when any requirement status regresses (including becoming uncovered)
    or the weighted coverage score drops by more than ``allow_drop``.
    """
    import sys

    stream = stream or sys.stdout
    report = describe_diff(diff, allow_drop=allow_drop)
    print(report, file=stream)
    failed = (
        bool(diff["regressions"])
        or bool(diff["newly_uncovered"])
        or diff["coverage_score_delta"] < -allow_drop - 1e-9
    )
    return 1 if failed else 0


def format_matrix(matrix: dict[str, Any]) -> str:
    lines = [
        f"Requirement coverage: {matrix['passing_count']}/{matrix['requirement_count']} "
        f"requirements passing, {matrix['failing_count']} failing, "
        f"{matrix['uncovered_count']} uncovered",
        f"Weighted coverage score: {matrix['coverage_score_percent']:.2f}% "
        f"(matrix hash {matrix['matrix_hash'][:12]})",
        "Coverage by scenario category:",
    ]
    for category, stats in matrix["coverage_by_scenario_category"].items():
        pct = "n/a" if stats["coverage_pct"] is None else f"{stats['coverage_pct']:.0f}%"
        lines.append(
            f"  - {category:17} {stats['passing']}/{stats['requirements']} requirements "
            f"passing ({pct})"
        )
    for requirement_id, row in matrix["requirements"].items():
        marker = {
            STATUS_PASS: "PASS",
            STATUS_FAIL: "FAIL",
            STATUS_UNCOVERED: "UNCOVERED",
        }[row["status"]]
        lines.append(
            f"  {requirement_id:11} {marker:9} "
            f"scenarios={','.join(row['covering_scenarios']) or '-'}"
        )
    return "\n".join(lines)


def publish_to_db(conn: duckdb.DuckDBPyConnection, matrix: dict[str, Any]) -> None:
    """Expose the matrix in DuckDB so the dashboard reads SQL, not JSON."""
    requirement_rows = []
    for row in matrix["requirements"].values():
        requirement_rows.append(
            {
                "requirement_id": row["requirement_id"],
                "text": row["text"],
                "category": row["category"],
                "criticality": row["criticality"],
                "weight": row["weight"],
                "status": row["status"],
                "covering_scenarios": ",".join(row["covering_scenarios"]),
                "failing_scenarios": ",".join(row["failing_scenarios"]),
            }
        )
    category_rows = []
    for scope, categories in (
        ("scenario_category", matrix["coverage_by_scenario_category"]),
        ("requirement_category", matrix["coverage_by_requirement_category"]),
    ):
        for category, stats in categories.items():
            category_rows.append(
                {
                    "scope": scope,
                    "category": category,
                    "requirements": stats["requirements"],
                    "covered": stats["covered"],
                    "passing": stats["passing"],
                    "coverage_pct": stats["coverage_pct"],
                }
            )
    scenario_rows = [
        {
            "scenario_id": row["scenario_id"],
            "scenario_passed": row["passed"],
            "fingerprint": row["fingerprint"],
        }
        for row in matrix["scenarios"]
    ]
    for name, rows in (
        ("requirement_coverage", requirement_rows),
        ("coverage_category", category_rows),
        ("scenario_coverage", scenario_rows),
    ):
        frame = pd.DataFrame(rows)
        view = f"_src_{name}"
        conn.register(view, frame)
        conn.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM {view}")
        conn.unregister(view)
