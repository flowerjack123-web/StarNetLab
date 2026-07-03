from __future__ import annotations

import copy
import hashlib
import json
from decimal import Decimal
from typing import Any


def compile_scenario(scenario: dict[str, Any]) -> dict[str, Any]:
    """Compile a validated scenario into a stable, tick-based topology trace."""
    canonical = json.dumps(scenario, sort_keys=True, separators=(",", ":")).encode()
    events = sorted(
        enumerate(scenario.get("timeline", [])),
        key=lambda item: (Decimal(str(item[1]["at_s"])), item[0]),
    )
    tick = Decimal(str(scenario["clock"]["tick_s"]))
    duration = Decimal(str(scenario["clock"]["duration_s"]))
    times = sorted(set(_tick_times(duration, tick)) | {Decimal(str(event["at_s"])) for _, event in events})
    nodes = {
        node["id"]: {"status": "up", "position": copy.deepcopy(node.get("position"))}
        for node in sorted(scenario["nodes"], key=lambda item: item["id"])
    }
    links = {
        link["id"]: {
            "endpoints": list(link["endpoints"]),
            "delay_ms": link["delay_ms"],
            "bandwidth_mbps": link["bandwidth_mbps"],
            "loss_pct": link["loss_pct"],
            "desired_state": link["state"],
        }
        for link in sorted(scenario["links"], key=lambda item: item["id"])
    }
    frames: list[dict[str, Any]] = []
    cursor = 0
    for at_s in times:
        applied: list[dict[str, Any]] = []
        while cursor < len(events) and Decimal(str(events[cursor][1]["at_s"])) <= at_s:
            sequence, event = events[cursor]
            _apply_event(nodes, links, event)
            applied.append({"sequence": sequence, **copy.deepcopy(event)})
            cursor += 1
        link_snapshots = []
        for link_id, state in links.items():
            snapshot = {"id": link_id, **copy.deepcopy(state)}
            endpoints_up = all(nodes[node]["status"] == "up" for node in state["endpoints"])
            snapshot["effective_state"] = "up" if state["desired_state"] == "up" and endpoints_up else "down"
            link_snapshots.append(snapshot)
        frames.append({
            "at_s": _number(at_s),
            "nodes": [{"id": key, **copy.deepcopy(value)} for key, value in nodes.items()],
            "links": link_snapshots,
            "events": applied,
        })
    return {
        "trace_version": 1,
        "scenario": scenario["metadata"]["name"],
        "source_sha256": hashlib.sha256(canonical).hexdigest(),
        "seed": scenario["seed"],
        "clock": copy.deepcopy(scenario["clock"]),
        "deployment": copy.deepcopy(scenario["deployment"]),
        "frames": frames,
    }


def _tick_times(duration: Decimal, tick: Decimal) -> list[Decimal]:
    values: list[Decimal] = []
    current = Decimal(0)
    while current <= duration:
        values.append(current)
        current += tick
    if not values or values[-1] != duration:
        values.append(duration)
    return values


def _apply_event(nodes: dict[str, Any], links: dict[str, Any], event: dict[str, Any]) -> None:
    action, target, params = event["action"], event["target"], event.get("params", {})
    if action == "link_set":
        links[target].update({
            key: value for key, value in params.items()
            if key in {"delay_ms", "bandwidth_mbps", "loss_pct"}
        })
        if "state" in params:
            links[target]["desired_state"] = params["state"]
    elif action in {"stop", "fail"}:
        nodes[target.split(":", 1)[0]]["status"] = "down"
    elif action in {"start", "recover"}:
        nodes[target.split(":", 1)[0]]["status"] = "up"
    elif action == "user_move" and "position" in params:
        nodes[target]["position"] = copy.deepcopy(params["position"])
    # migrate_nf stays declarative until the runtime's six-step protocol exists.


def _number(value: Decimal) -> int | float:
    integral = value.to_integral_value()
    return int(integral) if value == integral else float(value)
