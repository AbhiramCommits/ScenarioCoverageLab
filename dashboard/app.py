"""Streamlit dashboard for scenario behavior results.

All data is read from the file-backed DuckDB database with SQL.  Metric
definitions are reused from the reviewed ``sql/*.sql`` files where possible.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scenariolab.db import SQL_DIR  # noqa: E402

DB_PATH = Path(os.environ.get("SCENARIOLAB_DB", ROOT / "data" / "scenariolab.duckdb"))
MILE_M = 1609.344


st.set_page_config(page_title="ScenarioCoverageLab", page_icon="🚗", layout="wide")


@st.cache_data(ttl=5)
def query(sql: str) -> pd.DataFrame:
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        return conn.execute(sql).fetch_df()
    finally:
        conn.close()


@st.cache_data(ttl=5)
def query_file(path: str) -> pd.DataFrame:
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        return conn.execute(Path(path).read_text(encoding="utf-8")).fetch_df()
    finally:
        conn.close()


def _empty(message: str) -> None:
    st.info(message)


if not DB_PATH.exists():
    st.error(
        f"DuckDB database not found at {DB_PATH}. "
        "Run `make run` (or `python -m scenariolab.cli all`) first."
    )
    st.stop()

st.title("ScenarioCoverageLab")
st.caption(
    "Off-nominal AV behavior test campaign · deterministic kinematic fleet · "
    "SQL metrics on DuckDB"
)

counts = query(
    "SELECT (SELECT COUNT(*) FROM runs) AS runs, "
    "(SELECT COUNT(*) FROM events) AS events, "
    "(SELECT COUNT(DISTINCT scenario_id) FROM runs) AS scenarios, "
    "(SELECT MIN(seed) FROM runs) AS seed"
).iloc[0]
header_cols = st.columns(4)
header_cols[0].metric("Fleet runs", f"{int(counts['runs']):,}")
header_cols[1].metric("Scenarios", int(counts["scenarios"]))
header_cols[2].metric("Event log rows", f"{int(counts['events']):,}")
header_cols[3].metric("Campaign seed", int(counts["seed"]))

scenario_meta = query(
    "SELECT scenario_id, category, severity FROM runs GROUP BY 1, 2, 3 ORDER BY 1"
)
categories = sorted(scenario_meta["category"].unique().tolist())
severities = sorted(int(value) for value in scenario_meta["severity"].unique().tolist())

with st.sidebar:
    st.header("Filters")
    selected_categories = st.multiselect("Category", categories, default=categories)
    selected_severities = st.multiselect("Severity", severities, default=severities)
    st.caption("Filters apply to the scenario pass-rate view. Other tabs show the full fleet.")

tabs = st.tabs(
    ["Scenario pass rates", "Fleet fault rates", "Metric distributions", "Coverage matrix"]
)

# ---------------------------------------------------------------------------
# 1. Scenario pass rates
# ---------------------------------------------------------------------------
with tabs[0]:
    st.subheader("Scenario pass rates")
    st.caption(
        "Bar height is the fraction of a scenario's threshold checks that pass. "
        "Bars are red when any expectation fails."
    )
    pass_df = query(
        """
        SELECT scenario_id, title, category, severity,
               AVG(CAST(passed AS INTEGER)) AS pass_rate,
               BOOL_AND(passed) AS all_passed,
               COUNT(*) AS checks
        FROM v_scenario_pass_fail
        GROUP BY scenario_id, title, category, severity
        ORDER BY category, scenario_id
        """
    )
    filtered = pass_df[
        pass_df["category"].isin(selected_categories)
        & pass_df["severity"].isin(selected_severities)
    ]
    if filtered.empty:
        _empty("No scenarios match the selected filters.")
    else:
        fig, ax = plt.subplots(figsize=(12, max(4.5, 0.34 * len(filtered))))
        colors = ["#2e7d32" if passed else "#c62828" for passed in filtered["all_passed"]]
        bars = ax.barh(filtered["scenario_id"], filtered["pass_rate"], color=colors)
        ax.set_xlim(0, 1.08)
        ax.set_xlabel("Share of threshold checks passing")
        ax.set_title("Scenario pass rate (red = at least one failed expectation)")
        ax.invert_yaxis()
        ax.grid(axis="x", alpha=0.25)
        for bar, (_, row) in zip(bars, filtered.iterrows(), strict=False):
            ax.text(
                min(bar.get_width() + 0.01, 1.04),
                bar.get_y() + bar.get_height() / 2,
                f"{row['pass_rate'] * 100:.0f}%  ({row['checks']} checks)",
                va="center",
                fontsize=8,
            )
        fig.tight_layout()
        st.pyplot(fig, width="stretch")
        plt.close(fig)

        overall = query(
            "SELECT BOOL_AND(passed) AS all_passed, "
            "COUNT(DISTINCT scenario_id) AS scenarios FROM v_scenario_pass_fail"
        ).iloc[0]
        passing = query(
            "SELECT COUNT(*) AS n FROM (SELECT scenario_id FROM v_scenario_pass_fail "
            "GROUP BY scenario_id HAVING BOOL_AND(passed))"
        ).iloc[0]["n"]
        st.metric(
            "Overall scenario pass rate",
            f"{int(passing)}/{int(overall['scenarios'])} "
            f"({100 * int(passing) / int(overall['scenarios']):.1f}%)",
        )
        st.dataframe(
            filtered[["scenario_id", "title", "category", "severity", "pass_rate", "checks"]],
            width="stretch",
            hide_index=True,
        )

# ---------------------------------------------------------------------------
# 2. Fleet fault rates
# ---------------------------------------------------------------------------
with tabs[1]:
    st.subheader("Fleet fault rates")
    rate_df = query_file(str(SQL_DIR / "fault_rate_per_1k_miles.sql"))
    category_rates = rate_df[rate_df["scope"] == "category"]
    fleet_rate = rate_df[rate_df["scope"] == "fleet"].iloc[0]

    left, right = st.columns([1, 1.4])
    with left:
        fig, ax = plt.subplots(figsize=(6, 4))
        ax.bar(
            category_rates["category"],
            category_rates["fault_rate_per_1k_miles"],
            color="#1565c0",
        )
        ax.axhline(
            fleet_rate["fault_rate_per_1k_miles"],
            color="#c62828",
            linestyle="--",
            linewidth=1,
            label=f"Fleet {fleet_rate['fault_rate_per_1k_miles']:,.0f}/1k mi",
        )
        ax.set_ylabel("Fault injections per 1,000 simulated miles")
        ax.set_title("Fault rate by category")
        ax.tick_params(axis="x", rotation=20)
        ax.legend(fontsize=8)
        ax.grid(axis="y", alpha=0.25)
        fig.tight_layout()
        st.pyplot(fig, width="stretch")
        plt.close(fig)

    with right:
        day_size = 60
        trend = query(
            f"""
            WITH per_day AS (
                SELECT 1 + CAST(run_index / {day_size} AS INTEGER) AS fleet_day,
                       COUNT(*) AS runs,
                       SUM(distance_m) AS distance_m
                FROM runs
                GROUP BY 1
            ),
            faults AS (
                SELECT 1 + CAST(r.run_index / {day_size} AS INTEGER) AS fleet_day,
                       COUNT(*) AS faults
                FROM events e
                JOIN runs r ON e.run_id = r.run_id
                WHERE e.event_type = 'fault_injected'
                GROUP BY 1
            )
            SELECT d.fleet_day, d.runs, f.faults,
                   d.distance_m / {MILE_M} AS distance_miles,
                   f.faults * 1609344.0 / d.distance_m AS fault_rate_per_1k_miles
            FROM per_day d
            JOIN faults f USING (fleet_day)
            ORDER BY d.fleet_day
            """
        )
        fig, ax = plt.subplots(figsize=(7.5, 4))
        ax.plot(
            trend["fleet_day"],
            trend["fault_rate_per_1k_miles"],
            marker="o",
            markersize=3,
            color="#6a1b9a",
        )
        ax.set_xlabel(f"Simulated fleet day ({day_size} runs/day)")
        ax.set_ylabel("Faults per 1,000 miles")
        ax.set_title("Fleet fault-rate trend across simulated days")
        ax.grid(alpha=0.25)
        fig.tight_layout()
        st.pyplot(fig, width="stretch")
        plt.close(fig)

    st.caption(
        f"Fleet total: {int(fleet_rate['faults']):,} injected faults over "
        f"{fleet_rate['distance_miles']:,.1f} simulated miles "
        f"({fleet_rate['fault_rate_per_1k_miles']:,.0f} per 1,000 miles). "
        "Rate is high by design: every scripted run contains a fault injection."
    )
    st.dataframe(
        category_rates[
            ["category", "faults", "distance_miles", "fault_rate_per_1k_miles"]
        ],
        width="stretch",
        hide_index=True,
    )

# ---------------------------------------------------------------------------
# 3. Metric distributions
# ---------------------------------------------------------------------------
with tabs[2]:
    st.subheader("Metric distributions")
    tts = query(
        """
        SELECT safe_stop_t - fault_t AS time_to_safe_stop_s
        FROM v_run_timeline
        WHERE fault_t IS NOT NULL AND safe_stop_t IS NOT NULL
        """
    )["time_to_safe_stop_s"]
    handoff = query(
        """
        SELECT ra_connected_t - ra_request_t AS handoff_latency_s
        FROM v_run_timeline
        WHERE ra_request_t IS NOT NULL AND ra_connected_t IS NOT NULL
        """
    )["handoff_latency_s"]
    tts_p95 = query(
        "SELECT QUANTILE_CONT(safe_stop_t - fault_t, 0.95) AS p95 "
        "FROM v_run_timeline WHERE safe_stop_t IS NOT NULL"
    ).iloc[0]["p95"]
    handoff_p95 = query(
        "SELECT QUANTILE_CONT(ra_connected_t - ra_request_t, 0.95) AS p95 "
        "FROM v_run_timeline WHERE ra_connected_t IS NOT NULL"
    ).iloc[0]["p95"]

    cols = st.columns(2)
    cols[0].metric("Time-to-safe-stop p95", f"{tts_p95:.2f} s", f"n={len(tts):,}")
    cols[1].metric(
        "RA handoff latency p95", f"{handoff_p95:.2f} s", f"n={len(handoff):,}"
    )

    fig, axes = plt.subplots(1, 2, figsize=(12, 4))
    axes[0].hist(tts, bins=36, color="#1565c0", alpha=0.85)
    axes[0].axvline(tts_p95, color="#c62828", linestyle="--", label=f"p95={tts_p95:.2f}s")
    axes[0].set_title("Time to safe stop")
    axes[0].set_xlabel("seconds")
    axes[0].set_ylabel("runs")
    axes[0].legend(fontsize=8)

    axes[1].hist(handoff, bins=30, color="#6a1b9a", alpha=0.85)
    axes[1].axvline(
        handoff_p95, color="#c62828", linestyle="--", label=f"p95={handoff_p95:.2f}s"
    )
    axes[1].set_title("Remote-assistance handoff latency")
    axes[1].set_xlabel("seconds")
    axes[1].set_ylabel("requests")
    axes[1].legend(fontsize=8)

    for ax in axes:
        ax.grid(alpha=0.25)
    fig.tight_layout()
    st.pyplot(fig, width="stretch")
    plt.close(fig)

# ---------------------------------------------------------------------------
# 4. Coverage matrix
# ---------------------------------------------------------------------------
with tabs[3]:
    st.subheader("Requirement coverage matrix")
    st.caption(
        "Green = scenario covers requirement and passes; red = covers but fails; "
        "grey = not linked. Orange rows are uncovered requirements."
    )
    requirements_df = query(
        "SELECT requirement_id, criticality, status, covering_scenarios "
        "FROM requirement_coverage ORDER BY requirement_id"
    )
    scenarios_df = query(
        "SELECT scenario_id, scenario_passed FROM scenario_coverage ORDER BY scenario_id"
    )
    links_df = query("SELECT scenario_id, requirement_id FROM scenario_requirements")

    scenario_ids = scenarios_df["scenario_id"].tolist()
    passed = dict(
        zip(
            scenarios_df["scenario_id"],
            scenarios_df["scenario_passed"],
            strict=False,
        )
    )
    links = set(zip(links_df["scenario_id"], links_df["requirement_id"], strict=False))
    status_map = dict(
        zip(requirements_df["requirement_id"], requirements_df["status"], strict=False)
    )

    matrix = pd.DataFrame(index=requirements_df["requirement_id"], columns=scenario_ids)
    for requirement_id in matrix.index:
        for scenario_id in scenario_ids:
            linked = (scenario_id, requirement_id) in links
            if linked:
                matrix.loc[requirement_id, scenario_id] = "pass" if passed[scenario_id] else "fail"
            else:
                matrix.loc[requirement_id, scenario_id] = "."

    display = matrix.copy()
    display.insert(0, "Status", requirements_df.set_index("requirement_id")["status"])
    display.insert(0, "Criticality", requirements_df.set_index("requirement_id")["criticality"])

    def _style(row: pd.Series) -> list[str]:
        styles: list[str] = []
        requirement_status = status_map.get(row.name, "uncovered")
        for column in row.index:
            if column in ("Status", "Criticality"):
                styles.append("font-weight: 600;")
            elif requirement_status == "uncovered":
                styles.append("background-color: #f4b183; color: #4a2500;")
            elif row[column] == "pass":
                styles.append("background-color: #a5d6a7; color: #123d16;")
            elif row[column] == "fail":
                styles.append("background-color: #ef9a9a; color: #5b1111;")
            else:
                styles.append("background-color: #eeeeee; color: #999999;")
        return styles

    styled = display.style.apply(_style, axis=1)
    st.dataframe(styled, width="stretch", height=560)
    st.dataframe(
        requirements_df[["requirement_id", "criticality", "status", "covering_scenarios"]],
        width="stretch",
        hide_index=True,
    )
