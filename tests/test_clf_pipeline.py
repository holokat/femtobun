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
from femtobun.clf import MASK64, SUMMARY_FIELDS, ClfSummary
from femtobun.codec import content_hash, decode, encode
from femtobun.cli import main as cli_main
from femtobun.lower import analyze, emit_c, interpret
from femtobun.model import FbuError, MAX_BYTE_BUFFER_BYTES, program_from_dict


ROOT = Path(__file__).resolve().parents[1]
CANONICAL_HEX = (
    "46425500020b636c665f73756d6d6172790201036c6f678080808001020a"
    "0701011408010a14"
)
CANONICAL_HASH = "fba425a9a4d6a9b883ca11211843a671521477272ad72c89a162eadce10b5313"


def clf_program():
    raw = json.loads((ROOT / "examples" / "clf_summary.json").read_text(encoding="utf-8"))
    return program_from_dict(raw)


def line(
    request: bytes = b"GET / HTTP/1.0",
    status: bytes = b"200",
    size: bytes = b"0",
    timestamp: bytes = b"10/Oct/2000:13:55:36 -0700",
) -> bytes:
    return b"host - user [" + timestamp + b'] "' + request + b'" ' + status + b" " + size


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


class ClfPipelineTests(unittest.TestCase):
    def test_v2_binary_is_exact_and_round_trips(self):
        program = clf_program()
        encoded = encode(program)
        self.assertEqual(bytes.fromhex(CANONICAL_HEX), encoded)
        self.assertEqual(38, len(encoded))
        self.assertEqual(CANONICAL_HASH, content_hash(encoded))
        self.assertEqual((ROOT / "examples" / "clf_summary.fbu").read_bytes(), encoded)
        self.assertEqual(program, decode(encoded))

    def test_model_enforces_v2_input_shape_and_implementation_ceiling(self):
        raw = clf_program().to_dict()
        raw["inputs"][0]["max_bytes"] = MAX_BYTE_BUFFER_BYTES
        self.assertEqual(MAX_BYTE_BUFFER_BYTES, program_from_dict(raw).input.maximum_bytes)

        raw["inputs"][0]["max_bytes"] += 1
        with self.assertRaisesRegex(FbuError, "max_bytes"):
            program_from_dict(raw)

        raw = clf_program().to_dict()
        raw["nodes"][1]["args"] = [1]
        with self.assertRaises(FbuError) as error:
            program_from_dict(raw)
        self.assertIn(error.exception.code, {"E_SIGNATURE", "E_V2_SHAPE"})

    def test_binary_version_rejects_cross_version_opcodes(self):
        v2 = bytearray(encode(clf_program()))
        record = bytes((10, 7, 1, 1))
        offset = v2.index(record)
        v2[offset + 1] = 1
        with self.assertRaises(FbuError) as error:
            decode(bytes(v2))
        self.assertEqual("E_OPCODE", error.exception.code)

        v1 = bytearray((ROOT / "examples" / "sum_even_buffer_squares.fbu").read_bytes())
        record = bytes((10, 6, 1, 1))
        offset = v1.index(record)
        v1[offset + 1] = 7
        with self.assertRaises(FbuError) as error:
            decode(bytes(v1))
        self.assertEqual("E_OPCODE", error.exception.code)

    def test_v2_binary_rejects_malformed_new_fields_and_records(self):
        canonical = encode(clf_program())
        self.assertEqual(2, canonical[17])
        self.assertEqual(bytes((0x80, 0x80, 0x80, 0x80, 0x01)), canonical[23:28])
        self.assertEqual(2, canonical[28])

        wrong_kind = bytearray(canonical)
        wrong_kind[17] = 1
        with self.assertRaises(FbuError) as error:
            decode(bytes(wrong_kind))
        self.assertEqual("E_INPUT_TYPE", error.exception.code)

        nonminimal_bound = (
            canonical[:23]
            + bytes((0x80, 0x80, 0x80, 0x80, 0x81, 0x00))
            + canonical[28:]
        )
        with self.assertRaises(FbuError) as error:
            decode(nonminimal_bound)
        self.assertEqual("E_NONCANONICAL", error.exception.code)

        wrong_count = bytearray(canonical)
        wrong_count[28] = 3
        with self.assertRaises(FbuError) as error:
            decode(bytes(wrong_count))
        self.assertEqual("E_NODE_COUNT", error.exception.code)

        self.assertEqual(bytes((10, 7, 1, 1)), canonical[29:33])
        bad_arity = canonical[:31] + bytes((0,)) + canonical[33:]
        with self.assertRaises(FbuError) as error:
            decode(bad_arity)
        self.assertEqual("E_SIGNATURE", error.exception.code)

        with self.assertRaises(FbuError) as error:
            decode(canonical + b"\x00")
        self.assertEqual("E_TRAILING", error.exception.code)

    def test_mixed_line_endings_empty_line_final_tail_and_sum_carry(self):
        payload = (
            line(size=b"2326")
            + b"\n\n"
            + line(request=b"HEAD / HTTP/1.0", status=b"404", size=b"-")
            + b"\r\n"
            + line(request=b"POST / HTTP/1.0", status=b"500", size=str(MASK64).encode())
        )
        self.assertEqual(
            {
                "physical_lines": 4,
                "valid_records": 3,
                "malformed_records": 1,
                "response_bytes": 2325,
                "response_bytes_overflow": 1,
                "missing_response_bytes": 1,
                "status_1xx": 0,
                "status_2xx": 1,
                "status_3xx": 0,
                "status_4xx": 1,
                "status_5xx": 1,
                "status_other": 0,
                "method_get": 1,
                "method_head": 1,
                "method_post": 1,
                "method_other": 0,
            },
            interpret(clf_program(), payload).to_dict(),
        )
        terminated = line() + b"\n"
        self.assertEqual(1, interpret(clf_program(), terminated).physical_lines)
        self.assertEqual(1, interpret(clf_program(), terminated).valid_records)

    def test_status_buckets_methods_and_all_request_escapes(self):
        escaped_tail = (
            b"/"
            + b"\\\\"
            + b'\\"'
            + b"\\b"
            + b"\\f"
            + b"\\n"
            + b"\\r"
            + b"\\t"
            + b"\\v"
            + b"\\x4A"
            + b" HTTP/1.0"
        )
        requests = [
            b"GET " + escaped_tail,
            b"HEAD / HTTP/1.0",
            b"POST / HTTP/1.0",
            b"OPTIONS / HTTP/1.0",
            b"-",
            b"GET",
            b"HEAD",
            b"POST",
            b" HTTP/1.0",
        ]
        statuses = [b"100", b"200", b"300", b"400", b"500", b"000", b"600", b"999", b"-"]
        payload = b"\n".join(
            line(request=request, status=status) for request, status in zip(requests, statuses)
        )
        summary = interpret(clf_program(), payload)
        self.assertEqual(9, summary.valid_records)
        self.assertEqual(0, summary.malformed_records)
        self.assertEqual((1, 1, 1, 1, 1, 4), summary.to_values()[6:12])
        self.assertEqual((2, 2, 2, 3), summary.to_values()[12:16])

    def test_timestamp_boundaries_and_malformed_lines_are_line_local(self):
        timestamps = [
            b"31/Dec/9999:23:59:60 +2359",
            b"10/Oct/2000:13:55:61 -0700",
            b"10/Foo/2000:13:55:36 -0700",
            b"00/Oct/2000:13:55:36 -0700",
            b"32/Oct/2000:13:55:36 -0700",
            b"10/Oct/2000:24:00:00 -0700",
            b"10/Oct/2000:13:60:00 -0700",
            b"10/Oct/2000:13:55:36 +2400",
            b"10/Oct/2000:13:55:36 -1260",
        ]
        payload = b"\n".join(line(timestamp=value) for value in timestamps)
        summary = interpret(clf_program(), payload)
        self.assertEqual(9, summary.physical_lines)
        self.assertEqual(1, summary.valid_records)
        self.assertEqual(8, summary.malformed_records)
        self.assertEqual(1, summary.method_get)
        self.assertEqual(1, summary.status_2xx)

    def test_calendar_combinations_are_syntax_only(self):
        payload = b"\n".join(
            [
                line(timestamp=b"31/Feb/2001:00:00:00 +0000"),
                line(timestamp=b"31/Apr/2000:23:59:60 -2359"),
            ]
        )
        summary = interpret(clf_program(), payload)
        self.assertEqual(2, summary.valid_records)
        self.assertEqual(0, summary.malformed_records)

    def test_method_classification_uses_the_raw_unescaped_prefix(self):
        payload = b"\n".join(
            [
                line(request=b"GET / HTTP/1.0"),
                line(request=b"\\x47ET / HTTP/1.0"),
                line(request=b"G\\x45T / HTTP/1.0"),
            ]
        )
        summary = interpret(clf_program(), payload)
        self.assertEqual(3, summary.valid_records)
        self.assertEqual(1, summary.method_get)
        self.assertEqual(2, summary.method_other)

    def test_invalid_request_escapes_spacing_and_raw_bytes_are_malformed(self):
        requests = [b"", b"GET /\\a HTTP/1.0", b"GET /\\x0G HTTP/1.0", b"GET /trail\\"]
        malformed = [line(request=value) for value in requests]
        malformed.extend(
            [
                line().replace(b"host -", b"host  -", 1),
                line().replace(b"host -", b"host\t-", 1),
                line(request=b"GET /\x1f HTTP/1.0"),
                line() + b"\rX",
            ]
        )
        payload = b"\n".join(malformed) + b"\n" + line(size=b"7")
        summary = interpret(clf_program(), payload)
        self.assertEqual(9, summary.physical_lines)
        self.assertEqual(1, summary.valid_records)
        self.assertEqual(8, summary.malformed_records)
        self.assertEqual(7, summary.response_bytes)

    def test_size_token_overflow_is_malformed_without_setting_sum_overflow(self):
        payload = (
            line(size=str(MASK64 + 1).encode())
            + b"\n"
            + line(size=str(MASK64).encode())
        )
        summary = interpret(clf_program(), payload)
        self.assertEqual(1, summary.valid_records)
        self.assertEqual(1, summary.malformed_records)
        self.assertEqual(MASK64, summary.response_bytes)
        self.assertEqual(0, summary.response_bytes_overflow)

    def test_interpreter_enforces_raw_byte_type_and_module_bound(self):
        program = clf_program()
        self.assertEqual(ClfSummary.from_values([0] * 16), interpret(program, b""))
        self.assertEqual(interpret(program, b"\n"), interpret(program, bytearray(b"\n")))
        for value in ("log", [1, 2, 3], memoryview(b"log")):
            with self.subTest(value=type(value).__name__):
                with self.assertRaises(FbuError) as error:
                    interpret(program, value)
                self.assertEqual("E_TYPE", error.exception.code)

        raw = program.to_dict()
        raw["inputs"][0]["max_bytes"] = 1
        bounded = program_from_dict(raw)
        with self.assertRaises(FbuError) as error:
            interpret(bounded, b"xx")
        self.assertEqual("E_PRECONDITION", error.exception.code)

    def test_analysis_and_fused_lowering_disclose_fixed_resources(self):
        program = clf_program()
        result = analyze(program)
        self.assertEqual(1, result["static"]["input_passes"])
        self.assertEqual("O(n)", result["static"]["time_complexity"])
        self.assertEqual(1 << 28, result["static"]["external_input_bytes_max"])
        self.assertEqual(128, result["static"]["abi_result_write_bytes"])
        self.assertEqual(128, result["static"]["output_bytes"])
        self.assertEqual("void(const u8 *, u64, u64 *)", result["lowering"]["abi"])
        self.assertEqual("clf_summary_v0", result["contract"]["output"])
        self.assertEqual(
            {"alignment_bytes": 8, "caller_owned": True, "writable_bytes": 128},
            result["contract"]["output_buffer"],
        )

        text = emit_c(program, symbol="clf_kernel")
        self.assertIn("void clf_kernel(const uint8_t *data, uint64_t len, uint64_t *out)", text)
        self.assertIn("uint64_t summary[FBU_SUMMARY_SLOTS] = {0};", text)
        self.assertIn("while (index < len)", text)
        self.assertNotIn("malloc", text)
        self.assertEqual(text, emit_c(program, specialize=False, symbol="clf_kernel"))

    def test_emitted_clf_c_selects_neon_without_losing_scalar_portability(self):
        text = emit_c(clf_program(), symbol="clf_kernel")
        self.assertIn("defined(__aarch64__) && defined(__ARM_NEON)", text)
        self.assertIn("FBU_CLF_FORCE_SCALAR", text)
        self.assertIn("fbu_clf_next_lf", text)
        self.assertIn("vld1q_u8", text)

    def test_stable_id_bound_patch_and_slice(self):
        program = clf_program()
        patch = {
            "schema": "femtobun.patch/0",
            "base_sha256": content_hash(program),
            "ops": [
                {
                    "op": "set_input_bound",
                    "field": "max_bytes",
                    "expect": 1 << 28,
                    "value": 1024,
                }
            ],
            "envelope": {"touch_nodes": [1]},
        }
        changed = apply_transaction(program, patch)
        self.assertEqual(1024, changed.input.maximum_bytes)
        self.assertTrue(semantic_diff(program, changed)["interface_changed"])
        self.assertEqual([10], [node["id"] for node in dependency_slice(program, 10)["nodes"]])

        patch["base_sha256"] = content_hash(program)
        patch["ops"][0]["field"] = "max_items"
        with self.assertRaises(FbuError) as error:
            apply_transaction(program, patch)
        self.assertEqual("E_PATCH_FIELD", error.exception.code)

    def test_cli_run_bytes_emits_named_summary(self):
        with tempfile.TemporaryDirectory(prefix="fbu-clf-cli-") as temporary:
            directory = Path(temporary)
            data_path = directory / "access.log"
            data_path.write_bytes(line(size=b"42") + b"\n")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                status = cli_main(
                    ["run-bytes", str(ROOT / "examples" / "clf_summary.fbu"), str(data_path)]
                )
            self.assertEqual(0, status)
            payload = json.loads(output.getvalue())
            self.assertEqual(True, payload["ok"])
            self.assertEqual(len(line(size=b"42") + b"\n"), payload["input_bytes"])
            self.assertEqual(set(SUMMARY_FIELDS), set(payload["result"]))
            self.assertEqual(42, payload["result"]["response_bytes"])

    def test_cli_run_bytes_rejects_file_from_metadata_before_reading_it(self):
        raw = clf_program().to_dict()
        raw["inputs"][0]["max_bytes"] = 1
        bounded = program_from_dict(raw)
        with tempfile.TemporaryDirectory(prefix="fbu-clf-cli-bound-") as temporary:
            directory = Path(temporary)
            module_path = directory / "bounded.fbu"
            data_path = directory / "oversized.log"
            module_path.write_bytes(encode(bounded))
            with data_path.open("wb") as handle:
                handle.truncate(1024)
            error = io.StringIO()
            with contextlib.redirect_stderr(error):
                status = cli_main(["run-bytes", str(module_path), str(data_path)])
            self.assertEqual(2, status)
            payload = json.loads(error.getvalue())
            self.assertEqual("E_PRECONDITION", payload["error"]["code"])

    @unittest.skipUnless(
        os.environ.get("FBU_RUN_NATIVE_TESTS") == "1", "native smoke test is opt-in"
    )
    def test_native_clf_kernel_matches_interpreter(self):
        clang, sdk = compiler()
        program = clf_program()
        all_escapes = (
            b"GET /"
            + b"\\\\"
            + b'\\"'
            + b"\\b\\f\\n\\r\\t\\v\\x4A"
            + b" HTTP/1.0"
        )
        cases = [
            b"",
            b"\n",
            line(size=b"42") + b"\n",
            line(request=b"GET /\\x41 HTTP/1.0", status=b"000", size=b"-") + b"\r\n",
            line(size=str(MASK64 + 1).encode()) + b"\n" + line(size=b"9"),
            line(size=str(MASK64).encode()) + b"\n" + line(size=b"1"),
            line(request=all_escapes, status=b"999")
            + b"\r\n"
            + line(request=b"HEAD", status=b"100")
            + b"\n"
            + line(request=b"POST", status=b"500"),
            b"\n".join(
                line(status=status)
                for status in (b"100", b"200", b"300", b"400", b"500", b"000", b"600", b"-")
            ),
            b"\n".join(
                [
                    line(timestamp=b"31/Feb/2001:23:59:60 +2359"),
                    line(timestamp=b"10/Oct/2000:13:55:61 -0700"),
                    line(timestamp=b"10/Oct/2000:13:55:36 +2400"),
                ]
            ),
            line(request=b"GET /\\a HTTP/1.0")
            + b"\n"
            + line(request=b"GET /trail\\")
            + b"\n"
            + line().replace(b"host -", b"host  -", 1)
            + b"\n"
            + line(request=b"\\x47ET / HTTP/1.0"),
            line() + b"\n\n" + line(size=b"-") + b"\r\n" + line(status=b"-"),
        ]
        for width in range(0, 65):
            cases.extend(
                [
                    line(request=b"GET /" + b"x" * width + b" HTTP/1.0") + b"\n",
                    b"bad" + b"x" * width + b"\n" + line(size=b"7"),
                    line()[:width],
                ]
            )
        generator = random.Random(0xC1F2026)
        cases.extend(generator.randbytes(generator.randrange(0, 257)) for _ in range(128))
        with tempfile.TemporaryDirectory(prefix="fbu-clf-native-") as temporary:
            directory = Path(temporary)
            source = directory / "clf.c"
            source.write_text(emit_c(program, symbol="clf_kernel"), encoding="utf-8")
            for name, flags in (("selected", []), ("scalar", ["-DFBU_CLF_FORCE_SCALAR"])):
                library = directory / f"clf-{name}.dylib"
                command = [str(clang), "-std=c11", "-O3", "-dynamiclib", *flags]
                if sdk is not None:
                    command.extend(["-isysroot", str(sdk)])
                command.extend([str(source), "-o", str(library)])
                subprocess.run(command, check=True, capture_output=True, text=True)
                kernel = ctypes.CDLL(str(library)).clf_kernel
                kernel.argtypes = [
                    ctypes.POINTER(ctypes.c_uint8),
                    ctypes.c_uint64,
                    ctypes.POINTER(ctypes.c_uint64),
                ]
                kernel.restype = None
                for payload in cases:
                    input_type = ctypes.c_uint8 * len(payload)
                    native_input = input_type(*payload) if payload else None
                    native_output = (ctypes.c_uint64 * 16)()
                    kernel(native_input, len(payload), native_output)
                    with self.subTest(implementation=name, payload=payload):
                        self.assertEqual(
                            interpret(program, payload).to_values(), tuple(native_output)
                        )

    @unittest.skipUnless(
        os.environ.get("FBU_RUN_NATIVE_TESTS") == "1", "native smoke test is opt-in"
    )
    def test_native_clf_kernel_traps_on_invalid_abi_inputs(self):
        clang, sdk = compiler()
        raw = clf_program().to_dict()
        raw["inputs"][0]["max_bytes"] = 8
        program = program_from_dict(raw)
        with tempfile.TemporaryDirectory(prefix="fbu-clf-trap-") as temporary:
            directory = Path(temporary)
            kernel_source = directory / "clf.c"
            driver_source = directory / "driver.c"
            executable = directory / "trap-driver"
            kernel_source.write_text(emit_c(program, symbol="clf_kernel"), encoding="utf-8")
            driver_source.write_text(
                """#include <stdint.h>

extern void clf_kernel(const uint8_t *data, uint64_t len, uint64_t *out);

int main(int argc, char **argv) {
    uint8_t data = 0;
    uint64_t out[16] = {0};
    if (argc != 2) return 64;
    if (argv[1][0] == 'n') clf_kernel((const uint8_t *)0, UINT64_C(1), out);
    else if (argv[1][0] == 'o' && argv[1][1] == 'u') {
        clf_kernel(&data, UINT64_C(0), (uint64_t *)0);
    }
    else clf_kernel((const uint8_t *)(uintptr_t)1, UINT64_C(9), out);
    return 0;
}
""",
                encoding="utf-8",
            )
            command = [str(clang), "-std=c11", "-O3"]
            if sdk is not None:
                command.extend(["-isysroot", str(sdk)])
            command.extend([str(kernel_source), str(driver_source), "-o", str(executable)])
            subprocess.run(command, check=True, capture_output=True, text=True)
            return_codes = {}
            for case in ("null", "out", "oversized"):
                with self.subTest(case=case):
                    completed = subprocess.run(
                        [str(executable), case], capture_output=True, text=True
                    )
                    self.assertLess(completed.returncode, 0)
                    return_codes[case] = completed.returncode
            self.assertEqual(
                return_codes["null"],
                return_codes["oversized"],
                "over-limit input was dereferenced before the length trap",
            )


if __name__ == "__main__":
    unittest.main()
