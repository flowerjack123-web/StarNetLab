from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from starnet.compiler import compile_scenario
from starnet.containerlab import generate_topology
from starnet.errors import ScenarioValidationError
from starnet.io import load_document
from starnet.service import compile_artifacts
from starnet.validation import validate_scenario

ROOT = Path(__file__).resolve().parents[1]
MINIMAL = ROOT / "scenarios" / "minimal-4node.yaml"


class ScenarioTests(unittest.TestCase):
    def setUp(self) -> None:
        self.scenario = load_document(MINIMAL)

    def test_examples_validate(self) -> None:
        validate_scenario(self.scenario)
        validate_scenario(load_document(ROOT / "scenarios" / "reference-10node.yaml"))

    def test_duplicate_node_is_rejected(self) -> None:
        self.scenario["nodes"].append(dict(self.scenario["nodes"][0]))
        with self.assertRaisesRegex(ScenarioValidationError, "duplicate ids"):
            validate_scenario(self.scenario)

    def test_unknown_link_endpoint_is_rejected(self) -> None:
        self.scenario["links"][0]["endpoints"][1] = "missing"
        with self.assertRaisesRegex(ScenarioValidationError, "unknown node"):
            validate_scenario(self.scenario)

    def test_compilation_is_deterministic(self) -> None:
        validate_scenario(self.scenario)
        first = compile_scenario(self.scenario)
        second = compile_scenario(self.scenario)
        self.assertEqual(first, second)
        self.assertEqual(len(first["frames"]), 11)

    def test_failure_changes_effective_link_state(self) -> None:
        trace = compile_scenario(self.scenario)
        frame = next(item for item in trace["frames"] if item["at_s"] == 5)
        backhaul = next(item for item in frame["links"] if item["id"] == "backhaul")
        self.assertEqual(backhaul["desired_state"], "up")
        self.assertEqual(backhaul["effective_state"], "down")

    def test_containerlab_interfaces_are_stable(self) -> None:
        topology = generate_topology(self.scenario)
        self.assertEqual(list(topology["topology"]["nodes"]), ["core1", "dn1", "leo1", "ue1"])
        endpoints = [item["endpoints"] for item in topology["topology"]["links"]]
        self.assertEqual(endpoints[0], ["ue1:eth1", "leo1:eth1"])

    def test_artifacts_are_valid_serializations(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result = compile_artifacts(MINIMAL, Path(directory))
            trace = json.loads(result["trace_path"].read_text(encoding="utf-8"))
            topology = load_document(result["topology_path"])
            self.assertEqual(trace["scenario"], "minimal-4node")
            self.assertEqual(topology["name"], "minimal-4node")

    def test_state_envelope_is_explicit(self) -> None:
        schema = load_document(ROOT / "schemas" / "state-envelope.schema.json")
        validator = Draft202012Validator(schema, format_checker=FormatChecker())
        state = {
            "schema_version": 1,
            "context_key": "ctx:opaque-001",
            "nf_type": "smf",
            "revision": 12,
            "owner_instance": "smf-leo2",
            "lease_epoch": 3,
            "updated_at": "2026-07-01T08:00:00Z",
            "payload": {
                "pdu_sessions": [{
                    "pdu_session_id": 1, "dnn": "internet", "ue_ip": "10.45.0.2", "upf": "core1"
                }]
            },
        }
        self.assertFalse(list(validator.iter_errors(state)))
        state["payload"]["native_pointer"] = "0xdeadbeef"
        self.assertTrue(list(validator.iter_errors(state)))


if __name__ == "__main__":
    unittest.main()
