from __future__ import annotations

import unittest

from femtobun.model import FbuError
from femtobun.scene import Object, Orbit, parse_scene


SCENE = """\
# Retained scene with blank lines and trailing comments.
scene 17 9 8 # width height tile

2 sphere 1 2 3 0.5 0.1 0.2 0.3 1
7 capsule -1 -2 2 4 5 6 1 0 1 0 0.25
orbit 2 60 0 1 0 0 0 1 0 # only a translation
orbit 7 7 6 0 0 0 1 0 0
"""


class SceneParserTests(unittest.TestCase):
    def test_parses_preserves_source_order_and_reports_tiles(self):
        scene = parse_scene(SCENE)
        self.assertEqual((17, 9, 8), (scene.width, scene.height, scene.tile))
        self.assertEqual((2, 7), tuple(item.id for item in scene.objects))
        self.assertEqual((2, 7), tuple(item.id for item in scene.orbits))
        self.assertEqual(Object(2, (1.0, 2.0, 3.0), (1.0, 2.0, 3.0), 0.5, (0.1, 0.2, 0.3), 1.0), scene.objects[0])
        self.assertEqual(Orbit(7, 7, 6, (0.0, 0.0, 0.0), (1.0, 0.0, 0.0)), scene.orbits[1])
        self.assertEqual(
            {
                "schema": "femtobun.scene/0",
                "dimensions": [17, 9],
                "tile": 8,
                "tile_grid": [3, 2],
                "tiles_x": 3,
                "tiles_y": 2,
                "tile_count": 6,
                "object_count": 2,
                "orbit_count": 2,
                "output_bytes": 17 * 9 * 4,
            },
            scene.report(),
        )

    def test_rejects_graph_and_numeric_violations(self):
        invalid = (
            "scene 4 4 12\n1 sphere 0 0 1 1 0 0 0 0\n",
            "scene 4 4 8\n1 sphere 0 0 1e0 1 0 0 0 0\n",
            "scene 4 4 8\n1 sphere 0 0 0.49 0.5 0 0 0 0\n",
            "scene 4 4 8\n1 sphere 0 0 1 0.5 0 0 0 0\n1 sphere 0 0 1 0.5 0 0 0 0\n",
            "scene 4 4 8\norbit 1 2 0 0 0 0 0 0 0\n1 sphere 0 0 1 0.5 0 0 0 0\n",
            "scene 4 4 8\n1 sphere 0 0 1 0.5 0 0 0 0\norbit 1 2 2 0 0 0 0 0 0\n",
            "scene 4 4 8\n1 sphere 0 0 1 0.5 0 0 0 0\norbit 1 2 0 0 0 1 0 0 0\n",
            "scene 4 4 8\n1 sphere 16384 0 1 0.5 0 0 0 0\norbit 1 2 0 16384 0 0 1 0 0\n",
            "scene 4 4 8\n" + "9" * 5000 + " sphere 0 0 1 0.5 0 0 0 0\n",
        )
        for source in invalid:
            with self.subTest(source=source[:80]):
                with self.assertRaises(FbuError) as error:
                    parse_scene(source)
                self.assertEqual("E_SCENE", error.exception.code)

    def test_radial_repetition_ring_closure_and_shared_track(self):
        scene = parse_scene("""scene 96 96 8
100 ring 12 48 48 20 21 0 0 0 16 -8 2 1 0 0 0.2
40 sphere 48 48 20 3 0 1 1 0.15
follow 40 100 60 7
1 capsule 54 48 4 62 48 4 2 1 1 1 1
2 radial 1 4 48 48
""")
        self.assertEqual(len(scene.objects), 17)
        self.assertEqual(scene.objects[11].b, scene.objects[0].a)
        self.assertEqual(scene.orbits[0], Orbit(40, 60, 7, (21, 0, 0), (0, 16, -8)))
        self.assertEqual(scene.objects[-3].a, (48, 54, 4))
        self.assertEqual(scene.objects[-3].b, (48, 62, 4))

    def test_reject_bad_expansions(self):
        base = "scene 96 96 8\n1 sphere 48 48 20 3 0 1 1 0.15\n"
        for line in (
            "2 radial 9 4 48 48", "1 radial 1 4 48 48", "3 radial 1 1 0 0",
            "2147483647 radial 1 3 0 0", "follow 1 8 13 1",
            "2 ring 11 48 48 20 21 0 0 0 16 -20 2 1 0 0 0.2",
            "2 radial 1 512 48 48\n600 radial 1 2 0 0",
        ):
            with self.subTest(line=line), self.assertRaises(FbuError):
                parse_scene(base + line)

    def test_accepts_coordinate_and_orbit_safety_boundaries(self):
        scene = parse_scene(
            "scene 1 1 8\n"
            "1 capsule -16384 16384 0.25 16384 -16384 0.25 0.25 0 0 0 0\n"
            "orbit 1 1 0 16384 0 0 0 0 0\n"
        )
        self.assertEqual(1, len(scene.orbits))


if __name__ == "__main__":
    unittest.main()
