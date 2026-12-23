from __future__ import annotations

import contextlib
import ctypes
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from femtobun.cli import main as cli_main
from femtobun.field import parse_field
from femtobun.field_emit import emit_field_c, emit_field_metal
from femtobun.model import FbuError


CHANNELS = """\
grid 8 8
1 wave 1 0 4 1
2 wave 0 1 4 -1
3 add 1 2
4 mul 3 3
5 const 0.25
6 max 4 5
channels 3 4 6 5
"""

SURFACE = """\
grid 4 4
1 input
2 wave 1 1 4 1
3 add 1 2
surface 3
"""


class Cell(ctypes.Structure):
    _fields_ = [(name, ctypes.c_float) for name in "xyzw"]


def cell_values(cell: Cell) -> tuple[float, float, float, float]:
    return cell.x, cell.y, cell.z, cell.w


def compiler() -> tuple[Path, Path | None]:
    developer_dir = Path(
        os.environ.get("DEVELOPER_DIR", "/Applications/Xcode.app/Contents/Developer")
    ).resolve()
    clang = developer_dir / "Toolchains/XcodeDefault.xctoolchain/usr/bin/clang"
    if not clang.exists():
        found = shutil.which("clang")
        if found is None:
            raise unittest.SkipTest("native tests require Clang")
        clang = Path(found)
    sdk = developer_dir / "Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk"
    return clang, sdk if sdk.exists() else None


def build_kernel(field, directory: Path, stem: str):
    clang, sdk = compiler()
    source = directory / f"{stem}.c"
    library = directory / f"{stem}.dylib"
    source.write_text(emit_field_c(field), encoding="utf-8")
    command = [str(clang), "-std=c11", "-O3", "-ffp-contract=off"]
    if sys.platform == "darwin":
        command.append("-dynamiclib")
    else:
        command.extend(("-shared", "-fPIC"))
    if sdk is not None:
        command.extend(("-isysroot", str(sdk)))
    command.extend((str(source), "-lm", "-o", str(library)))
    subprocess.run(command, check=True, capture_output=True, text=True)
    kernel = ctypes.CDLL(str(library))
    kernel.fbu_bake.argtypes = [
        ctypes.POINTER(ctypes.c_float), ctypes.c_size_t, ctypes.c_uint,
        ctypes.POINTER(Cell), ctypes.c_size_t,
    ]
    kernel.fbu_bake.restype = ctypes.c_int
    if field.external:
        kernel.fbu_update.argtypes = [
            ctypes.POINTER(ctypes.c_float), ctypes.c_size_t, ctypes.c_uint, ctypes.c_uint,
            ctypes.POINTER(Cell), ctypes.c_size_t,
            ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint,
        ]
        kernel.fbu_update.restype = ctypes.c_int
    return kernel


class FieldTests(unittest.TestCase):
    def test_period_proofs_shared_nodes_channels_and_dense_mode(self):
        field = parse_field(CHANNELS)
        dense = parse_field(CHANNELS, dense=True)
        self.assertEqual((4, 4), field.tile)
        self.assertEqual((8, 8), dense.tile)
        self.assertEqual((1, 1), field.nodes[4].period)  # const is globally repeatable
        self.assertEqual((4, 4), field.nodes[5].period)
        self.assertEqual((3, 4, 6, 5), field.roots)
        self.assertEqual("channels", field.output)
        self.assertEqual(6, field.report()["active_ops"])
        self.assertEqual(4 * 4 * 16, field.report()["stored_bytes"])
        self.assertIn("float4(v3, v4, v6, v5)", emit_field_metal(field))
        self.assertIn("#define FBU_TW 4u", emit_field_c(field))

    def test_rejects_malformed_graphs_before_emission(self):
        bad = (
            "grid 4 4\n1 const 0\nsurface 2\n",  # forward root reference
            "grid 4 4\n1 wave 1 0 0 1\nsurface 1\n",
            "grid 4 4\n1 const 0\n1 const 1\nsurface 1\n",
            "grid 4 4\n1 add 1 1\nsurface 1\n",  # cyclic/self forward ref
            "grid 4 4\n1 const 0\nchannels 1 1 1\n",
            "grid 4 4\n1 const nan\nsurface 1\n",
            "grid 4 4\n1 const 0\nsurface 1\n☃",
        )
        for source in bad:
            with self.subTest(source=source):
                with self.assertRaises(FbuError) as error:
                    parse_field(source)
                self.assertEqual("E_FIELD", error.exception.code)

    def test_field_cli_writes_c_and_metal_and_reports_analysis(self):
        with tempfile.TemporaryDirectory(prefix="fbu-field-cli-") as temporary:
            directory = Path(temporary)
            source = directory / "channels.fbf"
            c_output = directory / "field.c"
            metal_output = directory / "field.metal"
            source.write_text(CHANNELS, encoding="ascii")
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                self.assertEqual(0, cli_main(["field", str(source)]))
            self.assertEqual((4, 4), tuple(json.loads(stdout.getvalue())["stored_grid"]))
            for target, output, marker in (("c", c_output, "fbu_bake"), ("metal", metal_output, "kernel void fbu_bake")):
                with self.subTest(target=target), contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, cli_main(["field", str(source), "--target", target, "-o", str(output)]))
                self.assertIn(marker, output.read_text(encoding="utf-8"))

    @unittest.skipUnless(os.environ.get("FBU_RUN_NATIVE_TESTS") == "1", "native smoke test is opt-in")
    def test_o3_c_matches_dense_scalar_math_and_dirty_halos(self):
        periodic = parse_field(CHANNELS)
        dense = parse_field(CHANNELS, dense=True)
        surface = parse_field(SURFACE)
        with tempfile.TemporaryDirectory(prefix="fbu-field-native-") as temporary:
            directory = Path(temporary)
            periodic_kernel = build_kernel(periodic, directory, "periodic")
            dense_kernel = build_kernel(dense, directory, "dense")
            periodic_cells = (Cell * 16)()
            dense_cells = (Cell * 64)()
            self.assertEqual(1, periodic_kernel.fbu_bake(None, 0, 1, periodic_cells, 16))
            self.assertEqual(1, dense_kernel.fbu_bake(None, 0, 1, dense_cells, 64))
            for z in range(8):
                for x in range(8):
                    got = periodic_cells[(z % 4) * 4 + x % 4]
                    exact = dense_cells[z * 8 + x]
                    self.assertAlmostEqual(exact.x, got.x, places=6)
                    self.assertAlmostEqual(exact.y, got.y, places=6)
                    self.assertAlmostEqual(exact.z, got.z, places=6)
                    self.assertAlmostEqual(exact.w, got.w, places=6)
            # Independent scalar evaluation of the channel DAG at x=1,z=0,tick=1.
            first = math.sin(math.pi) + math.sin(1.5 * math.pi)
            expected = (first, first * first, max(first * first, 0.25), 0.25)
            got = periodic_cells[1]
            for actual, value in zip((got.x, got.y, got.z, got.w), expected):
                self.assertAlmostEqual(value, actual, places=5)

            surface_kernel = build_kernel(surface, directory, "surface")
            values = (ctypes.c_float * 16)(*range(16))
            # Extra slots catch incorrect edge expansion before it can corrupt unrelated memory.
            current = (Cell * 32)()
            reference = (Cell * 16)()
            self.assertEqual(1, surface_kernel.fbu_bake(values, 16, 0, current, 16))
            for x, z in ((0, 0), (3, 0), (0, 3), (3, 3)):
                with self.subTest(dirty=(x, z)):
                    values[z * 4 + x] += 10.0
                    self.assertEqual(1, surface_kernel.fbu_update(values, 16, 0, 0, current, 16, x, z, 1, 1))
                    self.assertEqual(1, surface_kernel.fbu_bake(values, 16, 0, reference, 16))
                    for index in range(16):
                        self.assertEqual(cell_values(current[index]), cell_values(reference[index]))
                    self.assertEqual(
                        [(0.0, 0.0, 0.0, 0.0)] * 16,
                        [cell_values(current[i]) for i in range(16, 32)],
                    )
            self.assertEqual(1, surface_kernel.fbu_update(values, 16, 0, 3, current, 16, 0, 0, 1, 1))
            self.assertEqual(1, surface_kernel.fbu_bake(values, 16, 3, reference, 16))
            for index in range(16):
                self.assertEqual(cell_values(current[index]), cell_values(reference[index]))


if __name__ == "__main__":
    unittest.main()
