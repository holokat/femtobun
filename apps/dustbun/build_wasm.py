#!/usr/bin/env python3
"""Build Dustbun's reviewed Femtobun module as a browser WebAssembly kernel."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


APP_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = APP_ROOT.parents[1]
DEFAULT_OUTPUT = APP_ROOT / "web"
MODULE_PATH = PROJECT_ROOT / "examples" / "checked_sum.fbu"
MAX_ITEMS = 1 << 22
INITIAL_MEMORY_BYTES = 128 << 10
MAX_MEMORY_BYTES = 64 << 20

sys.path.insert(0, str(PROJECT_ROOT))
sys.dont_write_bytecode = True

from femtobun.codec import content_hash, decode  # noqa: E402
from femtobun.lower import emit_c  # noqa: E402


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run(command: list[str]) -> None:
    completed = subprocess.run(
        command,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if completed.returncode:
        message = completed.stderr.strip() or completed.stdout.strip() or "build command failed"
        raise RuntimeError(message)


def clang_path() -> Path:
    override = os.environ.get("FBU_CLANG")
    if override:
        candidate = Path(override)
    else:
        found = shutil.which("clang")
        if found is None:
            raise RuntimeError("Clang is unavailable")
        candidate = Path(found)
    if not candidate.is_file():
        raise RuntimeError("Clang is unavailable")
    return candidate.resolve()


def wasm_linker_path() -> Path:
    override = os.environ.get("FBU_WASM_LLD")
    if override:
        candidate = Path(override)
        if candidate.is_file():
            return candidate.resolve()
        raise RuntimeError("FBU_WASM_LLD does not name a file")
    rustc = shutil.which("rustc")
    if rustc is None:
        raise RuntimeError("rustc is required to locate the bundled WebAssembly linker")
    completed = subprocess.run(
        [rustc, "--print", "sysroot"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if completed.returncode:
        raise RuntimeError("cannot locate the Rust toolchain")
    sysroot = Path(completed.stdout.strip())
    candidates = sorted(sysroot.glob("lib/rustlib/*/bin/rust-lld"))
    if len(candidates) != 1 or not candidates[0].is_file():
        raise RuntimeError("the Rust toolchain does not contain one rust-lld")
    return candidates[0].resolve()


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def build(output: Path) -> dict[str, object]:
    module_bytes = MODULE_PATH.read_bytes()
    module = decode(module_bytes)
    if module.schema != "femtobun.ir/3" or module.program_id != "checked_sum":
        raise RuntimeError("unexpected Dustbun module")
    if getattr(module.input, "maximum_items", None) != MAX_ITEMS:
        raise RuntimeError("unexpected Dustbun input bound")
    source = emit_c(module, symbol="fbu_kernel").encode("utf-8")
    with tempfile.TemporaryDirectory(prefix="dustbun-wasm-") as directory_name:
        directory = Path(directory_name)
        source_path = directory / "kernel.c"
        object_path = directory / "kernel.o"
        wasm_path = directory / "kernel.wasm"
        source_path.write_bytes(source)
        run(
            [
                str(clang_path()),
                "--target=wasm32",
                "-std=c11",
                "-O3",
                "-DNDEBUG",
                "-ffreestanding",
                "-nostdlib",
                "-fvisibility=hidden",
                "-c",
                str(source_path),
                "-o",
                str(object_path),
            ]
        )
        run(
            [
                str(wasm_linker_path()),
                "-flavor",
                "wasm",
                "--no-entry",
                "--export=fbu_kernel",
                "--export=__heap_base",
                "--export-memory",
                f"--initial-memory={INITIAL_MEMORY_BYTES}",
                f"--max-memory={MAX_MEMORY_BYTES}",
                "--strip-all",
                str(object_path),
                "-o",
                str(wasm_path),
            ]
        )
        wasm = wasm_path.read_bytes()
    metadata: dict[str, object] = {
        "schema": "dustbun.kernel/1",
        "engine": "Femtobun 0.4 WebAssembly",
        "program_id": module.program_id,
        "module_bytes": len(module_bytes),
        "module_sha256": content_hash(module_bytes),
        "source_bytes": len(source),
        "source_sha256": sha256(source),
        "wasm_bytes": len(wasm),
        "wasm_sha256": sha256(wasm),
        "max_items": MAX_ITEMS,
        "initial_memory_bytes": INITIAL_MEMORY_BYTES,
        "max_memory_bytes": MAX_MEMORY_BYTES,
        "result_slots": ["wrapping_sum", "overflow"],
    }
    atomic_write(output / "kernel.wasm", wasm)
    encoded_metadata = (json.dumps(metadata, indent=2, sort_keys=True) + "\n").encode("utf-8")
    atomic_write(output / "kernel-meta.json", encoded_metadata)
    return metadata


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build Dustbun's Femtobun WebAssembly kernel")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    return parser.parse_args()


def main() -> int:
    try:
        metadata = build(parse_args().output.resolve())
    except (OSError, RuntimeError) as error:
        print(json.dumps({"ok": False, "error": str(error)}), file=sys.stderr)
        return 2
    print(json.dumps({"ok": True, **metadata}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
