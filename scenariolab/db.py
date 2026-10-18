"""DuckDB loading and SQL execution helpers.

The metric layer is intentionally SQL-first: logs are loaded into DuckDB once,
indexed, and every published metric is defined in a standalone ``sql/*.sql``
file.  pandas is used only for log I/O and for presenting query results.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from .scenarios import REPO_ROOT, Scenario
from .schema import Requirement

SQL_DIR = REPO_ROOT / "sql"
DEFAULT_DATA_DIR = REPO_ROOT / "data"
DEFAULT_DB_PATH = DEFAULT_DATA_DIR / "scenariolab.duckdb"

RUN_DTYPES = {
    "run_id": "string",
    "run_index": "int64",
    "scenario_id": "string",
    "scenario_version": "int64",
    "category": "string",
    "severity": "int64",
    "seed": "int64",
    "sim_duration_s": "float64",
    "distance_m": "float64",
    "ended_in_safe_stop": "bool",
    "ra_requested": "bool",
    "ra_resolved": "bool",
    "outcome": "string",
}

EVENT_DTYPES = {
    "event_id": "string",
    "run_id": "string",
    "t_s": "float64",
    "event_type": "string",
    "detail": "string",
}

TELEMETRY_DTYPES = {
    "run_id": "string",
    "t_s": "float64",
    "speed_mps": "float64",
    "accel_mps2": "float64",
    "mode": "string",
    "sensor_health_pct": "float64",
}

VIEWS = """
CREATE OR REPLACE VIEW v_run_timeline AS
SELECT
    r.run_id,
    r.run_index,
    r.scenario_id,
    r.scenario_version,
    r.category,
    r.severity,
    r.seed,
    r.sim_duration_s,
    r.distance_m,
    r.ended_in_safe_stop,
    r.ra_requested,
    r.ra_resolved,
    r.outcome,
    MAX(CASE WHEN e.event_type = 'fault_injected' THEN e.t_s END) AS fault_t,
    MAX(CASE WHEN e.event_type = 'fault_detected' THEN e.t_s END) AS detected_t,
    MAX(CASE WHEN e.event_type = 'degraded_mode_entered' THEN e.t_s END) AS degraded_t,
    MAX(CASE WHEN e.event_type = 'braking_started' THEN e.t_s END) AS braking_t,
    MAX(CASE WHEN e.event_type = 'safe_stop_reached' THEN e.t_s END) AS safe_stop_t,
    MAX(CASE WHEN e.event_type = 'ra_requested' THEN e.t_s END) AS ra_request_t,
    MAX(CASE WHEN e.event_type = 'ra_operator_connected' THEN e.t_s END) AS ra_connected_t,
    MAX(CASE WHEN e.event_type = 'ra_resolved' THEN e.t_s END) AS ra_resolved_t,
    MAX(CASE WHEN e.event_type = 'ra_guidance_applied' THEN e.t_s END) AS ra_guidance_t,
    MAX(CASE WHEN e.event_type = 'blockage_cleared' THEN e.t_s END) AS blockage_cleared_t,
    MAX(CASE WHEN e.event_type = 'timeout' THEN e.t_s END) AS timeout_t
FROM runs r
LEFT JOIN events e ON r.run_id = e.run_id
GROUP BY
    r.run_id, r.run_index, r.scenario_id, r.scenario_version, r.category,
    r.severity, r.seed, r.sim_duration_s, r.distance_m, r.ended_in_safe_stop,
    r.ra_requested, r.ra_resolved, r.outcome;
"""


def connect(db_path: str | Path = DEFAULT_DB_PATH, fresh: bool = True) -> duckdb.DuckDBPyConnection:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if fresh and db_path.exists():
        db_path.unlink()
    return duckdb.connect(str(db_path))


def _create_table(conn: duckdb.DuckDBPyConnection, name: str, frame: pd.DataFrame) -> None:
    view_name = f"_src_{name}"
    conn.register(view_name, frame)
    conn.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM {view_name}")
    conn.unregister(view_name)


def scenario_thresholds_frame(scenarios: list[Scenario]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for scenario in scenarios:
        for metric, expectation in sorted(scenario.expectations.items()):
            rows.append(
                {
                    "scenario_id": scenario.id,
                    "title": scenario.title,
                    "category": scenario.category,
                    "severity": scenario.severity,
                    "scenario_version": scenario.version,
                    "metric": metric,
                    "op": expectation.op,
                    "threshold_value": expectation.value,
                }
            )
    return pd.DataFrame(
        rows,
        columns=[
            "scenario_id", "title", "category", "severity",
            "scenario_version", "metric", "op", "threshold_value",
        ],
    )


def requirements_frame(requirements: list[Requirement]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "requirement_id": req.id,
                "text": req.text,
                "category": req.category,
                "criticality": req.criticality,
            }
            for req in requirements
        ],
        columns=["requirement_id", "text", "category", "criticality"],
    )


def scenario_requirements_frame(scenarios: list[Scenario]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"scenario_id": scenario.id, "requirement_id": requirement_id}
            for scenario in scenarios
            for requirement_id in scenario.requirement_ids
        ],
        columns=["scenario_id", "requirement_id"],
    )


def load_logs(conn: duckdb.DuckDBPyConnection, data_dir: str | Path = DEFAULT_DATA_DIR) -> dict[str, int]:
    data_dir = Path(data_dir)
    paths = {
        "runs": data_dir / "runs.csv",
        "events": data_dir / "events.csv",
        "telemetry": data_dir / "telemetry.csv",
    }
    missing = [str(path) for path in paths.values() if not path.exists()]
    if missing:
        raise FileNotFoundError(
            "missing simulation logs; run `python -m scenariolab.cli simulate` first: "
            + ", ".join(missing)
        )
    frames = {
        "runs": pd.read_csv(paths["runs"], dtype=RUN_DTYPES),
        "events": pd.read_csv(paths["events"], dtype=EVENT_DTYPES),
        "telemetry": pd.read_csv(paths["telemetry"], dtype=TELEMETRY_DTYPES),
    }
    for name, frame in frames.items():
        _create_table(conn, name, frame)
    return {name: len(frame) for name, frame in frames.items()}


def build_db(
    data_dir: str | Path = DEFAULT_DATA_DIR,
    db_path: str | Path = DEFAULT_DB_PATH,
    scenarios: list[Scenario] | None = None,
    requirements: list[Requirement] | None = None,
) -> duckdb.DuckDBPyConnection:
    """Create a file-backed DuckDB with logs, indexes, views, and thresholds."""
    conn = connect(db_path, fresh=True)
    counts = load_logs(conn, data_dir)

    if scenarios is None:
        from .scenarios import load_scenarios

        scenarios = load_scenarios()
    if requirements is None:
        from .scenarios import load_requirements

        requirements = load_requirements()
    _create_table(conn, "scenario_thresholds", scenario_thresholds_frame(scenarios))
    _create_table(conn, "requirements", requirements_frame(requirements))
    _create_table(conn, "scenario_requirements", scenario_requirements_frame(scenarios))

    conn.execute("CREATE INDEX idx_events_run_type ON events(run_id, event_type)")
    conn.execute("CREATE INDEX idx_events_type ON events(event_type)")
    conn.execute("CREATE INDEX idx_telemetry_run_mode ON telemetry(run_id, mode)")
    conn.execute("CREATE INDEX idx_runs_scenario ON runs(scenario_id)")
    conn.execute("CREATE INDEX idx_scenario_requirements_req ON scenario_requirements(requirement_id)")
    conn.execute(VIEWS)
    pass_fail_sql = (SQL_DIR / "scenario_pass_fail.sql").read_text(encoding="utf-8").strip()
    conn.execute(
        "CREATE OR REPLACE VIEW v_scenario_pass_fail AS " + pass_fail_sql.rstrip(";")
    )
    conn.execute("CHECKPOINT")

    counts["thresholds"] = len(scenarios)
    counts["db_path"] = str(db_path)  # type: ignore[assignment]
    return conn


def run_sql_file(
    conn: duckdb.DuckDBPyConnection,
    path: str | Path,
    params: dict[str, Any] | None = None,
) -> pd.DataFrame:
    """Execute a SQL file and return a DataFrame. Named ``$params`` are supported."""
    path = Path(path)
    if not path.is_absolute():
        path = SQL_DIR / path
    sql = path.read_text(encoding="utf-8")
    if params:
        return conn.execute(sql, params).fetch_df()
    return conn.execute(sql).fetch_df()


def query_df(conn: duckdb.DuckDBPyConnection, sql: str, params: dict[str, Any] | None = None) -> pd.DataFrame:
    if params:
        return conn.execute(sql, params).fetch_df()
    return conn.execute(sql).fetch_df()
