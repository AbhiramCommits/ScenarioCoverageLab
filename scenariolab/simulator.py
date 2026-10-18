"""Deterministic fixed-timestep off-nominal behavior simulator.

Each scenario run is a lightweight longitudinal kinematic simulation.  The
purpose is behavioral coverage, not vehicle dynamics fidelity: the simulator
produces reproducible fault-injection, response, remote-assistance, and
minimal-risk-condition event timelines that the SQL metric layer can analyze.

Every random draw comes from ``numpy.random.default_rng`` seeded by a hash of
``(global seed, scenario id, run index)``.  Draw order is fixed, so the same
seed always produces byte-identical log files.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .schema import Scenario

DT = 0.05
TELEMETRY_EVERY = 4  # 0.05 s * 4 = 0.2 s
G = 9.81
DEFAULT_SEED = 20270601
METERS_PER_MILE = 1609.344
RA_REQUEST_OFFSET_S = 0.2
RA_GUIDANCE_OFFSET_S = 0.4
RA_RESOLVE_OFFSET_S = 1.5
DEGRADED_HOLD_S = 1.0
RESUME_ACCEL_MPS2 = 1.5

RUN_COLUMNS = [
    "run_id",
    "run_index",
    "scenario_id",
    "scenario_version",
    "category",
    "severity",
    "seed",
    "sim_duration_s",
    "distance_m",
    "ended_in_safe_stop",
    "ra_requested",
    "ra_resolved",
    "outcome",
]
EVENT_COLUMNS = ["event_id", "run_id", "t_s", "event_type", "detail"]
TELEMETRY_COLUMNS = ["run_id", "t_s", "speed_mps", "accel_mps2", "mode", "sensor_health_pct"]


@dataclass
class RunLog:
    run: dict[str, Any]
    events: list[dict[str, Any]] = field(default_factory=list)
    telemetry: list[tuple[Any, ...]] = field(default_factory=list)


def derive_run_seed(seed: int, scenario_id: str, run_index: int) -> int:
    """Stable 64-bit seed derived from the campaign seed and run identity."""
    digest = hashlib.sha256(f"{seed}:{scenario_id}:{run_index}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=False)


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _fmt(value: float) -> str:
    return f"{value:.3f}"


def _effective_decel(scenario: Scenario, friction: float) -> float:
    limit = float(scenario.params.get("decel_limit_mps2", 6.0))
    return max(0.5, min(limit, friction * G * 0.65))


def simulate_run(scenario: Scenario, run_index: int, seed: int) -> RunLog:
    run_seed = derive_run_seed(seed, scenario.id, run_index)
    rng = np.random.default_rng(run_seed)
    params = scenario.params

    speed0 = float(params["initial_speed_mps"])
    t_fault = float(params["fault_onset_s"])
    behavior = scenario.behavior
    fault_type = str(params.get("fault_type", "unspecified"))
    p_ra = float(params.get("p_ra", 0.0))
    ra_response = float(params.get("ra_response_delay_s", 2.5))
    timeout_s = float(params.get("ra_timeout_s", 10.0))

    # Fixed draw order: never branch before all draws are made.
    detection = _clamp(float(params.get("detect_delay_s", 0.3)) * math.exp(rng.normal(0.0, 0.15)), 0.05, 30.0)
    reaction = _clamp(float(params.get("reaction_delay_s", 0.3)) * float(rng.uniform(0.90, 1.15)), 0.02, 10.0)
    friction = _clamp(float(params.get("road_friction", 0.9)) * float(rng.uniform(0.95, 1.05)), 0.05, 1.4)
    operator_delay = _clamp(ra_response * math.exp(rng.normal(0.0, 0.12)), 0.1, 120.0)
    ra_draw = float(rng.random())
    clear_delay = max(
        0.0,
        float(params.get("blockage_clear_s", 0.0)) * float(rng.uniform(0.85, 1.15)),
    )

    decel = _effective_decel(scenario, friction)
    t_detect = t_fault + detection
    t_brake = t_detect + reaction

    degraded_speed = float(params.get("degraded_speed_mps", 0.0))
    if behavior == "degraded_stop":
        degraded_speed = _clamp(degraded_speed, 0.0, speed0)
        t_degraded_end = t_brake + max(0.0, (speed0 - degraded_speed) / decel)
        t_stop = t_degraded_end + DEGRADED_HOLD_S + degraded_speed / decel
    else:
        t_degraded_end = t_brake
        t_stop = t_brake + speed0 / decel

    # Remote assistance is triggered after the vehicle has stopped.
    requests_ra = behavior in ("blocked_ra", "ra_guidance", "timeout_hold") or (
        behavior in ("safe_stop", "degraded_stop") and ra_draw < p_ra
    )
    t_request = t_stop + RA_REQUEST_OFFSET_S
    t_connected = t_request + operator_delay
    timed_out = requests_ra and behavior == "timeout_hold" and operator_delay > timeout_s
    t_timeout = t_request + timeout_s

    t_guidance = t_connected + RA_GUIDANCE_OFFSET_S
    if behavior in ("blocked_ra", "ra_guidance"):
        t_clear = max(t_connected + 0.5, t_request + clear_delay)
        t_resolved = t_clear if behavior == "blocked_ra" else t_guidance + RA_RESOLVE_OFFSET_S
    else:
        t_clear = math.nan
        t_resolved = t_guidance + RA_RESOLVE_OFFSET_S

    resumes = behavior in ("blocked_ra", "ra_guidance") and not timed_out
    resume_speed = float(params.get("resume_speed_mps", 4.0))
    resume_duration = float(params.get("resume_duration_s", 3.0))
    t_resume_start = t_resolved + 0.5 if resumes else math.inf
    t_accel_end = t_resume_start + resume_speed / RESUME_ACCEL_MPS2 if resumes else math.inf
    t_resume_end = t_accel_end + resume_duration if resumes else math.inf

    if timed_out:
        t_end_raw = t_timeout + 2.0
        outcome = "timeout_hold"
    elif resumes:
        t_end_raw = t_resume_end + 1.0
        outcome = "blocked_resolved" if behavior == "blocked_ra" else "guidance_resolved"
    elif requests_ra:
        t_end_raw = t_resolved + 1.0
        outcome = "safe_stop_ra_resolved"
    else:
        t_end_raw = t_stop + 1.0
        outcome = "safe_stop"
    t_end = math.ceil(t_end_raw / DT) * DT

    def speed_at(t: float) -> float:
        if t < t_fault:
            return speed0
        if t < t_brake:
            return speed0
        if behavior == "degraded_stop":
            if t < t_degraded_end:
                return max(degraded_speed, speed0 - decel * (t - t_brake))
            if t < t_degraded_end + DEGRADED_HOLD_S:
                return degraded_speed
            if t < t_stop:
                return max(0.0, degraded_speed - decel * (t - t_degraded_end - DEGRADED_HOLD_S))
        elif t < t_stop:
            return max(0.0, speed0 - decel * (t - t_brake))
        if resumes:
            if t < t_resume_start:
                return 0.0
            if t < t_accel_end:
                return min(resume_speed, RESUME_ACCEL_MPS2 * (t - t_resume_start))
            return resume_speed
        return 0.0

    def accel_at(t: float) -> float:
        eps = DT / 2.0
        return (speed_at(t + eps) - speed_at(max(0.0, t - eps))) / (eps * 2.0)

    def mode_at(t: float) -> str:
        if t < t_fault:
            return "nominal"
        if t < t_detect:
            return "nominal"
        if behavior == "degraded_stop" and t < t_stop:
            return "degraded"
        if t < t_brake:
            return "degraded" if behavior == "degraded_stop" else "fault_handling"
        if t < t_stop:
            return "braking"
        if requests_ra and not timed_out:
            if t < t_connected:
                return "remote_assist"
            if t < t_resolved:
                return "remote_assist"
        if t < t_resume_start:
            return "minimal_risk"
        return "resuming"

    sensor_health = 100.0 - float(params.get("sensor_dropout_pct", 0.0))

    events: list[dict[str, Any]] = []

    def add_event(t: float, event_type: str, detail: str) -> None:
        events.append({"t_s": t, "event_type": event_type, "detail": detail})

    add_event(
        t_fault,
        "fault_injected",
        f"fault_type={fault_type}; speed_mps={_fmt(speed0)}; behavior={behavior}",
    )
    add_event(
        t_detect,
        "fault_detected",
        f"detection_latency_s={_fmt(detection)}; friction={_fmt(friction)}",
    )
    if behavior == "degraded_stop":
        add_event(
            t_detect,
            "degraded_mode_entered",
            f"degraded_speed_mps={_fmt(degraded_speed)}; sensor_health_pct={_fmt(sensor_health)}",
        )
    add_event(
        t_brake,
        "braking_started",
        f"reaction_delay_s={_fmt(reaction)}; command_decel_mps2={_fmt(decel)}",
    )
    add_event(
        t_stop,
        "safe_stop_reached",
        f"time_to_stop_s={_fmt(t_stop - t_fault)}; distance_m={_fmt(_distance_to(t_stop, speed_at))}",
    )
    if requests_ra:
        add_event(
            t_request,
            "ra_requested",
            f"reason={behavior}; operator_delay_s={_fmt(operator_delay)}",
        )
        if timed_out:
            add_event(
                t_timeout,
                "timeout",
                f"ra_timeout_s={_fmt(timeout_s)}; held_at_minimal_risk=true",
            )
        else:
            add_event(
                t_connected,
                "ra_operator_connected",
                f"handoff_latency_s={_fmt(t_connected - t_request)}",
            )
            add_event(
                t_guidance,
                "ra_guidance_applied",
                f"guidance_kind={'bypass' if behavior == 'blocked_ra' else 'maneuver'}",
            )
            if behavior == "blocked_ra":
                add_event(
                    t_clear,
                    "blockage_cleared",
                    f"clearance_s={_fmt(t_clear - t_request)}",
                )
            add_event(
                t_resolved,
                "ra_resolved",
                f"resolution_s={_fmt(t_resolved - t_request)}",
            )

    # Integrate distance on the fixed grid.
    n_steps = int(round(t_end / DT))
    distance = 0.0
    for step in range(n_steps):
        distance += speed_at((step + 0.5) * DT) * DT

    telemetry: list[tuple[Any, ...]] = []
    for step in range(0, n_steps + 1, TELEMETRY_EVERY):
        t = step * DT
        if t > t_end + 1e-9:
            break
        telemetry.append(
            (
                None,  # filled with run_id by caller
                round(t, 3),
                round(max(0.0, speed_at(t)), 4),
                round(accel_at(t), 4) if abs(accel_at(t)) > 1e-6 else 0.0,
                mode_at(t),
                round(sensor_health, 2),
            )
        )

    events.sort(key=lambda event: (event["t_s"], event["event_type"]))
    run = {
        "run_id": None,
        "run_index": run_index,
        "scenario_id": scenario.id,
        "scenario_version": scenario.version,
        "category": scenario.category,
        "severity": scenario.severity,
        "seed": seed,
        "sim_duration_s": round(t_end, 3),
        "distance_m": round(distance, 4),
        "ended_in_safe_stop": True,
        "ra_requested": bool(requests_ra),
        "ra_resolved": bool(requests_ra and not timed_out),
        "outcome": outcome,
    }
    return RunLog(run=run, events=events, telemetry=telemetry)


def _distance_to(t_stop: float, speed_at) -> float:
    """Approximate distance-to-stop for event detail only (not mileage)."""
    return float(sum(speed_at(i * DT + DT / 2) * DT for i in range(int(t_stop / DT))))


def simulate_fleet(
    scenarios: list[Scenario],
    seed: int = DEFAULT_SEED,
    out_dir: str | Path = "data",
    verbose: bool = True,
) -> dict[str, Any]:
    """Simulate all runs and write runs.csv, events.csv, telemetry.csv."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()

    run_rows: list[dict[str, Any]] = []
    event_rows: list[dict[str, Any]] = []
    telemetry_rows: list[tuple[Any, ...]] = []

    for scenario in scenarios:
        for run_index in range(scenario.runs):
            log = simulate_run(scenario, run_index, seed)
            run_id = f"{scenario.id}-R{run_index:04d}-S{seed}"
            log.run["run_id"] = run_id
            run_rows.append(log.run)
            for seq, event in enumerate(log.events):
                event_rows.append(
                    {
                        "event_id": f"{run_id}-E{seq:04d}",
                        "run_id": run_id,
                        "t_s": round(float(event["t_s"]), 3),
                        "event_type": event["event_type"],
                        "detail": event["detail"],
                    }
                )
            for row in log.telemetry:
                telemetry_rows.append((run_id, *row[1:]))

    runs_df = pd.DataFrame(run_rows, columns=RUN_COLUMNS).sort_values("run_id", kind="stable")
    events_df = pd.DataFrame(event_rows, columns=EVENT_COLUMNS).sort_values(
        ["run_id", "t_s", "event_id"], kind="stable"
    )
    telemetry_df = pd.DataFrame(telemetry_rows, columns=TELEMETRY_COLUMNS).sort_values(
        ["run_id", "t_s"], kind="stable"
    )

    paths = {
        "runs": out_dir / "runs.csv",
        "events": out_dir / "events.csv",
        "telemetry": out_dir / "telemetry.csv",
    }
    runs_df.to_csv(paths["runs"], index=False, float_format="%.6f", lineterminator="\n")
    events_df.to_csv(paths["events"], index=False, float_format="%.6f", lineterminator="\n")
    telemetry_df.to_csv(paths["telemetry"], index=False, float_format="%.6f", lineterminator="\n")

    digest = hashlib.sha256()
    for name in ("runs", "events", "telemetry"):
        digest.update(paths[name].read_bytes())
    wall_seconds = time.perf_counter() - started
    total_distance_m = float(runs_df["distance_m"].sum())

    summary = {
        "seed": seed,
        "scenarios": len(scenarios),
        "runs": int(len(runs_df)),
        "events": int(len(events_df)),
        "telemetry_samples": int(len(telemetry_df)),
        "total_distance_m": round(total_distance_m, 2),
        "total_distance_miles": round(total_distance_m / METERS_PER_MILE, 3),
        "wall_clock_s": round(wall_seconds, 3),
        "log_sha256": digest.hexdigest(),
        "files": {name: str(path) for name, path in paths.items()},
    }
    (out_dir / "simulation_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )

    if verbose:
        print(f"Simulated {summary['runs']} fleet runs across {summary['scenarios']} scenarios.")
        print(
            f"Total simulated distance: {summary['total_distance_miles']:.2f} miles "
            f"({summary['total_distance_m']:.0f} m)."
        )
        print(f"Wall-clock simulation time: {summary['wall_clock_s']:.2f} s.")
        print(f"Log checksum (sha256): {summary['log_sha256']}")
        print(f"Wrote logs to {out_dir}/runs.csv, events.csv, telemetry.csv")
    return summary


def load_simulation_summary(data_dir: str | Path = "data") -> dict[str, Any]:
    path = Path(data_dir) / "simulation_summary.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))
