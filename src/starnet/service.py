from __future__ import annotations

from pathlib import Path
from typing import Any

from .compiler import compile_scenario
from .containerlab import generate_topology
from .io import load_document, write_json, write_yaml
from .networking import build_address_plan, build_route_trace
from .validation import validate_scenario


def compile_artifacts(scenario_path: Path, output_dir: Path) -> dict[str, Any]:
    scenario = load_document(scenario_path)
    validate_scenario(scenario)
    trace = compile_scenario(scenario)
    topology = generate_topology(scenario)
    address_plan = build_address_plan(scenario)
    route_plan = build_route_trace(trace, address_plan)
    output_dir.mkdir(parents=True, exist_ok=True)
    trace_path = output_dir / "trace.json"
    topology_path = output_dir / "topology.clab.yaml"
    address_plan_path = output_dir / "address-plan.json"
    route_plan_path = output_dir / "route-plan.json"
    write_json(trace_path, trace)
    write_yaml(topology_path, topology)
    write_json(address_plan_path, address_plan)
    write_json(route_plan_path, route_plan)
    return {
        "scenario": scenario,
        "trace": trace,
        "topology": topology,
        "address_plan": address_plan,
        "route_plan": route_plan,
        "trace_path": trace_path,
        "topology_path": topology_path,
        "address_plan_path": address_plan_path,
        "route_plan_path": route_plan_path,
    }


def dry_run_summary(artifacts: dict[str, Any]) -> dict[str, Any]:
    scenario, trace = artifacts["scenario"], artifacts["trace"]
    return {
        "scenario": scenario["metadata"]["name"],
        "nodes": len(scenario["nodes"]),
        "links": len(scenario["links"]),
        "events": len(scenario.get("timeline", [])),
        "frames": len(trace["frames"]),
        "deployment_policy": scenario["deployment"]["policy"],
        "stable_upf": scenario["deployment"]["stable_upf"],
        "would_execute": [
            "containerlab deploy",
            "apply initial tc/netem link state",
            "stage and switch deterministic routes",
            "execute ICMP workloads and deterministic timeline",
            "evaluate assertions and write report",
        ],
    }
