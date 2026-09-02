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
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from femtobun.agent import apply_transaction, semantic_diff
from femtobun.codec import content_hash, decode, encode
from femtobun.cli import main as cli_main
from femtobun.lower import MASK64, analyze, emit_c, interpret
from femtobun.model import FbuError, MAX_BUFFER_ITEMS, program_from_dict


ROOT = Path(__file__).resolve().parents[1]


def buffer_program():
    raw = json.loads(
        (ROOT / "examples" / "sum_even_buffer_squares.json").read_text(encoding="utf-8")
    )
    return program_from_dict(raw)


def scalar_module_bytes() -> bytes:
    return (ROOT / "examples" / "sum_even_squares.fbu").read_bytes()


def compiler() -> tuple[Path, Path | None]:
    developer_dir = Path(
        os.environ.get("DEVELOPER_DIR", "/Applications/Xcode.app/Contents/Developer")
    ).resolve()
    clang = developer_dir / "Toolchains/XcodeDefault.xctoolchain/usr/bin/clang"
    if not clang.exists():
        discovered = shutil.which("clang")
        if discovered is None:
            raise unittest.SkipTest("native tests require Clang")
        clang = Path(discovered)
    sdk = developer_dir / "Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk"
    return clang, sdk if sdk.exists() else None


class BufferPipelineTests(unittest.TestCase):
    def test_v1_binary_round_trip_preserves_v0_bytes(self):
        program = buffer_program()
        encoded = encode(program)
        self.assertEqual(1, encoded[4])
        self.assertEqual(69, len(encoded))
        self.assertEqual(
            "1be409a6f07a31012bcfac6640467628faffd04420076b1eee7c3f6577580ae2",
            content_hash(encoded),
        )
        self.assertEqual(
            (ROOT / "examples" / "sum_even_buffer_squares.fbu").read_bytes(),
            encoded,
        )
        self.assertEqual(program, decode(encoded))
        self.assertEqual(scalar_module_bytes(), encode(decode(scalar_module_bytes())))
        self.assertEqual(
            "d8885d43d03adc7a3ac9130b0e5e12771625ccb5d0b36279719585c11f154669",
            content_hash(scalar_module_bytes()),
        )

    def test_interpreter_reads_runtime_values_and_wraps(self):
        program = buffer_program()
        self.assertEqual(336, interpret(program, [3, 4, 5, 8, 13, 16]))
        self.assertNotEqual(interpret(program, [2, 4]), interpret(program, [6, 8]))
        self.assertEqual(8, interpret(program, [2, MASK64 - 1]))
        self.assertEqual(0, interpret(program, []))

    def test_interpreter_rejects_invalid_buffers(self):
        program = buffer_program()
        invalid = ["not-a-buffer", [True], [-1], [MASK64 + 1], [1.0]]
        for value in invalid:
            with self.subTest(value=value):
                with self.assertRaises(FbuError):
                    interpret(program, value)
        class OversizedBuffer(Sequence):
            def __len__(self):
                return program.input.maximum_items + 1

            def __getitem__(self, index):  # pragma: no cover, length rejects first
                raise IndexError(index)

        with self.assertRaisesRegex(FbuError, "buffer length"):
            interpret(program, OversizedBuffer())

        class IndexBoundedBuffer(Sequence):
            def __len__(self):
                return 1

            def __getitem__(self, index):
                return 2

            def __iter__(self):  # pragma: no cover, iteration must use the checked length
                raise AssertionError("interpreter ignored the checked buffer length")

        self.assertEqual(4, interpret(program, IndexBoundedBuffer()))

    def test_buffer_bound_and_source_are_verified(self):
        raw = buffer_program().to_dict()
        raw["inputs"][0]["max_items"] = MAX_BUFFER_ITEMS + 1
        with self.assertRaisesRegex(FbuError, "max_items"):
            program_from_dict(raw)
        raw = buffer_program().to_dict()
        raw["nodes"][0]["op"] = "range"
        with self.assertRaises(FbuError):
            program_from_dict(raw)

    def test_v1_diagnostics_do_not_claim_v0(self):
        raw = buffer_program().to_dict()
        raw["inputs"] = []
        with self.assertRaises(FbuError) as input_error:
            program_from_dict(raw)
        self.assertEqual("E_INPUT_COUNT", input_error.exception.code)
        self.assertNotIn("v0", input_error.exception.message)

        invalid_program = replace(buffer_program(), output=99)
        with self.assertRaises(FbuError) as lowering_error:
            emit_c(invalid_program)
        self.assertEqual("E_LOWERING", lowering_error.exception.code)
        self.assertNotIn("v0", lowering_error.exception.message)

    def test_unhashable_schema_has_a_structured_error(self):
        raw = buffer_program().to_dict()
        raw["schema"] = []
        with self.assertRaises(FbuError) as parse_error:
            program_from_dict(raw)
        self.assertEqual("E_SCHEMA", parse_error.exception.code)

        invalid_program = replace(buffer_program(), schema=[])
        with self.assertRaises(FbuError) as verify_error:
            invalid_program.verify()
        self.assertEqual("E_SCHEMA", verify_error.exception.code)

    def test_unknown_binary_input_kind_is_rejected(self):
        data = bytearray(encode(buffer_program()))
        program_id_size = len(buffer_program().program_id.encode("utf-8"))
        input_kind_offset = 6 + program_id_size
        self.assertEqual(1, data[input_kind_offset])
        data[input_kind_offset] = 2
        with self.assertRaisesRegex(FbuError, "input kind"):
            decode(bytes(data))

    def test_analysis_discloses_one_required_memory_pass(self):
        result = analyze(buffer_program())
        self.assertEqual(1, result["static"]["input_passes"])
        self.assertEqual("O(n)", result["static"]["time_complexity"])
        self.assertIsNone(result["lowering"]["rule"])
        self.assertEqual("u64(const u64 *, u64)", result["lowering"]["abi"])
        self.assertEqual(4_194_304, result["contract"]["input_max_items"])
        self.assertEqual(33_554_432, result["static"]["external_input_bytes_max"])

    def test_buffer_lowering_is_a_fused_allocation_free_loop(self):
        text = emit_c(buffer_program(), symbol="buffer_kernel")
        self.assertIn("const uint64_t *data, uint64_t len", text)
        self.assertIn("data[index]", text)
        self.assertIn("for (", text)
        self.assertNotIn("malloc", text)
        self.assertNotIn("__uint128_t", text)
        self.assertEqual(text, emit_c(buffer_program(), specialize=False, symbol="buffer_kernel"))

    def test_stable_id_patch_changes_only_parity(self):
        program = buffer_program()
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
        self.assertEqual(203, interpret(changed, [3, 4, 5, 8, 13, 16]))

    def test_buffer_bound_patch_uses_buffer_field(self):
        program = buffer_program()
        patch = {
            "schema": "femtobun.patch/0",
            "base_sha256": content_hash(program),
            "ops": [
                {
                    "op": "set_input_bound",
                    "field": "max_items",
                    "expect": 4_194_304,
                    "value": 1024,
                }
            ],
        }
        self.assertEqual(1024, apply_transaction(program, patch).input.maximum_items)

    def test_cli_runs_json_buffer(self):
        with tempfile.TemporaryDirectory(prefix="fbu-buffer-cli-") as temporary:
            directory = Path(temporary)
            module = directory / "program.fbu"
            values = directory / "values.json"
            module.write_bytes(encode(buffer_program()))
            values.write_text("[3, 4, 5, 8, 13, 16]\n", encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                status = cli_main(["run-buffer", str(module), str(values)])
            self.assertEqual(0, status)
            self.assertEqual(
                {"ok": True, "input_items": 6, "result": 336},
                json.loads(output.getvalue()),
            )

    @unittest.skipUnless(os.environ.get("FBU_RUN_NATIVE_TESTS") == "1", "native smoke test is opt-in")
    def test_generated_native_buffer_kernel_matches_interpreter(self):
        clang, sdk = compiler()
        program = buffer_program()
        rng = random.Random(2204)
        cases = [[], [3, 4, 5, 8, 13, 16]]
        cases.extend([[rng.randrange(0, 1 << 64) for _ in range(size)] for size in (1, 7, 64)])
        with tempfile.TemporaryDirectory(prefix="fbu-buffer-native-") as temporary:
            directory = Path(temporary)
            source = directory / "buffer.c"
            library = directory / "buffer.dylib"
            source.write_text(emit_c(program, symbol="buffer_kernel"), encoding="utf-8")
            command = [str(clang), "-O3", "-dynamiclib"]
            if sdk is not None:
                command.extend(["-isysroot", str(sdk)])
            command.extend([str(source), "-o", str(library)])
            subprocess.run(command, check=True, capture_output=True, text=True)
            kernel = ctypes.CDLL(str(library)).buffer_kernel
            kernel.argtypes = [ctypes.POINTER(ctypes.c_uint64), ctypes.c_uint64]
            kernel.restype = ctypes.c_uint64
            for values in cases:
                array_type = ctypes.c_uint64 * len(values)
                native_values = array_type(*values) if values else None
                with self.subTest(items=len(values)):
                    self.assertEqual(interpret(program, values), kernel(native_values, len(values)))

    @unittest.skipUnless(os.environ.get("FBU_RUN_NATIVE_TESTS") == "1", "native smoke test is opt-in")
    def test_generated_native_buffer_kernel_traps_on_invalid_abi_inputs(self):
        clang, sdk = compiler()
        program = buffer_program()
        with tempfile.TemporaryDirectory(prefix="fbu-buffer-trap-") as temporary:
            directory = Path(temporary)
            kernel_source = directory / "buffer.c"
            driver_source = directory / "driver.c"
            executable = directory / "trap-driver"
            kernel_source.write_text(
                emit_c(program, symbol="buffer_kernel"),
                encoding="utf-8",
            )
            driver_source.write_text(
                f"""#include <stdint.h>

extern uint64_t buffer_kernel(const uint64_t *data, uint64_t len);

int main(int argc, char **argv) {{
    if (argc != 2) return 64;
    if (argv[1][0] == 'n') {{
        (void)buffer_kernel((const uint64_t *)0, UINT64_C(1));
    }} else {{
        uint64_t value = UINT64_C(2);
        (void)buffer_kernel(&value, UINT64_C({program.input.maximum_items + 1}));
    }}
    return 0;
}}
""",
                encoding="utf-8",
            )
            command = [str(clang), "-std=c11", "-O3"]
            if sdk is not None:
                command.extend(["-isysroot", str(sdk)])
            command.extend([str(kernel_source), str(driver_source), "-o", str(executable)])
            subprocess.run(command, check=True, capture_output=True, text=True)
            for case in ("null", "oversized"):
                with self.subTest(case=case):
                    completed = subprocess.run(
                        [str(executable), case],
                        capture_output=True,
                        text=True,
                    )
                    self.assertLess(
                        completed.returncode,
                        0,
                        f"invalid ABI input returned normally: {completed.stdout}{completed.stderr}",
                    )


if __name__ == "__main__":
    unittest.main()
