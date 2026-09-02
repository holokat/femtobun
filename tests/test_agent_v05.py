from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from femtobun.agent import apply_transaction, preview_transaction, usage_slice
from femtobun.capabilities import capability_manifest
from femtobun.cli import main as cli_main
from femtobun.codec import content_hash, encode
from femtobun.model import FbuError, program_from_dict


ROOT = Path(__file__).resolve().parents[1]


def example_program():
    raw = json.loads((ROOT / "examples" / "sum_even_squares.json").read_text(encoding="utf-8"))
    return program_from_dict(raw)


def v1_patch(**assertions):
    return {
        "schema": "femtobun.patch/1",
        "base_sha256": content_hash(example_program()),
        "ops": [
            {"op": "set_attr", "node": 20, "key": "value", "expect": 0, "value": 1}
        ],
        "envelope": {"interface_unchanged": True, "touch_nodes": [20]},
        "assert": assertions,
    }


class AgentV05Tests(unittest.TestCase):
    def test_capabilities_are_self_describing(self):
        manifest = capability_manifest()
        self.assertEqual("femtobun.capabilities/0", manifest["schema"])
        self.assertEqual("0.7.0", manifest["language_version"])
        self.assertEqual("recommended", manifest["patch_protocols"]["femtobun.patch/1"]["status"])
        self.assertIn("changed_nodes", manifest["patch_protocols"]["femtobun.patch/1"]["assertions"])
        self.assertEqual(
            ["op", "node", "key", "expect", "value"],
            manifest["patch_operation_schemas"]["set_attr"]["required"],
        )
        self.assertEqual(
            ["code", "message"],
            manifest["error_shape"]["required"],
        )
        self.assertIn("query", manifest["cli_commands"])
        self.assertEqual("femtobun.edit/0", manifest["edit_capsule"]["schema"])
        self.assertIn("capsule-view", manifest["cli_commands"])
        self.assertEqual("femtobun.intent/0", manifest["intent_source"]["schema"])
        self.assertIn("build", manifest["cli_commands"])

    def test_usage_slice_reports_dependencies_and_consumers(self):
        result = usage_slice(example_program(), 20)
        self.assertEqual([1, 10], result["dependencies"])
        self.assertEqual([40, 50], result["consumers"])
        self.assertEqual([30], result["boundary_ids"])
        self.assertEqual([10, 20, 40, 50], [node["id"] for node in result["nodes"]])

    def test_capabilities_command_returns_json_manifest(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            status = cli_main(["capabilities"])
        self.assertEqual(0, status)
        self.assertEqual("0.7.0", json.loads(stdout.getvalue())["language_version"])

    def test_preview_verifies_assertions_without_mutating_the_base(self):
        program = example_program()
        patch = v1_patch(
            changed_nodes=[20],
            unchanged_nodes=[1, 10, 30, 40, 50],
            interface_changed=False,
            schema="femtobun.ir/0",
            effects=[],
            heap_bytes_max=0,
            input_passes_max=0,
            dynamic_allocations_max=0,
            lowering_rule="range.parity.square.sum.closed_form.v0",
        )
        preview = preview_transaction(program, patch)

        self.assertTrue(preview["valid"])
        self.assertEqual([20], preview["impact"]["touched_nodes"])
        self.assertEqual([40, 50], preview["impact"]["affected_consumers"])
        self.assertEqual({}, preview["contract_delta"])
        self.assertTrue(preview["assertions"]["passed"])
        self.assertEqual(0, program.node_map[20].attrs["value"])

    def test_failed_assertion_has_a_machine_repair_hint(self):
        with self.assertRaises(FbuError) as captured:
            apply_transaction(example_program(), v1_patch(changed_nodes=[30]))
        payload = captured.exception.as_dict()
        self.assertEqual("E_PATCH_ASSERT", payload["code"])
        self.assertIn("dry-run", payload["hint"])
        self.assertEqual([20], payload["details"]["actual"])

    def test_stale_patch_has_current_hash_and_repair_hint(self):
        patch = v1_patch(changed_nodes=[20])
        patch["base_sha256"] = "0" * 64
        with self.assertRaises(FbuError) as captured:
            apply_transaction(example_program(), patch)
        payload = captured.exception.as_dict()
        self.assertEqual("E_PATCH_BASE", payload["code"])
        self.assertEqual(content_hash(example_program()), payload["details"]["module_sha256"])
        self.assertIn("Re-read", payload["hint"])

    def test_patch_v1_rejects_unknown_assertion_fields(self):
        with self.assertRaises(FbuError) as captured:
            apply_transaction(example_program(), v1_patch(guess=True))
        self.assertEqual("E_PATCH_FIELDS", captured.exception.code)

    def test_cli_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory(prefix="fbu-v05-dry-run-") as temporary:
            directory = Path(temporary)
            patch_path = directory / "patch.json"
            output = directory / "changed.fbu"
            patch_path.write_text(json.dumps(v1_patch(changed_nodes=[20])), encoding="utf-8")
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                status = cli_main(
                    [
                        "apply",
                        str(ROOT / "examples" / "sum_even_squares.fbu"),
                        str(patch_path),
                        str(output),
                        "--dry-run",
                    ]
                )
            self.assertEqual(0, status)
            self.assertFalse(output.exists())
            self.assertEqual([20], json.loads(stdout.getvalue())["impact"]["touched_nodes"])

    def test_cli_history_and_checked_revert_round_trip(self):
        with tempfile.TemporaryDirectory(prefix="fbu-v05-history-") as temporary:
            directory = Path(temporary)
            patch_path = directory / "patch.json"
            changed_path = directory / "changed.fbu"
            restored_path = directory / "restored.fbu"
            history_path = directory / "transactions.jsonl"
            patch_path.write_text(json.dumps(v1_patch(changed_nodes=[20])), encoding="utf-8")

            apply_output = io.StringIO()
            with contextlib.redirect_stdout(apply_output):
                apply_status = cli_main(
                    [
                        "apply",
                        str(ROOT / "examples" / "sum_even_squares.fbu"),
                        str(patch_path),
                        str(changed_path),
                        "--history",
                        str(history_path),
                    ]
                )
            self.assertEqual(0, apply_status)
            transaction_id = json.loads(apply_output.getvalue())["transaction_id"]

            history_output = io.StringIO()
            with contextlib.redirect_stdout(history_output):
                history_status = cli_main(["history", str(history_path)])
            self.assertEqual(0, history_status)
            summary = json.loads(history_output.getvalue())["transactions"][0]
            self.assertEqual(transaction_id, summary["transaction_id"])
            self.assertNotIn("before_fbu_base64", summary)

            with contextlib.redirect_stdout(io.StringIO()):
                revert_status = cli_main(
                    [
                        "revert",
                        str(changed_path),
                        str(history_path),
                        transaction_id,
                        str(restored_path),
                    ]
                )
            self.assertEqual(0, revert_status)
            self.assertEqual(encode(example_program()), restored_path.read_bytes())

    def test_history_path_cannot_alias_the_output(self):
        with tempfile.TemporaryDirectory(prefix="fbu-v05-paths-") as temporary:
            directory = Path(temporary)
            patch_path = directory / "patch.json"
            output = directory / "collision.fbu"
            patch_path.write_text(json.dumps(v1_patch(changed_nodes=[20])), encoding="utf-8")
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                status = cli_main(
                    [
                        "apply",
                        str(ROOT / "examples" / "sum_even_squares.fbu"),
                        str(patch_path),
                        str(output),
                        "--history",
                        str(output),
                    ]
                )
            self.assertEqual(2, status)
            self.assertFalse(output.exists())
            self.assertEqual("E_ARGUMENT", json.loads(stderr.getvalue())["error"]["code"])


if __name__ == "__main__":
    unittest.main()
