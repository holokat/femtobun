"""Optional native mesh compiler and CLI regression tests."""
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.environ.get("FBU_RUN_NATIVE_TESTS") == "1" and shutil.which("rustc"),
                     "requires opt-in native tests and rustc")
class MeshTests(unittest.TestCase):
    def test_mesh_codecs(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "suite"
            subprocess.run(["rustc", "--edition=2024", "--test", ROOT / "femtobun/mesh.rs",
                            "-o", binary], check=True)
            subprocess.run([binary], check=True)

    def test_cli_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, asset, copy = [Path(tmp) / name for name in ("in.fbg", "test.fbm", "out.fbg")]
            src.write_bytes(struct.pack("<4s5I9f3I", b"FBG1", 1, 3, 3, 3, 1, 0, 0, 0,
                                        1, 0, 0, 0, 1, 0, 0, 1, 2))
            for path, target, output in [(src, "zlib", asset), (asset, "unpack", copy)]:
                subprocess.run([ROOT / "fbu", "mesh", path, "--target", target,
                                "-o", output], capture_output=True, check=True)
            self.assertEqual(src.read_bytes(), copy.read_bytes())
