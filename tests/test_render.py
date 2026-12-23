"""Safety and numerical checks for rendered fields."""

from __future__ import annotations

import ctypes
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from femtobun.field import parse_field
from femtobun.field_emit import emit_field_metal
from femtobun.model import FbuError
from tests.test_fields import build_kernel, Cell, cell_values

ROOT = Path(__file__).resolve().parents[1]


class RenderTests(unittest.TestCase):
    def test_reject_invalid_dimensions_and_unbounded_expressions(self):
        for code in ("grid 2 3\n1 input\nspheres 2048 1 1 1 1",
                     "grid 2 2\n1 input\n2 mul 1 1\n3 mul 2 2\nsurface 3",
                     "grid 0 2\n1 input\nsurface 1",
                     "grid 2 2\n1 input\nspheres 0 1 1 1 1"):
            with self.subTest(code=code), self.assertRaises(FbuError):
                parse_field(code)

    def test_period_must_tile_entire_axis(self):
        graph = parse_field("grid 9 12\n1 wave -2 1 4 1\n2 input\nsurface 1")
        self.assertEqual(graph.tile, (9, 4))
        self.assertFalse(graph.external)
        self.assertEqual(len(graph.nodes), 1)
        graph = parse_field("grid 48 32\n1 wave 1 0 6 0\n2 wave 1 1 8 0\n3 min 1 2\nsurface 3")
        self.assertEqual(graph.tile, (24, 8))

    @unittest.skipUnless(os.environ.get("FBU_RUN_NATIVE_TESTS") == "1", "native tests are opt-in")
    def test_material_update_matches_full_render_and_rejects_unsafe_extents(self):
        graph = parse_field("grid 3 2\n1 input\n2 const 0.25\nspheres 17 1 2 2 2")
        count = 3 * 2 * 17 * 17
        self.assertEqual(graph.report()["stored_bytes"], count * 16)
        data = (ctypes.c_float * 6)(0.1, 0.2, 0.3, 0.4, 0.5, 0.6)
        current, dense = (Cell * count)(), (Cell * count)()
        with tempfile.TemporaryDirectory() as tmp:
            lib = build_kernel(graph, Path(tmp), "studio")
            self.assertFalse(lib.fbu_bake(data, 5, 0, current, count))
            self.assertFalse(lib.fbu_bake(data, 6, 0, current, count-1))
            self.assertTrue(lib.fbu_bake(data, 6, 0, current, count))
            original = bytes(current)
            for rect in [(2, 1, 2, 1), (0, 0, 0, 1), (2**32-1, 1, 1, 1)]:
                self.assertFalse(lib.fbu_update(data, 6, 0, 0, current, count, *rect))
                self.assertEqual(original, bytes(current))
            data[5] = 0.95
            self.assertTrue(lib.fbu_update(data, 6, 0, 0, current, count, 2, 1, 1, 1))
            self.assertTrue(lib.fbu_bake(data, 6, 0, dense, count))
            self.assertNotEqual(original, bytes(current))
            self.assertEqual(bytes(current), bytes(dense))
            for pixel in current:
                self.assertTrue(all(math.isfinite(v) for v in cell_values(pixel)))
                self.assertEqual(pixel.w, 1)

    @unittest.skipUnless(os.environ.get("FBU_RUN_NATIVE_TESTS") == "1" and sys.platform == "darwin",
                         "requires the Apple Metal toolchain")
    def test_all_examples_compile_to_metal(self):
        if subprocess.run(["xcrun", "--find", "metal"], capture_output=True).returncode:
            self.skipTest("Metal compiler unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            for path in sorted((ROOT / "examples/fields").glob("*.fbf")):
                source = Path(tmp) / "field.metal"
                source.write_text(emit_field_metal(parse_field(path.read_text())))
                with self.subTest(name=path.name):
                    subprocess.run(["xcrun", "-sdk", "macosx", "metal", "-c", source,
                                    "-o", Path(tmp) / "field.air"], check=True, capture_output=True)
