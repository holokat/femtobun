from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from femtobun.capsule import (
    CAPSULE_RESPONSE_SCHEMA,
    apply_edit_capsule,
    compact_agent_view,
    create_edit_capsule,
    expand_edit_capsule,
)
from femtobun.cli import main as cli_main
from femtobun.codec import content_hash, decode
from femtobun.lower import interpret
from femtobun.model import FbuError


ROOT = Path(__file__).resolve().parents[1]


def parity_program():
    return decode((ROOT / "examples" / "sum_even_squares.fbu").read_bytes())


def checked_sum_program():
    return decode((ROOT / "examples" / "checked_sum.fbu").read_bytes())


class AgentV06Tests(unittest.TestCase):
    def test_capsule_exposes_one_edit_and_consumers(self):
        capsule = create_edit_capsule(parity_program(), 20, "value")
        self.assertEqual("femtobun.edit/0", capsule["schema"])
        self.assertEqual(content_hash(parity_program()), capsule["base_sha256"])
        self.assertEqual(
            {
                "kind": "attr",
                "id": 20,
                "field": "value",
                "current": 0,
                "domain": {"enum": [0, 1]},
            },
            capsule["target"],
        )
        self.assertEqual([40, 50], capsule["consumers"])
        self.assertEqual({"v": "integer"}, capsule["reply"])
        self.assertEqual(["v"], CAPSULE_RESPONSE_SCHEMA["required"])

    def test_compact_agent_view_omits_patch_bookkeeping(self):
        view = compact_agent_view(
            create_edit_capsule(parity_program(), 20, "value"),
            "Set parity to odd.",
        )
        self.assertEqual(
            {"q": "Set parity to odd.", "e": ["a", 20, "value", 0, [0, 1]], "c": [40, 50]},
            view,
        )
        rendered = json.dumps(view, separators=(",", ":"))
        self.assertLess(len(rendered), 100)
        self.assertNotIn("sha256", rendered)
        self.assertNotIn("assert", rendered)

    def test_one_value_expands_to_checked_patch(self):
        program = parity_program()
        capsule = create_edit_capsule(program, 20, "value")
        patch = expand_edit_capsule(program, capsule, {"v": 1})
        self.assertEqual("femtobun.patch/1", patch["schema"])
        self.assertEqual([20], patch["envelope"]["touch_nodes"])
        self.assertEqual([20], patch["assert"]["changed_nodes"])
        self.assertEqual([1, 10, 30, 40, 50], patch["assert"]["unchanged_nodes"])
        self.assertEqual(
            {"op": "set_attr", "node": 20, "key": "value", "expect": 0, "value": 1},
            patch["ops"][0],
        )

    def test_parity_capsule_applies_and_preserves_hidden_behavior(self):
        program = parity_program()
        result, preview, _ = apply_edit_capsule(
            program,
            create_edit_capsule(program, 20, "value"),
            {"v": 1},
        )
        self.assertEqual(165, interpret(result, 10))
        self.assertEqual([20], preview["impact"]["touched_nodes"])
        self.assertFalse(preview["impact"]["interface_changed"])

    def test_bound_capsule_can_tighten_but_not_widen(self):
        program = checked_sum_program()
        capsule = create_edit_capsule(program, 1, "max_items")
        self.assertEqual({"min": 0, "max": 4_194_304}, capsule["target"]["domain"])
        result, preview, patch = apply_edit_capsule(program, capsule, {"v": 1_048_576})
        self.assertEqual(1_048_576, result.input.maximum_items)
        self.assertTrue(preview["impact"]["interface_changed"])
        self.assertEqual("set_input_bound", patch["ops"][0]["op"])
        with self.assertRaises(FbuError) as captured:
            apply_edit_capsule(program, capsule, {"v": 8_388_608})
        self.assertEqual("E_CAPSULE_VALUE", captured.exception.code)

    def test_stale_and_tampered_capsules_are_rejected(self):
        program = parity_program()
        capsule = create_edit_capsule(program, 20, "value")
        stale = dict(capsule)
        stale["base_sha256"] = "0" * 64
        with self.assertRaises(FbuError) as captured:
            apply_edit_capsule(program, stale, {"v": 1})
        self.assertEqual("E_CAPSULE_BASE", captured.exception.code)
        tampered = json.loads(json.dumps(capsule))
        tampered["consumers"] = []
        with self.assertRaises(FbuError) as captured:
            apply_edit_capsule(program, tampered, {"v": 1})
        self.assertEqual("E_CAPSULE_TAMPERED", captured.exception.code)

    def test_response_is_exact_and_strictly_typed(self):
        program = parity_program()
        capsule = create_edit_capsule(program, 20, "value")
        for response in ({"v": True}, {"v": 1, "explanation": "odd"}, {"value": 1}):
            with self.subTest(response=response), self.assertRaises(FbuError):
                apply_edit_capsule(program, capsule, response)

    def test_cli_capsule_dry_run_expands_without_writing(self):
        with tempfile.TemporaryDirectory(prefix="fbu-v06-capsule-") as temporary:
            directory = Path(temporary)
            capsule_path = directory / "edit.json"
            response_path = directory / "response.json"
            output_path = directory / "changed.fbu"
            capsule_path.write_text(
                json.dumps(create_edit_capsule(parity_program(), 20, "value")),
                encoding="utf-8",
            )
            response_path.write_text('{"v":1}', encoding="utf-8")
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                status = cli_main(
                    [
                        "apply-capsule",
                        str(ROOT / "examples" / "sum_even_squares.fbu"),
                        str(capsule_path),
                        str(response_path),
                        str(output_path),
                        "--dry-run",
                    ]
                )
            self.assertEqual(0, status)
            self.assertFalse(output_path.exists())
            payload = json.loads(stdout.getvalue())
            self.assertEqual([20], payload["impact"]["touched_nodes"])
            self.assertEqual("femtobun.patch/1", payload["expanded_patch"]["schema"])

    def test_cli_capsule_view_is_small(self):
        with tempfile.TemporaryDirectory(prefix="fbu-v06-view-") as temporary:
            capsule_path = Path(temporary) / "edit.json"
            capsule_path.write_text(
                json.dumps(create_edit_capsule(parity_program(), 20, "value")),
                encoding="utf-8",
            )
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                status = cli_main(
                    ["capsule-view", str(capsule_path), "--request", "Set parity to odd."]
                )
            self.assertEqual(0, status)
            self.assertLess(len(stdout.getvalue()), 200)
            self.assertEqual("Set parity to odd.", json.loads(stdout.getvalue())["q"])


if __name__ == "__main__":
    unittest.main()
