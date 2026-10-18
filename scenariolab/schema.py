"""Scenario and requirement schemas for ScenarioCoverageLab.

The schema is deliberately small and explicit: scenario authors declare the
off-nominal maneuver, its parameters, and the metric thresholds the behavior
must satisfy.  Validation is strict so a typo in a scenario file fails the
build instead of silently producing meaningless metrics.
"""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field
from typing import Any

SCHEMA_VERSION = 1

CATEGORIES = (
    "sensor_fault",
    "degraded_mode",
    "stuck_blocked",
    "remote_assistance",
)

BEHAVIORS = (
    "safe_stop",       # detect fault, brake to a stop, optionally summon RA
    "degraded_stop",   # enter degraded mode, slow down, then stop
    "blocked_ra",      # blocked by an obstacle, request RA, resume when clear
    "ra_guidance",     # stopped and awaiting remote guidance, then resume
    "timeout_hold",    # RA never connects; hold at minimal risk condition
)

FAULT_TYPES = (
    "lidar_dropout",
    "camera_blinding",
    "imu_bias",
    "radar_dropout",
    "compute_restart",
    "brake_degradation",
    "gps_loss",
    "thermal_derating",
    "construction_blockage",
    "double_park",
    "debris_blockage",
    "unprotected_left",
    "occlusion_handoff",
    "operator_unreachable",
)

METRIC_OPS = ("<=", "<", ">=", ">")

METRIC_NAMES = (
    "intervention_rate",
    "time_to_safe_stop_s",
    "handoff_latency_p95_s",
    "reaction_time_p95_s",
    "fault_rate_per_1k_miles",
    "degraded_mode_dwell_s",
    "ra_resolution_rate",
)

CATEGORY_LABELS = {
    "sensor_fault": "Sensor fault",
    "degraded_mode": "Degraded mode",
    "stuck_blocked": "Stuck / blocked",
    "remote_assistance": "Remote assistance",
}

CRITICALITIES = ("low", "medium", "high")
CRITICALITY_WEIGHTS = {"low": 1, "medium": 2, "high": 3}

SCENARIO_ID_RE = re.compile(r"^[A-Z]{2,4}-\d{3}$")
REQUIREMENT_ID_RE = re.compile(r"^REQ-[A-Z]{2,4}-\d{2}$")

# param name -> (python type, minimum, maximum, required)
PARAM_SPECS: dict[str, tuple[type, float | None, float | None, bool]] = {
    "initial_speed_mps": (float, 0.0, 60.0, True),
    "fault_onset_s": (float, 0.0, 120.0, True),
    "behavior": (str, None, None, True),
    "fault_type": (str, None, None, False),
    "ra_response_delay_s": (float, 0.0, 60.0, False),
    "blockage_clear_s": (float, 0.0, 120.0, False),
    "road_friction": (float, 0.05, 1.5, False),
    "sensor_dropout_pct": (float, 0.0, 100.0, False),
    "p_ra": (float, 0.0, 1.0, False),
    "detect_delay_s": (float, 0.0, 10.0, False),
    "reaction_delay_s": (float, 0.0, 10.0, False),
    "decel_limit_mps2": (float, 0.1, 12.0, False),
    "degraded_speed_mps": (float, 0.0, 30.0, False),
    "ra_timeout_s": (float, 0.1, 60.0, False),
    "resume_speed_mps": (float, 0.0, 30.0, False),
    "resume_duration_s": (float, 0.0, 60.0, False),
    "detection_reliability": (float, 0.0, 1.0, False),
    "lane_change": (bool, None, None, False),
}


class ScenarioValidationError(ValueError):
    """Raised when one or more scenario/requirement definitions are invalid."""

    def __init__(self, problems: list[str], source: str | None = None):
        self.problems = list(problems)
        prefix = f"{source}: " if source else ""
        message = f"{prefix}{len(self.problems)} validation problem(s):\n" + "\n".join(
            f"  - {p}" for p in self.problems
        )
        super().__init__(message)


@dataclass
class Requirement:
    id: str
    text: str
    category: str
    criticality: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Expectation:
    op: str
    value: float

    def to_dict(self) -> dict[str, Any]:
        return {"op": self.op, "value": self.value}

    def evaluate(self, measured: float) -> bool:
        if self.op == "<=":
            return measured <= self.value
        if self.op == "<":
            return measured < self.value
        if self.op == ">=":
            return measured >= self.value
        if self.op == ">":
            return measured > self.value
        raise ValueError(f"unsupported operator {self.op!r}")


@dataclass
class Scenario:
    id: str
    title: str
    category: str
    description: str
    severity: int
    requirement_ids: list[str]
    params: dict[str, Any]
    expectations: dict[str, Expectation]
    runs: int
    version: int
    source_file: str = field(default="", compare=False)

    @property
    def behavior(self) -> str:
        return str(self.params["behavior"])

    def to_dict(self, include_source: bool = False) -> dict[str, Any]:
        data = {
            "id": self.id,
            "title": self.title,
            "category": self.category,
            "description": self.description,
            "severity": self.severity,
            "requirement_ids": list(self.requirement_ids),
            "params": dict(self.params),
            "expectations": {k: v.to_dict() for k, v in self.expectations.items()},
            "runs": self.runs,
            "version": self.version,
        }
        if include_source:
            data["source_file"] = self.source_file
        return data

    def fingerprint_payload(self) -> dict[str, Any]:
        """Definition content that must invalidate the coverage matrix hash."""
        return {
            "id": self.id,
            "version": self.version,
            "category": self.category,
            "severity": self.severity,
            "requirement_ids": sorted(self.requirement_ids),
            "params": self.params,
            "expectations": {k: v.to_dict() for k, v in sorted(self.expectations.items())},
            "runs": self.runs,
        }


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def validate_scenario_dict(data: Any, source: str = "") -> tuple[Scenario | None, list[str]]:
    """Validate one raw scenario mapping.

    Returns ``(scenario, problems)``.  A scenario is returned only when there
    are no problems.  All problems are collected so authors can fix a file in
    one pass.
    """
    problems: list[str] = []
    if not isinstance(data, dict):
        return None, [f"{source}: expected a mapping, got {type(data).__name__}"]

    sid = data.get("id")
    if not isinstance(sid, str) or not SCENARIO_ID_RE.match(sid):
        problems.append(f"{source}: id must match AA-000 to AAAA-000 (got {sid!r})")

    title = data.get("title")
    if not isinstance(title, str) or not title.strip():
        problems.append(f"{source}: title must be a non-empty string")

    category = data.get("category")
    if category not in CATEGORIES:
        problems.append(
            f"{source}: category {category!r} is not one of {', '.join(CATEGORIES)}"
        )

    description = data.get("description")
    if not isinstance(description, str) or not description.strip():
        problems.append(f"{source}: description must be a non-empty string")

    severity = data.get("severity")
    if not isinstance(severity, int) or isinstance(severity, bool) or severity not in (1, 2, 3):
        problems.append(f"{source}: severity must be an integer 1, 2, or 3 (got {severity!r})")

    req_ids = data.get("requirement_ids")
    if not isinstance(req_ids, list) or not req_ids:
        problems.append(f"{source}: requirement_ids must be a non-empty list")
        req_ids = []
    else:
        for rid in req_ids:
            if not isinstance(rid, str) or not REQUIREMENT_ID_RE.match(rid):
                problems.append(f"{source}: invalid requirement id {rid!r}")
        if len(set(req_ids)) != len(req_ids):
            problems.append(f"{source}: requirement_ids contains duplicates")

    raw_params = data.get("params")
    params: dict[str, Any] = {}
    if not isinstance(raw_params, dict):
        problems.append(f"{source}: params must be a mapping")
        raw_params = {}
    for name, spec in PARAM_SPECS.items():
        py_type, lo, hi, required = spec
        if name not in raw_params:
            if required:
                problems.append(f"{source}: params.{name} is required")
            continue
        value = raw_params[name]
        if name == "behavior":
            if value not in BEHAVIORS:
                problems.append(
                    f"{source}: params.behavior {value!r} must be one of {', '.join(BEHAVIORS)}"
                )
            params[name] = value
            continue
        if name == "fault_type":
            if value not in FAULT_TYPES:
                problems.append(f"{source}: params.fault_type {value!r} is not a known fault type")
            params[name] = value
            continue
        if name == "lane_change":
            if not isinstance(value, bool):
                problems.append(f"{source}: params.lane_change must be a boolean")
            params[name] = value
            continue
        if not _is_number(value):
            problems.append(f"{source}: params.{name} must be a finite number (got {value!r})")
            continue
        if lo is not None and value < lo:
            problems.append(f"{source}: params.{name} must be >= {lo} (got {value})")
        if hi is not None and value > hi:
            problems.append(f"{source}: params.{name} must be <= {hi} (got {value})")
        params[name] = float(value)
    for name in raw_params:
        if name not in PARAM_SPECS:
            problems.append(f"{source}: unknown param {name!r}")

    behavior = params.get("behavior")
    if behavior in ("blocked_ra", "ra_guidance", "timeout_hold") and "ra_response_delay_s" not in params:
        problems.append(f"{source}: params.ra_response_delay_s is required for behavior {behavior}")
    if behavior == "timeout_hold" and "ra_timeout_s" not in params:
        problems.append(f"{source}: params.ra_timeout_s is required for behavior timeout_hold")

    raw_exp = data.get("expectations")
    expectations: dict[str, Expectation] = {}
    if not isinstance(raw_exp, dict) or not raw_exp:
        problems.append(f"{source}: expectations must be a non-empty mapping")
        raw_exp = {}
    for metric, spec in raw_exp.items():
        if metric not in METRIC_NAMES:
            problems.append(
                f"{source}: unknown expectation metric {metric!r}; "
                f"supported: {', '.join(METRIC_NAMES)}"
            )
            continue
        if not isinstance(spec, dict):
            problems.append(f"{source}: expectations.{metric} must be a mapping with op and value")
            continue
        op = spec.get("op")
        value = spec.get("value")
        if op not in METRIC_OPS:
            problems.append(f"{source}: expectations.{metric}.op must be one of {METRIC_OPS}")
        if not _is_number(value):
            problems.append(f"{source}: expectations.{metric}.value must be a finite number")
        if op in METRIC_OPS and _is_number(value):
            expectations[metric] = Expectation(op=op, value=float(value))

    runs = data.get("runs")
    if not isinstance(runs, int) or isinstance(runs, bool) or runs < 1:
        problems.append(f"{source}: runs must be a positive integer (got {runs!r})")

    version = data.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        problems.append(f"{source}: version must be a positive integer (got {version!r})")

    known_fields = {
        "id", "title", "category", "description", "severity", "requirement_ids",
        "params", "expectations", "runs", "version",
    }
    for key in data:
        if key not in known_fields:
            problems.append(f"{source}: unknown field {key!r}")

    if problems:
        return None, problems
    return (
        Scenario(
            id=sid,
            title=title.strip(),
            category=category,
            description=description.strip(),
            severity=severity,
            requirement_ids=list(req_ids),
            params=params,
            expectations=expectations,
            runs=runs,
            version=version,
            source_file=source,
        ),
        [],
    )


def validate_requirement_dict(data: Any, source: str = "") -> tuple[Requirement | None, list[str]]:
    problems: list[str] = []
    if not isinstance(data, dict):
        return None, [f"{source}: expected a mapping, got {type(data).__name__}"]
    rid = data.get("id")
    if not isinstance(rid, str) or not REQUIREMENT_ID_RE.match(rid):
        problems.append(f"{source}: requirement id must match REQ-XX-00 (got {rid!r})")
    text = data.get("text")
    if not isinstance(text, str) or not text.strip():
        problems.append(f"{source}: text must be a non-empty string")
    category = data.get("category")
    if not isinstance(category, str) or not category.strip():
        problems.append(f"{source}: category must be a non-empty string")
    criticality = data.get("criticality")
    if criticality not in CRITICALITIES:
        problems.append(f"{source}: criticality must be one of {', '.join(CRITICALITIES)}")
    known_fields = {"id", "text", "category", "criticality"}
    for key in data:
        if key not in known_fields:
            problems.append(f"{source}: unknown field {key!r}")
    if problems:
        return None, problems
    return Requirement(id=rid, text=text.strip(), category=category, criticality=criticality), []
