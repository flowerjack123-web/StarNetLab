from __future__ import annotations

import heapq
import ipaddress
from collections import defaultdict
from typing import Any


ADDRESS_PLAN_VERSION = 1
ROUTE_PLAN_VERSION = 1
LINK_POOL = ipaddress.ip_network("10.200.0.0/16")
LOOPBACK_POOL = ipaddress.ip_network("10.255.0.0/16")


def interface_map(scenario: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Return link -> node -> interface using stable Containerlab ordering."""
    counters: defaultdict[str, int] = defaultdict(int)
    result: dict[str, dict[str, str]] = {}
    for link in sorted(scenario["links"], key=lambda item: item["id"]):
        result[link["id"]] = {}
        for node in link["endpoints"]:
            counters[node] += 1
            result[link["id"]][node] = f"eth{counters[node]}"
    return result


def build_address_plan(scenario: dict[str, Any]) -> dict[str, Any]:
    interfaces = interface_map(scenario)
    nodes: dict[str, dict[str, str]] = {}
    for index, node in enumerate(sorted(scenario["nodes"], key=lambda item: item["id"]), start=1):
        address = LOOPBACK_POOL.network_address + index
        nodes[node["id"]] = {"loopback": f"{address}/32"}

    links: dict[str, Any] = {}
    subnets = LINK_POOL.subnets(new_prefix=30)
    for link in sorted(scenario["links"], key=lambda item: item["id"]):
        subnet = next(subnets)
        hosts = list(subnet.hosts())
        endpoint_records = []
        for index, node in enumerate(link["endpoints"]):
            endpoint_records.append({
                "node": node,
                "interface": interfaces[link["id"]][node],
                "address": f"{hosts[index]}/{subnet.prefixlen}",
                "peer_address": str(hosts[1 - index]),
            })
        links[link["id"]] = {"subnet": str(subnet), "endpoints": endpoint_records}
    return {
        "address_plan_version": ADDRESS_PLAN_VERSION,
        "link_pool": str(LINK_POOL),
        "loopback_pool": str(LOOPBACK_POOL),
        "nodes": nodes,
        "links": links,
    }


def build_route_plan(frame: dict[str, Any], address_plan: dict[str, Any]) -> dict[str, Any]:
    """Compute deterministic shortest paths for one compiled topology frame."""
    adjacency: defaultdict[str, list[tuple[str, float, str]]] = defaultdict(list)
    for link in frame["links"]:
        if link["effective_state"] != "up":
            continue
        left, right = link["endpoints"]
        weight = float(link["delay_ms"])
        adjacency[left].append((right, weight, link["id"]))
        adjacency[right].append((left, weight, link["id"]))
    for neighbors in adjacency.values():
        neighbors.sort(key=lambda item: (item[0], item[2]))

    node_ids = sorted(address_plan["nodes"])
    routes: dict[str, list[dict[str, Any]]] = {node: [] for node in node_ids}
    unreachable: dict[str, list[str]] = {node: [] for node in node_ids}
    for source in node_ids:
        paths = _dijkstra(source, adjacency)
        for destination in node_ids:
            if destination == source:
                continue
            if destination not in paths:
                unreachable[source].append(destination)
                continue
            distance, path, first_link = paths[destination]
            endpoint = _endpoint(address_plan, first_link, source)
            routes[source].append({
                "destination_node": destination,
                "destination": address_plan["nodes"][destination]["loopback"],
                "via": endpoint["peer_address"],
                "dev": endpoint["interface"],
                "hops": len(path) - 1,
                "path": list(path),
                "total_delay_ms": distance,
            })
    return {
        "route_plan_version": ROUTE_PLAN_VERSION,
        "at_s": frame["at_s"],
        "routes": routes,
        "unreachable": unreachable,
        "link_states": {
            link["id"]: link["effective_state"]
            for link in sorted(frame["links"], key=lambda item: item["id"])
        },
    }


def build_route_trace(trace: dict[str, Any], address_plan: dict[str, Any]) -> dict[str, Any]:
    return {
        "route_trace_version": 1,
        "scenario": trace["scenario"],
        "source_sha256": trace["source_sha256"],
        "frames": [build_route_plan(frame, address_plan) for frame in trace["frames"]],
    }


def _dijkstra(
    source: str, adjacency: dict[str, list[tuple[str, float, str]]]
) -> dict[str, tuple[float, tuple[str, ...], str]]:
    best: dict[str, tuple[float, tuple[str, ...], str]] = {source: (0.0, (source,), "")}
    queue: list[tuple[float, tuple[str, ...], str, str]] = [(0.0, (source,), source, "")]
    while queue:
        distance, path, node, first_link = heapq.heappop(queue)
        if best.get(node) != (distance, path, first_link):
            continue
        for neighbor, weight, link_id in adjacency.get(node, []):
            candidate = (distance + weight, path + (neighbor,), first_link or link_id)
            if neighbor not in best or candidate < best[neighbor]:
                best[neighbor] = candidate
                heapq.heappush(queue, (candidate[0], candidate[1], neighbor, candidate[2]))
    return best


def _endpoint(address_plan: dict[str, Any], link_id: str, node: str) -> dict[str, str]:
    return next(
        endpoint for endpoint in address_plan["links"][link_id]["endpoints"]
        if endpoint["node"] == node
    )
