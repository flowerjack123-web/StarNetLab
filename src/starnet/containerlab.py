from __future__ import annotations

from typing import Any

from .networking import interface_map


def generate_topology(scenario: dict[str, Any]) -> dict[str, Any]:
    """Generate a deterministic Containerlab topology using Linux nodes."""
    nodes: dict[str, Any] = {}
    for node in sorted(scenario["nodes"], key=lambda item: item["id"]):
        nodes[node["id"]] = {
            "kind": "linux",
            "image": node.get("images", {}).get("node", "starnet-node:0.2.0"),
            "cap-add": ["NET_ADMIN", "NET_RAW"],
            "labels": {
                "starnet.kind": node["kind"],
                "starnet.roles": ",".join(sorted(node["roles"])),
            },
            "exec": ["/sbin/ip link set dev lo up"],
        }
    interfaces = interface_map(scenario)
    links: list[dict[str, Any]] = []
    for link in sorted(scenario["links"], key=lambda item: item["id"]):
        left, right = link["endpoints"]
        links.append({
            "endpoints": [
                f"{left}:{interfaces[link['id']][left]}",
                f"{right}:{interfaces[link['id']][right]}",
            ],
        })
    return {"name": scenario["metadata"]["name"], "topology": {"nodes": nodes, "links": links}}
