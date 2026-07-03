from __future__ import annotations

import copy
import subprocess
import unittest

from starnet.compiler import compile_scenario
from starnet.errors import StarNetError
from starnet.io import load_document
from starnet.networking import build_address_plan, build_route_plan, build_route_trace
from starnet.runtime import CommandAdapter, NetworkRuntime, _build_report, _runtime_versions, parse_ping_output

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MINIMAL = ROOT / "scenarios" / "minimal-4node.yaml"


class RecordingAdapter:
    def __init__(self, fail_rule_node: str | None = None) -> None:
        self.commands: list[tuple[str, tuple[str, ...], bool]] = []
        self.active_tables: dict[str, int] = {}
        self.fail_rule_node = fail_rule_node
        self.failed = False

    def exec(
        self, node: str, args: list[str], *, check: bool = True
    ) -> subprocess.CompletedProcess[str]:
        self.commands.append((node, tuple(args), check))
        if (
            node == self.fail_rule_node
            and args[:3] == ["/sbin/ip", "rule", "add"]
            and not self.failed
        ):
            self.failed = True
            raise StarNetError("injected route switch failure")
        return subprocess.CompletedProcess(args, 0, "", "")


    def run(self, args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
        if args[:2] == ["docker", "version"]:
            output = "28.2.2\n"
        elif args[:3] == ["docker", "compose", "version"]:
            output = "2.36.2\n"
        elif args[:3] == ["docker", "image", "inspect"]:
            output = "sha256:test\n"
        else:
            output = "version: 0.68.0\n"
        return subprocess.CompletedProcess(args, 0, output, "")


class NetworkPlanningTests(unittest.TestCase):
    def setUp(self) -> None:
        self.scenario = load_document(MINIMAL)
        self.trace = compile_scenario(self.scenario)
        self.addresses = build_address_plan(self.scenario)

    def test_addresses_are_deterministic(self) -> None:
        self.assertEqual(self.addresses, build_address_plan(copy.deepcopy(self.scenario)))
        self.assertEqual(self.addresses["nodes"]["core1"]["loopback"], "10.255.0.1/32")
        access = self.addresses["links"]["access"]
        self.assertEqual(access["subnet"], "10.200.0.0/30")
        self.assertEqual(access["endpoints"][0]["interface"], "eth1")

    def test_route_uses_delay_weight_and_reports_hops(self) -> None:
        plan = build_route_plan(self.trace["frames"][0], self.addresses)
        route = next(item for item in plan["routes"]["ue1"] if item["destination_node"] == "dn1")
        self.assertEqual(route["path"], ["ue1", "leo1", "core1", "dn1"])
        self.assertEqual(route["hops"], 3)
        self.assertEqual(route["total_delay_ms"], 24.0)

    def test_partition_marks_destination_unreachable(self) -> None:
        frame = next(item for item in self.trace["frames"] if item["at_s"] == 5)
        plan = build_route_plan(frame, self.addresses)
        self.assertIn("dn1", plan["unreachable"]["ue1"])
        self.assertFalse(any(item["destination_node"] == "dn1" for item in plan["routes"]["ue1"]))

    def test_equal_cost_path_uses_lexical_node_order(self) -> None:
        scenario = {
            "nodes": [{"id": node} for node in ("a", "b", "c", "d")],
            "links": [
                {"id": "ab", "endpoints": ["a", "b"]},
                {"id": "ac", "endpoints": ["a", "c"]},
                {"id": "bd", "endpoints": ["b", "d"]},
                {"id": "cd", "endpoints": ["c", "d"]},
            ],
        }
        addresses = build_address_plan(scenario)
        frame = {
            "at_s": 0,
            "links": [
                {**link, "delay_ms": 1, "effective_state": "up"}
                for link in scenario["links"]
            ],
        }
        route = next(
            item for item in build_route_plan(frame, addresses)["routes"]["a"]
            if item["destination_node"] == "d"
        )
        self.assertEqual(route["path"], ["a", "b", "d"])

    def test_route_trace_has_every_compiled_frame(self) -> None:
        routes = build_route_trace(self.trace, self.addresses)
        self.assertEqual(len(routes["frames"]), len(self.trace["frames"]))


class RuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        scenario = load_document(MINIMAL)
        self.trace = compile_scenario(scenario)
        self.addresses = build_address_plan(scenario)

    def test_command_boundary_rejects_injection(self) -> None:
        with self.assertRaisesRegex(StarNetError, "unsafe lab name"):
            CommandAdapter("lab;touch-pwned")

    def test_reconcile_emits_qdisc_as_argument_vector(self) -> None:
        adapter = RecordingAdapter()
        runtime = NetworkRuntime(adapter, self.addresses)
        runtime.reconcile(self.trace["frames"][0])
        qdiscs = [command for command in adapter.commands if command[1][:3] == ("/sbin/tc", "qdisc", "replace")]
        self.assertEqual(len(qdiscs), 6)
        self.assertIn("8ms", qdiscs[0][1])
        self.assertIn("50mbit", qdiscs[0][1])

    def test_node_failure_disables_incident_interfaces(self) -> None:
        adapter = RecordingAdapter()
        runtime = NetworkRuntime(adapter, self.addresses)
        frame = next(item for item in self.trace["frames"] if item["at_s"] == 5)
        runtime.reconcile(frame)
        down = [item for item in adapter.commands if item[1][-1:] == ("down",)]
        self.assertTrue(any(node == "leo1" for node, _, _ in down))
        self.assertTrue(any(node == "ue1" for node, _, _ in down))

    def test_route_switch_rolls_back_already_switched_nodes(self) -> None:
        adapter = RecordingAdapter(fail_rule_node="dn1")
        adapter.active_tables = {node: 100 for node in self.addresses["nodes"]}
        runtime = NetworkRuntime(adapter, self.addresses)
        with self.assertRaisesRegex(StarNetError, "injected"):
            runtime.reconcile(self.trace["frames"][0])
        rollback = [
            item for item in adapter.commands
            if item[0] == "core1" and item[1] == ("/sbin/ip", "rule", "add", "priority", "100", "lookup", "100")
        ]
        self.assertTrue(rollback)

    def test_runtime_versions_are_machine_readable(self) -> None:
        versions = _runtime_versions(RecordingAdapter())
        self.assertEqual(versions["docker_engine"], "28.2.2")
        self.assertEqual(versions["docker_compose"], "2.36.2")
        self.assertEqual(versions["containerlab"], "0.68.0")
        self.assertEqual(versions["runtime_image"], "sha256:test")

    def test_ping_parser_and_report_assertions(self) -> None:
        output = """[1001.000] 64 bytes from 10.0.0.1: icmp_seq=1 ttl=64 time=48.1 ms
[1003.500] 64 bytes from 10.0.0.1: icmp_seq=2 ttl=64 time=56.2 ms
2 packets transmitted, 2 received, 0% packet loss
"""
        parsed = parse_ping_output(output, 1000.0)
        self.assertEqual(parsed["received"], 2)
        self.assertEqual(parsed["successes"][1]["at_s"], 3.5)

        scenario = load_document(MINIMAL)
        trace = compile_scenario(scenario)
        artifacts = {"scenario": scenario, "trace": trace}
        samples = [{
            "id": "ping", "ue": "ue1", "target": "dn1", "sent": 10, "received": 7,
            "hops": 3, "byte_hops": 3528,
            "successes": [
                {"at_s": 1.0, "rtt_ms": 48.0},
                {"at_s": 2.0, "rtt_ms": 48.0},
                {"at_s": 3.5, "rtt_ms": 56.0},
                {"at_s": 4.5, "rtt_ms": 56.0},
                {"at_s": 7.2, "rtt_ms": 56.0},
            ],
        }]
        actions = [
            {"action": "link_set", "planned_at_s": 3, "actual_at_s": 3, "convergence_s": 0.01},
            {"action": "fail", "planned_at_s": 5, "actual_at_s": 5, "convergence_s": 0.02},
            {"action": "recover", "planned_at_s": 7, "actual_at_s": 7, "convergence_s": 0.03},
        ]
        report = _build_report(artifacts, actions, samples, 1000, 1010)
        self.assertAlmostEqual(report["metrics"]["rtt_change_ms"], 8.0)
        self.assertAlmostEqual(report["metrics"]["recovery_time"], 0.2)
        self.assertTrue(report["assertions_passed"])


if __name__ == "__main__":
    unittest.main()
