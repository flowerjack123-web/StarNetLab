from __future__ import annotations

from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from .errors import ScenarioValidationError
from .io import load_document

DEFAULT_SCHEMA = Path(__file__).resolve().parents[2] / "schemas" / "scenario.schema.json"


def validate_scenario(data: dict[str, Any], schema_path: Path = DEFAULT_SCHEMA) -> None:
    schema = load_document(schema_path)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    failures = sorted(validator.iter_errors(data), key=lambda item: list(item.absolute_path))
    messages = [f"{_path(error.absolute_path)}: {error.message}" for error in failures]
    messages.extend(_semantic_errors(data))
    if messages:
        raise ScenarioValidationError("scenario validation failed:\n- " + "\n- ".join(messages))


def _path(parts: Any) -> str:
    rendered = ".".join(str(part) for part in parts)
    return rendered or "$"


def _semantic_errors(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    nodes = data.get("nodes", [])
    node_ids = [node.get("id") for node in nodes]
    known = set(node_ids)
    duplicates = sorted({node_id for node_id in node_ids if node_ids.count(node_id) > 1})
    if duplicates:
        errors.append(f"nodes: duplicate ids: {', '.join(duplicates)}")

    link_ids: list[str] = []
    for index, link in enumerate(data.get("links", [])):
        link_ids.append(link.get("id"))
        for endpoint in link.get("endpoints", []):
            if endpoint not in known:
                errors.append(f"links.{index}.endpoints: unknown node {endpoint!r}")
    duplicate_links = sorted({link_id for link_id in link_ids if link_ids.count(link_id) > 1})
    if duplicate_links:
        errors.append(f"links: duplicate ids: {', '.join(duplicate_links)}")

    trajectory_ids = [item.get("id") for item in data.get("trajectories", [])]
    for index, node in enumerate(nodes):
        trajectory = node.get("trajectory")
        if trajectory and trajectory not in set(trajectory_ids):
            errors.append(f"nodes.{index}.trajectory: unknown trajectory {trajectory!r}")

    duration = data.get("clock", {}).get("duration_s", 0)
    for index, workload in enumerate(data.get("workloads", [])):
        if workload.get("ue") not in known:
            errors.append(f"workloads.{index}.ue: unknown node {workload.get('ue')!r}")
        if workload.get("target") not in known:
            errors.append(f"workloads.{index}.target: unknown node {workload.get('target')!r}")
        if workload.get("start_s", 0) + workload.get("duration_s", 0) > duration:
            errors.append(f"workloads.{index}: extends beyond clock.duration_s")

    for role, node_id in data.get("deployment", {}).get("placements", {}).items():
        if node_id not in known:
            errors.append(f"deployment.placements.{role}: unknown node {node_id!r}")

    previous = -1.0
    for index, event in enumerate(data.get("timeline", [])):
        at_s = event.get("at_s", -1)
        if at_s < previous:
            errors.append(f"timeline.{index}.at_s: events must be sorted")
        if at_s > duration:
            errors.append(f"timeline.{index}.at_s: exceeds clock.duration_s")
        previous = at_s
        target = event.get("target")
        action = event.get("action")
        if action == "link_set" and target not in set(link_ids):
            errors.append(f"timeline.{index}.target: unknown link {target!r}")
        if action == "link_set":
            params = event.get("params", {})
            if "state" in params and params["state"] not in {"up", "down"}:
                errors.append(f"timeline.{index}.params.state: must be 'up' or 'down'")
            for name in {"delay_ms", "loss_pct"} & params.keys():
                if not isinstance(params[name], (int, float)) or params[name] < 0:
                    errors.append(f"timeline.{index}.params.{name}: must be non-negative")
            if "bandwidth_mbps" in params and (
                not isinstance(params["bandwidth_mbps"], (int, float)) or params["bandwidth_mbps"] <= 0
            ):
                errors.append(f"timeline.{index}.params.bandwidth_mbps: must be positive")
            if isinstance(params.get("loss_pct"), (int, float)) and params["loss_pct"] > 100:
                errors.append(f"timeline.{index}.params.loss_pct: must not exceed 100")
        if action in {"start", "stop", "fail", "recover", "user_move", "migrate_nf"}:
            source = target.split(":", 1)[0] if isinstance(target, str) else target
            if source not in known:
                errors.append(f"timeline.{index}.target: unknown node {target!r}")
        if action == "migrate_nf" and event.get("params", {}).get("destination") not in known:
            errors.append(f"timeline.{index}.params.destination: unknown destination")
    return errors
