from __future__ import annotations

import contextlib
import ctypes
import io
import json
import os
import random
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from femtobun.agent import apply_transaction, dependency_slice, semantic_diff
from femtobun.codec import content_hash, decode, encode
from femtobun.cli import main as cli_main
from femtobun.lower import analyze, closed_form, emit_c, interpret
from femtobun.model import FbuError, program_from_dict


ROOT = Path(__file__).resolve().parents[1]


def example_program():
    raw = json.loads((ROOT / "examples" / "sum_even_squares.json").read_text(encoding="utf-8"))
    return program_from_dict(raw)


class FemtobunTests(unittest.TestCase):
    def test_binary_round_trip_is_canonical(self):
        program = example_program()
        first = encode(program)
        second = encode(decode(first))
        self.assertEqual(first, second)
        self.assertEqual(63, len(first))

    def test_json_node_order_is_canonicalized(self):
        raw = example_program().to_dict()
        raw["nodes"].reverse()
        program = program_from_dict(raw)
        self.assertEqual(program, decode(encode(program)))
        self.assertEqual(sorted(node.id for node in program.nodes), [node.id for node in program.nodes])

    def test_contract_rejects_python_equality_impostors(self):
        for field, value in (("deterministic", 1), ("heap_bytes", False)):
            with self.subTest(field=field):
                raw = example_program().to_dict()
                raw["contract"][field] = value
                with self.assertRaisesRegex(FbuError, "contract must equal"):
                    program_from_dict(raw)

    def test_parity_rejects_noninteger_values(self):
        for value in (False, True, 0.0, 1.0):
            with self.subTest(value=value):
                raw = example_program().to_dict()
                raw["nodes"][1]["attrs"]["value"] = value
                with self.assertRaisesRegex(FbuError, "attrs.value equal to 0 or 1"):
                    program_from_dict(raw)

    def test_malformed_text_and_opcode_have_structured_errors(self):
        raw = example_program().to_dict()
        raw["program_id"] = "\ud800"
        with self.assertRaisesRegex(FbuError, "valid UTF-8"):
            program_from_dict(raw)
        raw = example_program().to_dict()
        raw["nodes"][0]["op"] = []
        with self.assertRaisesRegex(FbuError, "unsupported opcode"):
            program_from_dict(raw)

    def test_nonminimal_varint_is_rejected(self):
        data = encode(example_program())
        nonminimal_program_id_length = data[:5] + bytes([data[5] | 0x80, 0]) + data[6:]
        with self.assertRaisesRegex(FbuError, "minimally encoded"):
            decode(nonminimal_program_id_length)

    def test_invalid_binary_parity_is_rejected(self):
        data = encode(example_program())
        record = bytes([20, 2, 1, 10, 0])
        offset = data.index(record)
        malformed = data[: offset + 4] + bytes([2]) + data[offset + 5 :]
        with self.assertRaisesRegex(FbuError, "attrs.value equal to 0 or 1"):
            decode(malformed)

    def test_out_of_order_binary_nodes_are_rejected(self):
        data = encode(example_program())
        range_record = bytes([10, 1, 1, 1])
        parity_record = bytes([20, 2, 1, 10, 0])
        offset = data.index(range_record)
        self.assertEqual(parity_record, data[offset + len(range_record) : offset + 9])
        malformed = data[:offset] + parity_record + range_record + data[offset + 9 :]
        with self.assertRaisesRegex(FbuError, "increasing IDs"):
            decode(malformed)

    def test_closed_form_matches_interpreter(self):
        program = example_program()
        rng = random.Random(107)
        for value in [0, 1, 2, 3, 10, 1000] + [rng.randrange(0, 20_000) for _ in range(40)]:
            self.assertEqual(interpret(program, value), closed_form(value, 0))

    def test_interpreter_rejects_noninteger_host_inputs(self):
        program = example_program()
        for value in (False, True, 1.0, "1"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(FbuError, "input must be an integer"):
                    interpret(program, value)

    def test_patch_is_atomic_and_id_addressed(self):
        program = example_program()
        patch = {
            "schema": "femtobun.patch/0",
            "base_sha256": content_hash(program),
            "ops": [
                {"op": "set_attr", "node": 20, "key": "value", "expect": 0, "value": 1}
            ],
            "envelope": {"interface_unchanged": True, "touch_nodes": [20]},
        }
        changed = apply_transaction(program, patch)
        difference = semantic_diff(program, changed)
        self.assertEqual([20], [item["id"] for item in difference["modified"]])
        for value in range(100):
            self.assertEqual(interpret(changed, value), closed_form(value, 1))

    def test_patch_rejects_stale_precondition(self):
        program = example_program()
        patch = {
            "schema": "femtobun.patch/0",
            "base_sha256": content_hash(program),
            "ops": [
                {"op": "set_attr", "node": 20, "key": "value", "expect": 1, "value": 0}
            ],
        }
        with self.assertRaisesRegex(FbuError, "expected 1, found 0"):
            apply_transaction(program, patch)
        self.assertEqual(0, program.node_map[20].attrs["value"])

    def test_patch_preconditions_compare_exact_json_types(self):
        program = example_program()
        patch = {
            "schema": "femtobun.patch/0",
            "base_sha256": content_hash(program),
            "ops": [
                {"op": "set_attr", "node": 20, "key": "value", "expect": False, "value": 1}
            ],
        }
        with self.assertRaisesRegex(FbuError, "expected False, found 0"):
            apply_transaction(program, patch)

    def test_patch_rejects_stale_module_hash(self):
        program = example_program()
        patch = {
            "schema": "femtobun.patch/0",
            "base_sha256": "0" * 64,
            "ops": [
                {"op": "set_attr", "node": 20, "key": "value", "expect": 0, "value": 1}
            ],
        }
        with self.assertRaisesRegex(FbuError, "base hash mismatch"):
            apply_transaction(program, patch)

    def test_patch_envelope_freezes_interface(self):
        program = example_program()
        patch = {
            "schema": "femtobun.patch/0",
            "base_sha256": content_hash(program),
            "ops": [
                {
                    "op": "set_input_bound",
                    "field": "max",
                    "expect": 1 << 32,
                    "value": 1_000_000,
                }
            ],
            "envelope": {"interface_unchanged": True},
        }
        with self.assertRaisesRegex(FbuError, "changed the public interface"):
            apply_transaction(program, patch)

    def test_patch_envelope_restricts_touched_nodes(self):
        program = example_program()
        patch = {
            "schema": "femtobun.patch/0",
            "base_sha256": content_hash(program),
            "ops": [
                {"op": "set_attr", "node": 20, "key": "value", "expect": 0, "value": 1}
            ],
            "envelope": {"touch_nodes": [30]},
        }
        with self.assertRaisesRegex(FbuError, "forbidden nodes"):
            apply_transaction(program, patch)

    def test_patch_footprint_accounts_for_input_id(self):
        program = example_program()
        patch = {
            "schema": "femtobun.patch/0",
            "base_sha256": content_hash(program),
            "ops": [
                {
                    "op": "set_input_bound",
                    "field": "max",
                    "expect": 1 << 32,
                    "value": 1_000_000,
                }
            ],
            "envelope": {"touch_nodes": []},
        }
        with self.assertRaisesRegex(FbuError, r"forbidden nodes \[1\]"):
            apply_transaction(program, patch)

    def test_patch_rejects_unknown_envelope_fields(self):
        program = example_program()
        patch = {
            "schema": "femtobun.patch/0",
            "base_sha256": content_hash(program),
            "ops": [
                {"op": "set_attr", "node": 20, "key": "value", "expect": 0, "value": 1}
            ],
            "envelope": {"interface_unchagned": True},
        }
        with self.assertRaisesRegex(FbuError, "unknown"):
            apply_transaction(program, patch)

    def test_patch_rejects_nonstring_attribute_key(self):
        program = example_program()
        patch = {
            "schema": "femtobun.patch/0",
            "base_sha256": content_hash(program),
            "ops": [
                {"op": "set_attr", "node": 20, "key": [], "expect": 0, "value": 1}
            ],
        }
        with self.assertRaisesRegex(FbuError, "attribute key"):
            apply_transaction(program, patch)

    def test_patch_rejects_nonstring_input_bound_field(self):
        program = example_program()
        patch = {
            "schema": "femtobun.patch/0",
            "base_sha256": content_hash(program),
            "ops": [
                {"op": "set_input_bound", "field": [], "expect": 0, "value": 0}
            ],
        }
        with self.assertRaisesRegex(FbuError, "invalid input bound field"):
            apply_transaction(program, patch)

    def test_slice_uses_stable_ids(self):
        result = dependency_slice(example_program(), 40)
        self.assertEqual([10, 20, 30, 40], [node["id"] for node in result["nodes"]])

    def test_dead_nodes_are_rejected(self):
        raw = example_program().to_dict()
        raw["nodes"] = [
            {"id": 10, "op": "range", "args": [1]},
            {"id": 20, "op": "parity", "args": [10], "attrs": {"value": 0}},
            {"id": 30, "op": "square", "args": [10]},
            {"id": 40, "op": "square", "args": [10]},
            {"id": 50, "op": "sum", "args": [30]},
        ]
        with self.assertRaisesRegex(FbuError, "unreachable"):
            program_from_dict(raw)

    def test_cycles_are_rejected(self):
        raw = example_program().to_dict()
        raw["nodes"][0]["args"] = [50]
        with self.assertRaisesRegex(FbuError, "cycle"):
            program_from_dict(raw)

    def test_invalid_stream_type_is_rejected(self):
        raw = example_program().to_dict()
        raw["nodes"][-1]["args"] = [20]
        with self.assertRaisesRegex(FbuError, "expected.*stream_u64"):
            program_from_dict(raw)

    def test_nonlowerable_shape_is_rejected(self):
        raw = example_program().to_dict()
        raw["nodes"] = [
            {"id": 10, "op": "range", "args": [1]},
            {"id": 20, "op": "square", "args": [10]},
            {"id": 30, "op": "square", "args": [20]},
            {"id": 40, "op": "square", "args": [30]},
            {"id": 50, "op": "sum", "args": [40]},
        ]
        with self.assertRaisesRegex(FbuError, "v0 sum must consume one filter"):
            program_from_dict(raw)

    def test_oversized_graph_is_rejected_before_recursive_walk(self):
        raw = example_program().to_dict()
        nodes = [{"id": 10, "op": "range", "args": [1]}]
        previous = 10
        for node_id in range(11, 1210):
            nodes.append({"id": node_id, "op": "square", "args": [previous]})
            previous = node_id
        raw["nodes"] = nodes
        raw["output"] = previous
        with self.assertRaisesRegex(FbuError, "requires exactly 5 nodes"):
            program_from_dict(raw)

    def test_generated_c_has_both_lowerings(self):
        program = example_program()
        specialized = emit_c(program, specialize=True, symbol="bench_kernel")
        generic = emit_c(program, specialize=False, symbol="bench_kernel")
        self.assertIn("__uint128_t", specialized)
        self.assertNotIn("for (", specialized)
        self.assertIn("for (", generic)

    def test_closed_form_selects_the_smallest_safe_temporary_width(self):
        raw = example_program().to_dict()
        raw["inputs"][0]["max"] = 1_000
        small = program_from_dict(raw)
        analysis = analyze(small)
        self.assertEqual(64, analysis["lowering"]["arithmetic_width_bits"])
        self.assertEqual("u64", analysis["lowering"]["arithmetic_width_type"])
        lowered = emit_c(small, symbol="small_kernel")
        self.assertIn("uint64_t q", lowered)
        self.assertNotIn("__uint128_t", lowered)
        self.assertEqual(128, analyze(example_program())["lowering"]["arithmetic_width_bits"])

    @unittest.skipUnless(os.environ.get("FBU_RUN_NATIVE_TESTS") == "1", "native smoke test is opt-in")
    def test_generated_native_kernels_match_reference(self):
        developer_dir = Path(
            os.environ.get("DEVELOPER_DIR", "/Applications/Xcode.app/Contents/Developer")
        ).resolve()
        clang = developer_dir / "Toolchains/XcodeDefault.xctoolchain/usr/bin/clang"
        if not clang.exists():
            discovered_clang = shutil.which("clang")
            self.assertIsNotNone(discovered_clang, "native tests require Clang")
            clang = Path(discovered_clang)
        sdk = developer_dir / "Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk"
        with tempfile.TemporaryDirectory(prefix="fbu-native-") as temporary:
            directory = Path(temporary)
            for parity in (0, 1):
                raw = example_program().to_dict()
                raw["nodes"][1]["attrs"]["value"] = parity
                program = program_from_dict(raw)
                for specialize in (False, True):
                    label = f"p{parity}_{'specialized' if specialize else 'generic'}"
                    symbol = f"fbu_{label}"
                    source = directory / f"{label}.c"
                    library = directory / f"{label}.dylib"
                    source.write_text(
                        emit_c(program, specialize=specialize, symbol=symbol),
                        encoding="utf-8",
                    )
                    command = [str(clang), "-O3", "-dynamiclib"]
                    if sdk.exists():
                        command.extend(["-isysroot", str(sdk)])
                    command.extend([str(source), "-o", str(library)])
                    subprocess.run(
                        command,
                        check=True,
                        capture_output=True,
                        text=True,
                    )
                    kernel = getattr(ctypes.CDLL(str(library)), symbol)
                    kernel.argtypes = [ctypes.c_uint64]
                    kernel.restype = ctypes.c_uint64
                    values = [0, 1, 2, 3, 10]
                    if specialize:
                        values.append(1 << 32)
                    for value in values:
                        with self.subTest(parity=parity, specialize=specialize, value=value):
                            self.assertEqual(closed_form(value, parity), kernel(value))

    def test_cli_argument_errors_are_structured_json(self):
        error_output = io.StringIO()
        with contextlib.redirect_stderr(error_output):
            status = cli_main(["verify"])
        self.assertEqual(2, status)
        payload = json.loads(error_output.getvalue())
        self.assertEqual("E_ARGUMENT", payload["error"]["code"])

    def test_cli_invalid_utf8_json_is_structured(self):
        with tempfile.TemporaryDirectory(prefix="fbu-json-") as temporary:
            source = Path(temporary) / "invalid.json"
            output = Path(temporary) / "invalid.fbu"
            source.write_bytes(b"\xff")
            error_output = io.StringIO()
            with contextlib.redirect_stderr(error_output):
                status = cli_main(["pack", str(source), str(output)])
            self.assertEqual(2, status)
            payload = json.loads(error_output.getvalue())
            self.assertEqual("E_JSON", payload["error"]["code"])


if __name__ == "__main__":
    unittest.main()
