"""Opt-in native checks for the generated scene C and Metal backends."""

from __future__ import annotations

import ctypes
import math
import random
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from femtobun.scene import parse_scene
from femtobun.scene_emit import emit_scene_c, emit_scene_metal


ROOT = Path(__file__).resolve().parents[1]
SCENE_SOURCE = """\
scene 37 25 8
1 sphere 8 8 6 4 1 0 0 0.25
2 sphere 8 8 4 3 0 1 0 0.5
3 capsule 26 4 5 31 20 5 3 0 0 1 0.75
4 sphere -8 18 4 2 1 1 0 0.1
5 capsule 35 5 3 35 5 11 2 0 1 1 0.2
orbit 3 8 0 1 0 0 0 1 0
"""


def native_compiler() -> tuple[Path, Path | None]:
    clang = shutil.which("clang")
    if clang is None:
        raise unittest.SkipTest("native scene tests require Clang")
    sdk: Path | None = None
    if sys.platform == "darwin" and shutil.which("xcrun") is not None:
        completed = subprocess.run(
            ["xcrun", "--sdk", "macosx", "--show-sdk-path"],
            check=False,
            capture_output=True,
            text=True,
        )
        if completed.returncode == 0:
            candidate = Path(completed.stdout.strip())
            if candidate.is_dir():
                sdk = candidate
    return Path(clang), sdk


HARNESS = r'''
static FbuScene native_scene;

uint32_t scene_test_pick(uint32_t x, uint32_t y) { return fbu_pick(&native_scene, x, y); }
void scene_test_init(void) { fbu_init(&native_scene); }
void scene_test_advance(uint32_t tick) { fbu_advance(&native_scene, tick); }
void scene_test_redraw(void) { fbu_redraw(&native_scene); }
int scene_test_render(uint32_t *pixels, size_t count) {
    return fbu_render(&native_scene, pixels, count);
}
int scene_test_reference(uint32_t *pixels, size_t count) {
    return fbu_reference(&native_scene, pixels, count);
}
int scene_test_set(
    uint32_t id, float ax, float ay, float az, float radius,
    float bx, float by, float bz, float roughness,
    float red, float green, float blue
) {
    FbuBody body = {ax, ay, az, radius, bx, by, bz, roughness, red, green, blue, 0.0f};
    return fbu_set(&native_scene, id, body);
}
'''


@unittest.skipUnless(
    os.environ.get("FBU_RUN_NATIVE_TESTS") == "1", "native scene tests are opt-in"
)
class SceneNativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        clang, sdk = native_compiler()
        cls.width = 37
        cls.height = 25
        cls.pixel_count = cls.width * cls.height
        cls.temporary = tempfile.TemporaryDirectory(prefix="fbu-scene-native-")
        directory = Path(cls.temporary.name)
        source = directory / "scene.c"
        library = directory / "scene.dylib"
        scene = parse_scene(SCENE_SOURCE)
        source.write_text(emit_scene_c(scene) + HARNESS, encoding="utf-8")
        command = [str(clang), "-std=c11", "-O3", "-dynamiclib" if sys.platform == "darwin" else "-shared", "-fPIC"]
        if sdk is not None:
            command.extend(["-isysroot", str(sdk)])
        command.extend([str(source), "-o", str(library)])
        subprocess.run(command, check=True, capture_output=True, text=True)
        cls.library = ctypes.CDLL(str(library))
        cls.library.scene_test_pick.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
        cls.library.scene_test_pick.restype = ctypes.c_uint32
        cls.library.scene_test_init.argtypes = []
        cls.library.scene_test_init.restype = None
        cls.library.scene_test_advance.argtypes = [ctypes.c_uint32]
        cls.library.scene_test_advance.restype = None
        cls.library.scene_test_redraw.argtypes = []
        cls.library.scene_test_redraw.restype = None
        pixels = ctypes.POINTER(ctypes.c_uint32)
        cls.library.scene_test_render.argtypes = [pixels, ctypes.c_size_t]
        cls.library.scene_test_render.restype = ctypes.c_int
        cls.library.scene_test_reference.argtypes = [pixels, ctypes.c_size_t]
        cls.library.scene_test_reference.restype = ctypes.c_int
        cls.library.scene_test_set.argtypes = [ctypes.c_uint32] + [ctypes.c_float] * 11
        cls.library.scene_test_set.restype = ctypes.c_int

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    def pixels(self) -> ctypes.Array[ctypes.c_uint32]:
        return (ctypes.c_uint32 * self.pixel_count)()

    def initialize(self) -> None:
        self.library.scene_test_init()
        # fbu_render updates only dirty tiles; retain a surface across calls.
        self.surface = self.pixels()

    def render_and_match_reference(self) -> tuple[int, tuple[int, ...]]:
        reference = self.pixels()
        dirty = self.library.scene_test_render(self.surface, self.pixel_count)
        self.assertGreaterEqual(dirty, 0)
        self.assertEqual(1, self.library.scene_test_reference(reference, self.pixel_count))
        self.assertEqual(tuple(reference), tuple(self.surface))
        return dirty, tuple(self.surface)

    def set_body(
        self,
        identifier: int,
        ax: float,
        ay: float,
        az: float,
        radius: float,
        bx: float,
        by: float,
        bz: float,
        roughness: float = 0.4,
        red: float = 0.2,
        green: float = 0.5,
        blue: float = 0.8,
    ) -> int:
        return self.library.scene_test_set(
            identifier,
            ax,
            ay,
            az,
            radius,
            bx,
            by,
            bz,
            roughness,
            red,
            green,
            blue,
        )

    def test_native_render_matches_reference_across_motion_and_edits(self) -> None:
        self.initialize()
        initial_dirty, initial = self.render_and_match_reference()
        self.assertEqual(20, initial_dirty)  # 5x4 grid includes partial right/bottom tiles
        self.assertEqual(0, self.render_and_match_reference()[0])

        self.library.scene_test_advance(1)
        moved_dirty, moved = self.render_and_match_reference()
        self.assertGreater(moved_dirty, 0)
        self.assertNotEqual(initial, moved)
        for tick in (2, 3, 8, 17):
            self.library.scene_test_advance(tick)
            self.assertGreaterEqual(self.render_and_match_reference()[0], 0)

        # A visible edit must cover both its new pixels and its old shadow footprint.
        self.assertEqual(1, self.set_body(1, 33, 22, 6, 4, 33, 22, 6, red=1, green=0, blue=1))
        edited_dirty, edited = self.render_and_match_reference()
        self.assertGreater(edited_dirty, 0)
        self.assertNotEqual(moved, edited)

        # A repeated update is dropped and therefore produces no dirty work.
        self.assertEqual(1, self.set_body(1, 33, 22, 6, 4, 33, 22, 6, red=1, green=0, blue=1))
        self.assertEqual(0, self.render_and_match_reference()[0])

        # Hiding, then an offscreen edit, preserve reference equivalence.
        self.assertEqual(1, self.set_body(1, 33, 22, 6, 0, 33, 22, 6))
        hidden_dirty, hidden = self.render_and_match_reference()
        self.assertGreater(hidden_dirty, 0)
        self.assertNotEqual(edited, hidden)
        self.assertEqual(1, self.set_body(1, -20, 12, 5, 3, -20, 12, 5))
        self.assertGreaterEqual(self.render_and_match_reference()[0], 0)

    def test_pick_is_depth_ordered_and_does_not_consume_edits(self):
        self.initialize()
        pick = self.library.scene_test_pick
        self.assertEqual(pick(8, 8), 1)
        self.assertEqual(pick(0, 0), 0)
        self.assertEqual(pick(37, 25), 0)
        self.assertEqual(1, self.set_body(1, 8, 8, 6, 0, 8, 8, 6))
        self.assertEqual(pick(8, 8), 2)
        self.assertGreater(self.render_and_match_reference()[0], 0)

    def test_mixed_edits_cross_tile_and_shadow_edges(self):
        self.initialize()
        rng = random.Random(171)
        for step in range(400):
            for index in range(1 + step % 3):
                x, y = rng.uniform(-35, 55), rng.uniform(-30, 40)
                radius = rng.choice((0, 0.25, 0.6, 2, 7))
                z = rng.uniform(8, 58)
                a = (x, y, z)
                b = a if index == 0 else (x+rng.uniform(-15, 16), y+10, z+19)
                self.assertEqual(self.set_body(rng.randrange(1, 5), *a, radius, *b), 1)
            self.render_and_match_reference()

    def test_native_rejects_invalid_updates_and_preserves_pending_dirty_work(self) -> None:
        self.initialize()
        short = self.pixels()
        self.assertEqual(-1, self.library.scene_test_render(short, self.pixel_count - 1))
        # Failure must not consume initial dirty tiles.
        self.assertGreater(self.render_and_match_reference()[0], 0)
        self.assertEqual(0, self.library.scene_test_reference(short, self.pixel_count - 1))

        baseline = self.render_and_match_reference()[1]
        self.assertEqual(0, self.set_body(999, 1, 1, 1, 1, 1, 1, 1))
        self.assertEqual(0, self.set_body(1, math.nan, 1, 6, 1, 1, 1, 6))
        self.assertEqual(0, self.set_body(1, 1, 1, 6, 1, 1, 1, math.inf))
        self.assertEqual(0, self.set_body(1, 1, 1, 6, -1, 1, 1, 6))
        self.assertEqual(0, self.render_and_match_reference()[0])
        self.library.scene_test_redraw()
        redraw_dirty, redrawn = self.render_and_match_reference()
        self.assertEqual(20, redraw_dirty)
        self.assertEqual(baseline, redrawn)

    def test_native_reference_spans_multiple_object_mask_words(self) -> None:
        # 41 primitives require two 32-bit tile-mask words.  The final capsule
        # is vertical in screen space, complementing the tilted capsule above.
        rows = ["scene 37 25 8"]
        for index in range(40):
            x = 2 + (index % 8) * 5
            y = 2 + (index // 8) * 5
            rows.append(f"{index + 1} sphere {x} {y} 2 0.75 0.2 0.4 0.6 0.5")
        rows.append("100 capsule 35 2 3 35 20 7 1 1 0.5 0 0.25")
        scene = parse_scene("\n".join(rows))
        self.assertGreater(len(scene.objects), 32)
        clang, sdk = native_compiler()
        with tempfile.TemporaryDirectory(prefix="fbu-scene-wide-") as temporary:
            directory = Path(temporary)
            source = directory / "wide.c"
            library_path = directory / "wide.dylib"
            source.write_text(emit_scene_c(scene) + HARNESS, encoding="utf-8")
            command = [str(clang), "-std=c11", "-O3", "-dynamiclib" if sys.platform == "darwin" else "-shared", "-fPIC"]
            if sdk is not None:
                command.extend(["-isysroot", str(sdk)])
            command.extend([str(source), "-o", str(library_path)])
            subprocess.run(command, check=True, capture_output=True, text=True)
            library = ctypes.CDLL(str(library_path))
            library.scene_test_init.argtypes = []
            library.scene_test_init.restype = None
            pixels = ctypes.POINTER(ctypes.c_uint32)
            library.scene_test_render.argtypes = [pixels, ctypes.c_size_t]
            library.scene_test_render.restype = ctypes.c_int
            library.scene_test_reference.argtypes = [pixels, ctypes.c_size_t]
            library.scene_test_reference.restype = ctypes.c_int
            count = scene.width * scene.height
            rendered = (ctypes.c_uint32 * count)()
            reference = (ctypes.c_uint32 * count)()
            library.scene_test_init()
            self.assertGreater(library.scene_test_render(rendered, count), 0)
            self.assertEqual(1, library.scene_test_reference(reference, count))
            self.assertEqual(tuple(reference), tuple(rendered))


@unittest.skipUnless(os.environ.get("FBU_RUN_NATIVE_TESTS") == "1" and
                     sys.platform == "darwin" and shutil.which("xcrun"), "Metal tests are opt-in")
class SceneMetalCompileTests(unittest.TestCase):
    def test_generated_metal_compiles(self) -> None:
        if subprocess.run(["xcrun","--find","metal"], capture_output=True).returncode:
            self.skipTest("Metal compiler unavailable")
        with tempfile.TemporaryDirectory(prefix="fbu-scene-metal-") as temporary:
            directory = Path(temporary)
            source = directory / "scene.metal"
            output = directory / "scene.air"
            source.write_text(emit_scene_metal(parse_scene(SCENE_SOURCE)), encoding="utf-8")
            subprocess.run(
                ["xcrun", "--sdk", "macosx", "metal", "-c", source, "-o", output],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertTrue(output.is_file())


if __name__ == "__main__":
    unittest.main()
