from __future__ import annotations

import operator
import re
from concurrent.futures import ThreadPoolExecutor
import subprocess
import time
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .errors import StarNetError
from .io import write_json
from .networking import build_route_plan
from .observability import EventWriter, MetricRegistry, MetricsServer

SAFE_ID = re.compile(r"^[a-z][a-z0-9_-]{0,62}$")
PING_LINE = re.compile(r"^\[(?P<epoch>\d+(?:\.\d+)?)\].*time[=<](?P<rtt>\d+(?:\.\d+)?) ?ms")
PING_SUMMARY = re.compile(r"(?P<sent>\d+) packets transmitted, (?P<received>\d+)(?: packets)? received")
OPERATORS: dict[str, Callable[[float, float], bool]] = {
    "lt": operator.lt, "lte": operator.le, "eq": operator.eq,
    "gte": operator.ge, "gt": operator.gt,
}


@dataclass
class WorkloadProcess:
    definition: dict[str, Any]
    process: subprocess.Popen[str]
    started_epoch: float


class CommandAdapter:
    """The only privileged boundary. Every command is a fixed argument vector."""

    def __init__(self, lab_name: str) -> None:
        if not SAFE_ID.fullmatch(lab_name):
            raise StarNetError(f"unsafe lab name: {lab_name!r}")
        self.lab_name = lab_name
        self.active_tables: dict[str, int] = {}

    def run(self, args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(args, text=True, capture_output=True, check=False)
        if check and result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip()
            raise StarNetError(f"command failed ({result.returncode}): {args[0]}: {detail[:500]}")
        return result

    def deploy(self, topology_path: Path) -> None:
        self.run(["containerlab", "deploy", "--topo", str(topology_path)])

    def destroy(self, topology_path: Path) -> None:
        self.run(["containerlab", "destroy", "--topo", str(topology_path)], check=False)

    def exec(self, node: str, args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
        if not SAFE_ID.fullmatch(node):
            raise StarNetError(f"unsafe node id: {node!r}")
        return self.run(["docker", "exec", self.container(node), *args], check=check)

    def container(self, node: str) -> str:
        return f"clab-{self.lab_name}-{node}"

    def start_ping(self, node: str, source: str, target: str, workload: dict[str, Any]) -> WorkloadProcess:
        interval = str(workload.get("interval_ms", 1000) / 1000)
        duration = str(int(float(workload["duration_s"]) + 0.999))
        payload = str(workload.get("payload_bytes", 56))
        args = [
            "docker", "exec", self.container(node), "/bin/ping", "-D", "-n",
            "-I", source, "-i", interval, "-w", duration, "-W", "1", "-s", payload, target,
        ]
        process = subprocess.Popen(args, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return WorkloadProcess(workload, process, time.time())


class NetworkRuntime:
    def __init__(self, adapter: CommandAdapter, address_plan: dict[str, Any]) -> None:
        self.adapter = adapter
        self.address_plan = address_plan

    def configure_initial(self, frame: dict[str, Any]) -> float:
        for node, record in sorted(self.address_plan["nodes"].items()):
            self.adapter.exec(node, ["/sbin/ip", "link", "set", "dev", "lo", "up"])
            self.adapter.exec(node, ["/sbin/ip", "address", "replace", record["loopback"], "dev", "lo"])
            self.adapter.exec(node, ["/sbin/sysctl", "-qw", "net.ipv4.ip_forward=1"])
        for link in sorted(frame["links"], key=lambda item: item["id"]):
            for endpoint in self.address_plan["links"][link["id"]]["endpoints"]:
                self.adapter.exec(endpoint["node"], ["/sbin/ip", "address", "replace", endpoint["address"], "dev", endpoint["interface"]])
        return self.reconcile(frame)

    def reconcile(self, frame: dict[str, Any]) -> float:
        started = time.monotonic()
        links = sorted(frame["links"], key=lambda item: item["id"])
        with ThreadPoolExecutor(max_workers=max(1, len(links))) as pool:
            for future in [pool.submit(self._apply_link, link) for link in links]:
                future.result()
        self._apply_routes(build_route_plan(frame, self.address_plan))
        return time.monotonic() - started

    def _apply_link(self, link: dict[str, Any]) -> None:
        endpoints = self.address_plan["links"][link["id"]]["endpoints"]
        if link["effective_state"] == "down":
            for endpoint in endpoints:
                self.adapter.exec(endpoint["node"], ["/sbin/ip", "link", "set", "dev", endpoint["interface"], "down"])
            return
        for endpoint in endpoints:
            self.adapter.exec(endpoint["node"], ["/sbin/ip", "link", "set", "dev", endpoint["interface"], "up"])
            self.adapter.exec(endpoint["node"], [
                "/sbin/tc", "qdisc", "replace", "dev", endpoint["interface"], "root", "netem",
                "delay", f"{link['delay_ms']}ms",
                "rate", f"{link['bandwidth_mbps']}mbit",
                "loss", f"{link['loss_pct']}%",
            ])

    def _apply_routes(self, route_plan: dict[str, Any]) -> None:
        switched: list[tuple[str, int | None, int]] = []
        staged = []
        for node, routes in sorted(route_plan["routes"].items()):
            previous = self.adapter.active_tables.get(node)
            table = 101 if previous == 100 else 100
            staged.append((node, routes, previous, table))

        with ThreadPoolExecutor(max_workers=max(1, len(staged))) as pool:
            futures = [
                pool.submit(self._stage_routes, node, routes, table)
                for node, routes, _, table in staged
            ]
            for future in futures:
                future.result()

        try:
            for node, _, previous, table in staged:
                self._switch_rule(node, previous, table)
                switched.append((node, previous, table))
                self.adapter.active_tables[node] = table
        except StarNetError:
            for node, previous, table in reversed(switched):
                if previous is not None:
                    self.adapter.exec(node, [
                        "/sbin/ip", "rule", "add", "priority", str(previous), "lookup", str(previous)
                    ], check=False)
                    self.adapter.exec(node, [
                        "/sbin/ip", "rule", "del", "priority", str(table)
                    ], check=False)
                    self.adapter.active_tables[node] = previous
            raise

    def _stage_routes(self, node: str, routes: list[dict[str, Any]], table: int) -> None:
        self.adapter.exec(node, [
            "/sbin/ip", "route", "flush", "table", str(table)
        ], check=False)
        for route in routes:
            self.adapter.exec(node, [
                "/sbin/ip", "route", "replace", "table", str(table), route["destination"],
                "via", route["via"], "dev", route["dev"],
            ])

    def _switch_rule(self, node: str, previous: int | None, table: int) -> None:
        self.adapter.exec(node, [
            "/sbin/ip", "rule", "add", "priority", str(table), "lookup", str(table)
        ])
        if previous is None:
            return
        try:
            self.adapter.exec(node, [
                "/sbin/ip", "rule", "del", "priority", str(previous)
            ])
        except StarNetError:
            self.adapter.exec(node, [
                "/sbin/ip", "rule", "del", "priority", str(table)
            ], check=False)
            raise


def run_live(
    artifacts: dict[str, Any],
    output_dir: Path,
    *,
    metrics_port: int = 9108,
    keep_lab: bool = False,
    adapter: CommandAdapter | None = None,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    scenario, trace = artifacts["scenario"], artifacts["trace"]
    if scenario["clock"].get("realtime_factor", 1) != 1:
        raise StarNetError("live runtime currently requires clock.realtime_factor: 1")
    unsupported = [item["id"] for item in scenario.get("workloads", []) if item["protocol"] != "icmp"]
    if unsupported:
        raise StarNetError(
            "live runtime currently supports ICMP workloads only: " + ", ".join(unsupported))
    adapter = adapter or CommandAdapter(scenario["metadata"]["name"])
    writer = EventWriter(output_dir / "events.jsonl")
    registry = MetricRegistry()
    server = MetricsServer(registry, metrics_port)
    runtime = NetworkRuntime(adapter, artifacts["address_plan"])
    actions: list[dict[str, Any]] = []
    processes: list[WorkloadProcess] = []
    deployed = False
    software_versions = _runtime_versions(adapter)
    started_epoch = 0.0
    start = 0.0
    try:
        adapter.deploy(artifacts["topology_path"])
        deployed = True
        convergence = runtime.configure_initial(trace["frames"][0])
        registry.set("starnet_route_convergence_seconds", convergence)
        if scenario.get("metrics", {}).get("prometheus", True):
            server.start()
        started_epoch = time.time()
        start = monotonic()
        writer.write({"type": "runtime_ready", "at_s": 0, "convergence_s": convergence})

        frames = [frame for frame in trace["frames"] if frame["events"] and frame["at_s"] > 0]
        schedule: list[tuple[float, int, str, Any]] = []
        for index, workload in enumerate(scenario.get("workloads", [])):
            schedule.append((float(workload["start_s"]), 0, "workload", (index, workload)))
        for index, frame in enumerate(frames):
            schedule.append((float(frame["at_s"]), 1, "frame", (index, frame)))
        for at_s, _, kind, payload in sorted(schedule):
            remaining = start + at_s - monotonic()
            if remaining > 0:
                sleep(remaining)
            if kind == "workload":
                _, workload = payload
                target = artifacts["address_plan"]["nodes"][workload["target"]]["loopback"].split("/")[0]
                source = artifacts["address_plan"]["nodes"][workload["ue"]]["loopback"].split("/")[0]
                process = adapter.start_ping(workload["ue"], source, target, workload)
                processes.append(process)
                writer.write({"type": "workload_started", "at_s": at_s, "workload": workload["id"]})
            else:
                _, frame = payload
                actual = monotonic() - start
                convergence = runtime.reconcile(frame)
                registry.set("starnet_route_convergence_seconds", convergence)
                for event in frame["events"]:
                    action = {
                        "action": event["action"], "target": event["target"],
                        "planned_at_s": at_s, "actual_at_s": actual,
                        "convergence_s": convergence,
                    }
                    actions.append(action)
                    registry.inc("starnet_actions_total")
                    writer.write({"type": "action_applied", **action})

        remaining = start + float(scenario["clock"]["duration_s"]) - monotonic()
        if remaining > 0:
            sleep(remaining)
        samples = _collect_workloads(processes, started_epoch, artifacts, registry, writer)
        report = _build_report(artifacts, actions, samples, started_epoch, time.time())
        report["software_versions"] = software_versions
        write_json(output_dir / "report.json", report)
        writer.write({"type": "run_completed", "assertions_passed": report["assertions_passed"]})
        return report
    finally:
        server.stop()
        for item in processes:
            if item.process.poll() is None:
                item.process.terminate()
                item.process.wait(timeout=3)
        if deployed and not keep_lab:
            adapter.destroy(artifacts["topology_path"])


def _runtime_versions(adapter: CommandAdapter) -> dict[str, str]:
    docker = adapter.run([
        "docker", "version", "--format", "{{.Server.Version}}"
    ]).stdout.strip()
    compose = adapter.run([
        "docker", "compose", "version", "--short"
    ]).stdout.strip()
    image = adapter.run([
        "docker", "image", "inspect", "starnet-node:0.2.0",
        "--format", "{{.Id}}",
    ]).stdout.strip()
    containerlab_output = adapter.run(["containerlab", "version"]).stdout
    match = re.search(r"version:\s+([^\s\x1b]+)", containerlab_output)
    return {
        "docker_engine": docker,
        "docker_compose": compose,
        "containerlab": match.group(1) if match else "unknown",
        "runtime_image": image,
    }


def parse_ping_output(output: str, started_epoch: float) -> dict[str, Any]:
    successes = []
    for line in output.splitlines():
        match = PING_LINE.search(line)
        if match:
            successes.append({
                "at_s": max(0.0, float(match.group("epoch")) - started_epoch),
                "rtt_ms": float(match.group("rtt")),
            })
    summary = PING_SUMMARY.search(output)
    sent = int(summary.group("sent")) if summary else len(successes)
    received = int(summary.group("received")) if summary else len(successes)
    return {"sent": sent, "received": received, "successes": successes}


def _collect_workloads(
    processes: list[WorkloadProcess], started_epoch: float, artifacts: dict[str, Any],
    registry: MetricRegistry, writer: EventWriter,
) -> list[dict[str, Any]]:
    samples = []
    initial_routes = artifacts["route_plan"]["frames"][0]["routes"]
    for item in processes:
        output, _ = item.process.communicate(timeout=float(item.definition["duration_s"]) + 3)
        parsed = parse_ping_output(output, started_epoch)
        route = next(
            route for route in initial_routes[item.definition["ue"]]
            if route["destination_node"] == item.definition["target"]
        )
        payload = int(item.definition.get("payload_bytes", 56)) + 28
        parsed.update({
            "id": item.definition["id"],
            "ue": item.definition["ue"],
            "target": item.definition["target"],
            "hops": route["hops"],
            "byte_hops": parsed["received"] * payload * route["hops"] * 2,
        })
        registry.inc("starnet_probes_sent_total", parsed["sent"])
        registry.inc("starnet_probes_received_total", parsed["received"])
        if parsed["successes"]:
            registry.set("starnet_rtt_milliseconds", sum(x["rtt_ms"] for x in parsed["successes"]) / len(parsed["successes"]))
        writer.write({"type": "workload_completed", "workload": parsed["id"], "sent": parsed["sent"], "received": parsed["received"]})
        samples.append(parsed)
    return samples


def _build_report(
    artifacts: dict[str, Any], actions: list[dict[str, Any]], samples: list[dict[str, Any]],
    started_epoch: float, finished_epoch: float,
) -> dict[str, Any]:
    sent = sum(item["sent"] for item in samples)
    received = sum(item["received"] for item in samples)
    rtts = [point["rtt_ms"] for item in samples for point in item["successes"]]
    metrics = {
        "success_rate": received / sent if sent else 0.0,
        "rtt_ms": statistics.median(rtts) if rtts else 0.0,
        "byte_hops": sum(item["byte_hops"] for item in samples),
        "route_convergence_time": max((item["convergence_s"] for item in actions), default=0.0),
    }
    link_change = next((item["planned_at_s"] for item in actions if item["action"] == "link_set"), None)
    failure = next((item["planned_at_s"] for item in actions if item["action"] in {"fail", "stop"}), None)
    recovery = next((item["actual_at_s"] for item in actions if item["action"] in {"recover", "start"}), None)
    if link_change is not None and failure is not None:
        before = [point["rtt_ms"] for item in samples for point in item["successes"] if point["at_s"] < link_change]
        after = [point["rtt_ms"] for item in samples for point in item["successes"] if link_change <= point["at_s"] < failure]
        metrics["rtt_change_ms"] = (
            statistics.median(after) - statistics.median(before) if before and after else 0.0
        )
    if recovery is not None:
        first = min(
            (point["at_s"] for item in samples for point in item["successes"] if point["at_s"] >= recovery),
            default=None,
        )
        metrics["recovery_time"] = (
            first - recovery if first is not None else max(0.0, finished_epoch - started_epoch - recovery)
        )
    assertion_results = []
    for assertion in artifacts["scenario"].get("assertions", []):
        measured = metrics.get(assertion["metric"])
        if measured is None:
            actual = None
            passed = False
        else:
            actual = float(measured)
            passed = OPERATORS[assertion["operator"]](actual, float(assertion["value"]))
        assertion_results.append({**assertion, "actual": actual, "passed": passed})
    required_passed = all(item["passed"] for item in assertion_results if item.get("required", True))
    return {
        "report_version": 1,
        "scenario": artifacts["trace"]["scenario"],
        "source_sha256": artifacts["trace"]["source_sha256"],
        "started_at_epoch": started_epoch,
        "finished_at_epoch": finished_epoch,
        "duration_s": finished_epoch - started_epoch,
        "actions": actions,
        "workloads": samples,
        "metrics": metrics,
        "assertions": assertion_results,
        "assertions_passed": required_passed,
    }
