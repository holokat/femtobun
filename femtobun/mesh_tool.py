"""Optional native compiler for indexed meshes."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from .model import FbuError


def process_mesh(source: Path, target: str, write_output):
    compiler = shutil.which("rustc")
    if not compiler:
        raise FbuError("E_MESH_TOOL", "fbu mesh requires rustc with Rust 2024 support")
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / "fbu_mesh"
        staging = Path(tmp) / "staging"
        entry = Path(__file__).with_name("mesh_cli.rs")
        result = subprocess.run([compiler, "--edition=2024", "-O", entry, "-o", binary],
                                capture_output=True, text=True)
        if result.returncode:
            raise FbuError("E_MESH_TOOL", result.stderr.strip())
        result = subprocess.run([binary, target, source, staging], capture_output=True, text=True)
        if result.returncode:
            raise FbuError("E_MESH", result.stderr.strip() or "native mesh compiler failed")
        report = json.loads(result.stdout)
        if target != "analyze":
            write_output(staging.read_bytes())
        return dict(report, target=target)
