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

from femtobun.agent import apply_transaction, dependency_slice
from femtobun.checked_sum import CheckedSum, RESULT_BYTES
from femtobun.cli import main as cli_main
from femtobun.codec import content_hash, decode, encode
from femtobun.lower import analyze, emit_c, interpret
from femtobun.model import FbuError, MAX_BUFFER_ITEMS, program_from_dict


ROOT = Path(__file__).resolve().parents[1]
MASK64 = (1 << 64) - 1
CANONICAL_HEX = (
    "46425500030b636865636b65645f73756d01010676616c75657380808002"
    "020a0601011409010a14"
)
CANONICAL_HASH = "36ca9613b96775e9127f8716b196cc928b74e5e2057051fc13f00ed1cae50029"


def checked_sum_program():
    raw = json.loads((ROOT / "examples" / "checked_sum.json").read_text(encoding="utf-8"))
    return program_from_dict(raw)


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


class CheckedSumPipelineTests(unittest.TestCase):
    def test_v3_binary_is_exact_and_round_trips(self):
        program = checked_sum_program()
        encoded = encode(program)
        self.assertEqual(bytes.fromhex(CANONICAL_HEX), encoded)
        self.assertEqual(40, len(encoded))
        self.assertEqual(CANONICAL_HASH, content_hash(encoded))
        self.assertEqual((ROOT / "examples" / "checked_sum.fbu").read_bytes(), encoded)
        self.assertEqual(program, decode(encoded))

    def test_v0_v1_v2_canonical_bytes_remain_unchanged(self):
        for stem in ("sum_even_squares", "sum_even_buffer_squares", "clf_summary"):
            with self.subTest(stem=stem):
                raw = json.loads((ROOT / "examples" / f"{stem}.json").read_text(encoding="utf-8"))
                self.assertEqual(
                    (ROOT / "examples" / f"{stem}.fbu").read_bytes(),
                    encode(program_from_dict(raw)),
                )

    def test_model_enforces_exact_v3_input_graph_and_ceiling(self):
        raw = checked_sum_program().to_dict()
        raw["inputs"][0]["max_items"] = MAX_BUFFER_ITEMS
        self.assertEqual(MAX_BUFFER_ITEMS, program_from_dict(raw).input.maximum_items)

        invalid_documents = []
        too_large = checked_sum_program().to_dict()
        too_large["inputs"][0]["max_items"] = MAX_BUFFER_ITEMS + 1
        invalid_documents.append(too_large)
        wrong_type = checked_sum_program().to_dict()
        wrong_type["inputs"][0]["type"] = "u8"
        invalid_documents.append(wrong_type)
        extra_node = checked_sum_program().to_dict()
        extra_node["nodes"].append({"id": 30, "op": "checked_sum", "args": [10]})
        invalid_documents.append(extra_node)
        wrong_source = checked_sum_program().to_dict()
        wrong_source["nodes"][0]["args"] = [20]
        invalid_documents.append(wrong_source)
        wrong_output = checked_sum_program().to_dict()
        wrong_output["output"] = 10
        invalid_documents.append(wrong_output)
        bad_arity = checked_sum_program().to_dict()
        bad_arity["nodes"][1]["args"] = []
        invalid_documents.append(bad_arity)
        attrs = checked_sum_program().to_dict()
        attrs["nodes"][1]["attrs"] = {"value": 0}
        invalid_documents.append(attrs)
        for document in invalid_documents:
            with self.subTest(document=document):
                with self.assertRaises(FbuError):
                    program_from_dict(document)

    def test_opcodes_are_schema_local(self):
        v3 = checked_sum_program().to_dict()
        v3["nodes"][1]["op"] = "sum"
        with self.assertRaises(FbuError) as v3_error:
            program_from_dict(v3)
        self.assertEqual("E_OPCODE", v3_error.exception.code)

        v1 = json.loads(
            (ROOT / "examples" / "sum_even_buffer_squares.json").read_text(encoding="utf-8")
        )
        v1["nodes"][-1]["op"] = "checked_sum"
        with self.assertRaises(FbuError) as v1_error:
            program_from_dict(v1)
        self.assertEqual("E_OPCODE", v1_error.exception.code)

    def test_binary_rejects_wrong_kind_count_opcode_arity_and_trailing_data(self):
        canonical = encode(checked_sum_program())
        self.assertEqual(3, canonical[4])
        self.assertEqual(1, canonical[17])
        self.assertEqual(2, canonical[30])
        self.assertEqual(9, canonical[36])

        wrong_kind = bytearray(canonical)
        wrong_kind[17] = 2
        with self.assertRaises(FbuError) as error:
            decode(bytes(wrong_kind))
        self.assertEqual("E_INPUT_TYPE", error.exception.code)

        wrong_count = bytearray(canonical)
        wrong_count[30] = 3
        with self.assertRaises(FbuError) as error:
            decode(bytes(wrong_count))
        self.assertEqual("E_NODE_COUNT", error.exception.code)

        wrong_opcode = bytearray(canonical)
        wrong_opcode[36] = 5
        with self.assertRaises(FbuError) as error:
            decode(bytes(wrong_opcode))
        self.assertEqual("E_OPCODE", error.exception.code)

        bad_arity = canonical[:37] + bytes((0,)) + canonical[39:]
        with self.assertRaises(FbuError) as error:
            decode(bad_arity)
        self.assertEqual("E_SIGNATURE", error.exception.code)

        with self.assertRaises(FbuError) as error:
            decode(canonical + b"\x00")
        self.assertEqual("E_TRAILING", error.exception.code)

    def test_binary_rejects_nonminimal_bound_truncation_and_node_order(self):
        canonical = encode(checked_sum_program())
        nonminimal_bound = canonical[:26] + bytes((0x80, 0x80, 0x80, 0x82, 0x00)) + canonical[30:]
        with self.assertRaises(FbuError) as error:
            decode(nonminimal_bound)
        self.assertEqual("E_NONCANONICAL", error.exception.code)

        with self.assertRaises(FbuError) as error:
            decode(canonical[:-1])
        self.assertEqual("E_TRUNCATED", error.exception.code)

        wrong_order = bytearray(canonical)
        wrong_order[35] = 10
        with self.assertRaises(FbuError) as error:
            decode(bytes(wrong_order))
        self.assertEqual("E_NODE_ORDER", error.exception.code)

    def test_interpreter_empty_boundaries_and_sticky_overflow(self):
        program = checked_sum_program()
        cases = [
            ([], CheckedSum(0, 0)),
            ([1, 2, 3], CheckedSum(6, 0)),
            ([MASK64], CheckedSum(MASK64, 0)),
            ([MASK64, 1], CheckedSum(0, 1)),
            ([MASK64, 1, MASK64, 1], CheckedSum(0, 1)),
            ([MASK64, MASK64, MASK64], CheckedSum(MASK64 - 2, 1)),
        ]
        for values, expected in cases:
            with self.subTest(values=values):
                self.assertEqual(expected, interpret(program, values))
                self.assertIn(interpret(program, values).overflow, (0, 1))

    def test_interpreter_rejects_invalid_and_oversized_inputs_before_indexing(self):
        program = checked_sum_program()
        for value in ("not-a-buffer", b"bytes", [True], [-1], [MASK64 + 1], [1.0]):
            with self.subTest(value=value):
                with self.assertRaises(FbuError):
                    interpret(program, value)

        class OversizedBuffer(Sequence):
            def __len__(self):
                return program.input.maximum_items + 1

            def __getitem__(self, index):  # pragma: no cover, bound rejects first
                raise AssertionError("oversized input was indexed")

        with self.assertRaisesRegex(FbuError, "buffer length"):
            interpret(program, OversizedBuffer())

        class IndexBoundedBuffer(Sequence):
            def __len__(self):
                return 2

            def __getitem__(self, index):
                return (MASK64, 1)[index]

            def __iter__(self):  # pragma: no cover, checked indexing is required
                raise AssertionError("interpreter ignored the checked length")

        self.assertEqual(CheckedSum(0, 1), interpret(program, IndexBoundedBuffer()))

    def test_analysis_discloses_fixed_output_and_resources(self):
        result = analyze(checked_sum_program())
        self.assertEqual(1, result["static"]["input_passes"])
        self.assertEqual("O(n)", result["static"]["time_complexity"])
        self.assertEqual(0, result["static"]["heap_bytes"])
        self.assertEqual(0, result["static"]["dynamic_allocations"])
        self.assertEqual(33_554_432, result["static"]["external_input_bytes_max"])
        self.assertEqual(RESULT_BYTES, result["static"]["abi_result_write_bytes"])
        self.assertEqual("elements.checked_sum.fused.v0", result["lowering"]["rule"])
        self.assertEqual("void(const u64 *, u64, u64 *)", result["lowering"]["abi"])
        self.assertEqual("checked_sum_v0", result["contract"]["output"])
        self.assertEqual(RESULT_BYTES, result["contract"]["output_buffer"]["writable_bytes"])
        self.assertEqual("sticky_carry", result["contract"]["sum_overflow"])

    def test_checked_sum_selects_a_safe_exact_accumulator_from_its_bound(self):
        raw = checked_sum_program().to_dict()
        raw["inputs"][0]["max_items"] = 1
        small = program_from_dict(raw)
        analysis = analyze(small)
        self.assertEqual(64, analysis["lowering"]["arithmetic_width_bits"])
        self.assertEqual("u64", analysis["lowering"]["arithmetic_width_type"])
        lowered = emit_c(small, symbol="small_checked_sum")
        self.assertNotIn("__uint128_t", lowered)
        self.assertNotIn("arm_neon.h", lowered)
        self.assertEqual(CheckedSum(MASK64, 0), interpret(small, [MASK64]))
        self.assertEqual(128, analyze(checked_sum_program())["lowering"]["arithmetic_width_bits"])

    def test_lowering_is_one_allocation_free_pass_with_delayed_writes(self):
        text = emit_c(checked_sum_program(), symbol="checked_sum_kernel")
        self.assertTrue(text.startswith("/* Generated by Femtobun 0.4.0."))
        self.assertIn("void checked_sum_kernel(const uint64_t *data, uint64_t len, uint64_t *out)", text)
        self.assertIn("len > UINT64_C(4194304)", text)
        self.assertIn("out == (uint64_t *)0", text)
        self.assertIn("data == (const uint64_t *)0", text)
        self.assertIn("__builtin_expect(next_total < total, 0)", text)
        self.assertIn("checked_sum_kernel_mark_overflow(&overflow)", text)
        self.assertIn(
            "defined(__aarch64__) && defined(__ARM_NEON) && defined(__AARCH64EL__)", text
        )
        self.assertIn("!defined(FBU_CHECKED_SUM_SCALAR)", text)
        self.assertIn("vpadalq_u32", text)
        self.assertIn("uint64_t overflow = (exact >> 64) != 0", text)
        self.assertEqual(1, text.count("while ("))
        self.assertNotIn("malloc", text)
        loop = text.index("while (")
        self.assertGreater(text.index("out[0] = total"), loop)
        self.assertGreater(text.index("out[1] = overflow"), loop)
        self.assertEqual(
            text,
            emit_c(checked_sum_program(), specialize=False, symbol="checked_sum_kernel"),
        )

    def test_invalid_direct_program_is_not_lowered(self):
        invalid = replace(checked_sum_program(), output=99)
        with self.assertRaises(FbuError) as error:
            emit_c(invalid)
        self.assertEqual("E_LOWERING", error.exception.code)

    def test_stable_id_tools_support_the_v3_graph_and_buffer_bound(self):
        program = checked_sum_program()
        self.assertEqual([10, 20], [node["id"] for node in dependency_slice(program, 20)["nodes"]])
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
        changed = apply_transaction(program, patch)
        self.assertEqual(1024, changed.input.maximum_items)
        self.assertEqual(CheckedSum(6, 0), interpret(changed, [1, 2, 3]))

    def test_cli_run_buffer_serializes_named_result(self):
        with tempfile.TemporaryDirectory(prefix="fbu-checked-sum-cli-") as temporary:
            directory = Path(temporary)
            module = directory / "program.fbu"
            values = directory / "values.json"
            module.write_bytes(encode(checked_sum_program()))
            values.write_text(f"[{MASK64}, 1]\n", encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                status = cli_main(["run-buffer", str(module), str(values)])
            self.assertEqual(0, status)
            self.assertEqual(
                {
                    "ok": True,
                    "input_items": 2,
                    "result": {"wrapping_sum": 0, "overflow": 1},
                },
                json.loads(output.getvalue()),
            )

    @unittest.skipUnless(os.environ.get("FBU_RUN_NATIVE_TESTS") == "1", "native smoke test is opt-in")
    def test_generated_native_kernel_matches_interpreter_on_neon_and_forced_scalar_paths(self):
        clang, sdk = compiler()
        program = checked_sum_program()
        rng = random.Random(404)
        cases = [
            ("empty", []),
            ("single", [MASK64]),
            ("exact-limit", [MASK64 - 3, 1, 1, 1]),
            ("low-half-carry", [0xFFFFFFFF] * 16),
            ("many-wraps", [MASK64] * 17),
            # Carries through independent vector lanes must contribute to the
            # final exact reduction, rather than only their wrapping lane sum.
            ("lane-carries", [MASK64, 1, MASK64, 1]),
            # The scalar tail adds after the four-lane reduction.
            ("tail-carry", [0, 0, 0, 0, MASK64, 1]),
        ]
        cases.extend(
            (f"random-{size}", [rng.randrange(0, 1 << 64) for _ in range(size)])
            for size in (*range(2, 18), 63, 64, 65)
        )
        with tempfile.TemporaryDirectory(prefix="fbu-checked-sum-native-") as temporary:
            directory = Path(temporary)
            source = directory / "checked_sum.c"
            source.write_text(emit_c(program, symbol="checked_sum_kernel"), encoding="utf-8")
            kernels = {}
            for name, flags in (("guarded", []), ("forced-scalar", ["-DFBU_CHECKED_SUM_SCALAR"])):
                library = directory / f"checked_sum-{name}.dylib"
                command = [str(clang), "-std=c11", "-O3", "-dynamiclib", *flags]
                if sdk is not None:
                    command.extend(["-isysroot", str(sdk)])
                command.extend([str(source), "-o", str(library)])
                subprocess.run(command, check=True, capture_output=True, text=True)
                kernel = ctypes.CDLL(str(library)).checked_sum_kernel
                kernel.argtypes = [
                    ctypes.POINTER(ctypes.c_uint64),
                    ctypes.c_uint64,
                    ctypes.POINTER(ctypes.c_uint64),
                ]
                kernel.restype = None
                kernels[name] = kernel

            def invoke(kernel, native_values, length):
                canaries = (ctypes.c_uint64 * 4)(0xA5, 0, 0, 0x5A)
                output = ctypes.cast(
                    ctypes.byref(canaries, ctypes.sizeof(ctypes.c_uint64)),
                    ctypes.POINTER(ctypes.c_uint64),
                )
                kernel(native_values, length, output)
                self.assertEqual((0xA5, 0x5A), (canaries[0], canaries[3]))
                return canaries[1], canaries[2]

            for case, values in cases:
                with self.subTest(case=case):
                    array_type = ctypes.c_uint64 * len(values)
                    native_values = array_type(*values) if values else None
                    expected = interpret(program, values)
                    expected_values = (expected.wrapping_sum, expected.overflow)
                    results = {
                        name: invoke(kernel, native_values, len(values))
                        for name, kernel in kernels.items()
                    }
                    self.assertEqual({"guarded": expected_values, "forced-scalar": expected_values}, results)

            # Exercise the permitted maximum exactly. The last value forces a
            # carry after a full set of four-lane iterations.
            maximum_values = (ctypes.c_uint64 * program.input.maximum_items)()
            maximum_values[0] = MASK64
            maximum_values[-1] = 1
            maximum_results = {
                name: invoke(kernel, maximum_values, program.input.maximum_items)
                for name, kernel in kernels.items()
            }
            self.assertEqual({"guarded": (0, 1), "forced-scalar": (0, 1)}, maximum_results)

    @unittest.skipUnless(os.environ.get("FBU_RUN_NATIVE_TESTS") == "1", "native smoke test is opt-in")
    def test_generated_native_kernel_traps_on_invalid_abi_inputs(self):
        clang, sdk = compiler()
        program = checked_sum_program()
        with tempfile.TemporaryDirectory(prefix="fbu-checked-sum-trap-") as temporary:
            directory = Path(temporary)
            kernel_source = directory / "checked_sum.c"
            driver_source = directory / "driver.c"
            executable = directory / "trap-driver"
            kernel_source.write_text(emit_c(program, symbol="checked_sum_kernel"), encoding="utf-8")
            driver_source.write_text(
                f'''#include <stdint.h>

extern void checked_sum_kernel(const uint64_t *data, uint64_t len, uint64_t *out);

int main(int argc, char **argv) {{
    if (argc != 2) return 64;
    uint64_t value = UINT64_C(2);
    uint64_t out[2] = {{UINT64_C(7), UINT64_C(9)}};
    if (argv[1][0] == 'd') {{
        checked_sum_kernel((const uint64_t *)0, UINT64_C(1), out);
    }} else if (argv[1][0] == 'o') {{
        checked_sum_kernel(&value, UINT64_C(1), (uint64_t *)0);
    }} else {{
        checked_sum_kernel(&value, UINT64_C({program.input.maximum_items + 1}), out);
    }}
    return 0;
}}
''',
                encoding="utf-8",
            )
            command = [str(clang), "-std=c11", "-O3"]
            if sdk is not None:
                command.extend(["-isysroot", str(sdk)])
            command.extend([str(kernel_source), str(driver_source), "-o", str(executable)])
            subprocess.run(command, check=True, capture_output=True, text=True)
            for case in ("data-null", "out-null", "oversized"):
                with self.subTest(case=case):
                    completed = subprocess.run([str(executable), case], capture_output=True, text=True)
                    self.assertLess(completed.returncode, 0)


if __name__ == "__main__":
    unittest.main()
