"""Load and cross-validate the YAML scenario library and requirement catalog."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

import yaml

from .schema import (
    Requirement,
    Scenario,
    ScenarioValidationError,
    validate_requirement_dict,
    validate_scenario_dict,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SCENARIO_DIR = REPO_ROOT / "scenarios"
DEFAULT_REQUIREMENTS = REPO_ROOT / "requirements" / "requirements.yaml"


def _read_yaml(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return yaml.safe_load(handle)
    except yaml.YAMLError as exc:
        raise ScenarioValidationError([f"{path}: invalid YAML: {exc}"], source=str(path)) from exc
    except OSError as exc:
        raise ScenarioValidationError([f"cannot read {path}: {exc}"]) from exc


def load_requirements(path: str | Path = DEFAULT_REQUIREMENTS) -> list[Requirement]:
    """Load and validate the safety requirement catalog."""
    path = Path(path)
    raw = _read_yaml(path)
    if isinstance(raw, dict):
        entries = raw.get("requirements")
    else:
        entries = raw
    if not isinstance(entries, list) or not entries:
        raise ScenarioValidationError(
            [f"{path}: expected a non-empty 'requirements' list"], source=str(path)
        )

    problems: list[str] = []
    requirements: list[Requirement] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        source = f"{path.name}[{index}]"
        req, entry_problems = validate_requirement_dict(entry, source)
        problems.extend(entry_problems)
        if req is None:
            continue
        if req.id in seen:
            problems.append(f"{source}: duplicate requirement id {req.id}")
        seen.add(req.id)
        requirements.append(req)

    if problems:
        raise ScenarioValidationError(problems, source=str(path))
    return sorted(requirements, key=lambda req: req.id)


def _extract_entries(raw: Any) -> list[tuple[Any, int]]:
    if isinstance(raw, dict) and "scenarios" in raw:
        entries = raw["scenarios"]
    elif isinstance(raw, list):
        entries = raw
    else:
        entries = [raw]
    if not isinstance(entries, list):
        return []
    return list(enumerate(entries))


def load_scenarios(
    directory: str | Path = DEFAULT_SCENARIO_DIR,
    requirements: Iterable[Requirement] | str | Path | None = None,
) -> list[Scenario]:
    """Load every ``*.yaml``/``*.yml`` scenario and validate the whole library.

    Validation is library-wide: duplicate ids, unknown requirement ids, bad
    categories, and malformed thresholds are all reported together.
    """
    directory = Path(directory)
    if not directory.is_dir():
        raise ScenarioValidationError([f"scenario directory does not exist: {directory}"])

    if requirements is None:
        requirements = load_requirements(DEFAULT_REQUIREMENTS)
    elif isinstance(requirements, (str, Path)):
        requirements = load_requirements(requirements)
    requirement_ids = {req.id for req in requirements}

    paths = sorted(list(directory.glob("*.yaml")) + list(directory.glob("*.yml")))
    if not paths:
        raise ScenarioValidationError([f"no scenario YAML files found in {directory}"])

    problems: list[str] = []
    scenarios: list[Scenario] = []
    seen: set[str] = set()
    for path in paths:
        raw = _read_yaml(path)
        entries = _extract_entries(raw)
        if not entries:
            problems.append(f"{path.name}: expected a scenario mapping or a 'scenarios' list")
            continue
        for index, entry in entries:
            source = f"{path.name}[{index}]"
            scenario, entry_problems = validate_scenario_dict(entry, source)
            problems.extend(entry_problems)
            if scenario is None:
                continue
            if scenario.id in seen:
                problems.append(f"{source}: duplicate scenario id {scenario.id}")
                continue
            seen.add(scenario.id)
            for rid in scenario.requirement_ids:
                if rid not in requirement_ids:
                    problems.append(
                        f"{source}: unknown requirement id {rid} "
                        f"(not present in the requirement catalog)"
                    )
            scenario.source_file = str(path)
            scenarios.append(scenario)

    if problems:
        raise ScenarioValidationError(problems, source=str(directory))
    return sorted(scenarios, key=lambda scenario: scenario.id)


def scenario_summary(scenarios: Iterable[Scenario]) -> str:
    scenarios = list(scenarios)
    by_category: dict[str, int] = {}
    for scenario in scenarios:
        by_category[scenario.category] = by_category.get(scenario.category, 0) + 1
    parts = ", ".join(f"{cat}={count}" for cat, count in sorted(by_category.items()))
    total_runs = sum(scenario.runs for scenario in scenarios)
    return (
        f"{len(scenarios)} scenarios ({parts}), "
        f"{total_runs} planned fleet runs, versions: "
        + ", ".join(f"{s.id}=v{s.version}" for s in scenarios)
    )
