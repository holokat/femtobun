#!/usr/bin/env python3
"""Build and run Bunlog's reviewed CLF kernels inside the Femtobun sandbox."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from protocol import (
    MAX_INPUT_BYTES,
    checked_summary,
    comparison_passes,
    named_summary,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent
PAYLOAD_KEYS = {
    "mode",
    "len",
    "reps",
    "prefault_digest",
    "checksum",
    "elapsed_ns",
    "summary",
}

sys.path.insert(0, str(PROJECT_ROOT))
sys.dont_write_bytecode = True
from femtobun.codec import decode  # noqa: E402
from femtobun.lower import emit_c  # noqa: E402


def within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def native_environment() -> dict[str, str]:
    developer = Path(os.environ.get("DEVELOPER_DIR", ""))
    sdk = (
        developer
        / "Platforms"
        / "MacOSX.platform"
        / "Developer"
        / "SDKs"
        / "MacOSX.sdk"
    )
    if not sdk.is_dir():
        raise RuntimeError("macOS SDK unavailable")
    return {**os.environ, "SDKROOT": str(sdk)}


def command(
    args: list[str], *, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        args,
        cwd=cwd,
        env=native_environment(),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
        timeout=120,
    )
    if completed.returncode != 0:
        raise RuntimeError("native command failed")
    return completed


def compile_variants(run_dir: Path, names: tuple[str, ...]) -> dict[str, Path]:
    clang = shutil.which("clang")
    if clang is None:
        raise RuntimeError("Clang is unavailable")
    rustc = shutil.which("rustc") if "rust" in names else None
    if "rust" in names and rustc is None:
        raise RuntimeError("Rust is unavailable")
    generated = run_dir / "generated"
    objects = run_dir / "objects"
    binaries = run_dir / "bin"
    for directory in (generated, objects, binaries):
        directory.mkdir(parents=True, exist_ok=False)
    module = decode((PROJECT_ROOT / "examples" / "clf_summary.fbu").read_bytes())
    femtobun_source = generated / "femtobun_clf.c"
    femtobun_source.write_text(emit_c(module, symbol="bench_kernel"), encoding="utf-8")
    sources: dict[str, Path] = {
        "femtobun": femtobun_source,
        "c": PROJECT_ROOT / "bench" / "clf" / "c" / "kernel.c",
    }
    driver = PROJECT_ROOT / "bench" / "clf" / "driver.c"
    driver_object = objects / "driver.o"
    command(
        [
            clang,
            "-std=c11",
            "-O3",
            "-DNDEBUG",
            "-fno-lto",
            "-c",
            str(driver),
            "-o",
            str(driver_object),
        ]
    )
    outputs: dict[str, Path] = {}
    for name in names:
        if name == "rust":
            continue
        source = sources[name]
        object_file = objects / f"{name}.o"
        executable = binaries / name
        command(
            [
                clang,
                "-std=c11",
                "-O3",
                "-DNDEBUG",
                "-fno-lto",
                "-c",
                str(source),
                "-o",
                str(object_file),
            ]
        )
        command(
            [
                clang,
                "-O3",
                "-fno-lto",
                str(driver_object),
                str(object_file),
                "-Wl,-dead_strip",
                "-o",
                str(executable),
            ]
        )
        outputs[name] = executable
    if "rust" in names:
        assert rustc is not None
        rust_object = objects / "rust.o"
        command(
            [
                rustc,
                "--edition=2021",
                "--crate-type=lib",
                "--emit=obj",
                "-C",
                "opt-level=3",
                "-C",
                "overflow-checks=off",
                "-C",
                "panic=abort",
                "-C",
                "codegen-units=1",
                "-C",
                "lto=off",
                str(PROJECT_ROOT / "bench" / "clf" / "rust" / "kernel.rs"),
                "-o",
                str(rust_object),
            ]
        )
        rust_executable = binaries / "rust"
        command(
            [
                clang,
                "-O3",
                "-fno-lto",
                str(driver_object),
                str(rust_object),
                "-Wl,-dead_strip",
                "-o",
                str(rust_executable),
            ]
        )
        outputs["rust"] = rust_executable
    return outputs


def run_variant(executable: Path, upload: Path, passes: int) -> tuple[list[int], int]:
    completed = command([str(executable), "memory", str(upload), str(passes)])
    lines = [line for line in completed.stdout.splitlines() if line.strip()]
    if len(lines) != 1:
        raise RuntimeError("unexpected native output")
    payload = json.loads(lines[0])
    if not isinstance(payload, dict) or set(payload) != PAYLOAD_KEYS:
        raise RuntimeError("unexpected native payload")
    if payload.get("mode") != "memory" or payload.get("reps") != passes:
        raise RuntimeError("unexpected native mode")
    if payload.get("len") != upload.stat().st_size:
        raise RuntimeError("unexpected native length")
    elapsed = payload.get("elapsed_ns")
    if isinstance(elapsed, bool) or not isinstance(elapsed, int) or elapsed <= 0:
        raise RuntimeError("invalid timing")
    return checked_summary(payload.get("summary")), elapsed


def sandbox_work_root() -> Path:
    raw_root = os.environ.get("FBU_SANDBOX_WORK_DIR")
    if os.environ.get("FBU_SANDBOX_ACTIVE") != "1" or raw_root is None:
        raise RuntimeError("runner requires sandbox/run")
    runtime_root = Path(raw_root).resolve()
    if Path.home().resolve() != runtime_root / "home":
        raise RuntimeError("sandbox work root mismatch")
    return runtime_root


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--mode", choices=("femtobun", "compare"), required=True)
    args = parser.parse_args()
    try:
        runtime_root = sandbox_work_root()
    except RuntimeError:
        print(json.dumps({"ok": False, "error": "sandbox_required"}, separators=(",", ":")))
        return 2
    upload = args.input.resolve()
    run_dir = args.run_dir.resolve()
    if not within(upload, runtime_root) or not within(run_dir, runtime_root):
        raise SystemExit(2)
    if not upload.is_file() or upload.stat().st_size > MAX_INPUT_BYTES:
        raise SystemExit(2)
    try:
        names = ("femtobun", "c", "rust") if args.mode == "compare" else ("femtobun",)
        variants = compile_variants(run_dir, names)
        input_bytes = upload.stat().st_size
        passes = comparison_passes(args.mode, input_bytes)
        results = {name: run_variant(variants[name], upload, passes) for name in names}
        baseline = results["femtobun"][0]
        if any(summary != baseline for summary, _elapsed in results.values()):
            raise RuntimeError("engine summaries disagree")
        engines = [
            {"engine": name, "elapsed_ns_total": results[name][1]}
            for name in names
        ]
        print(
            json.dumps(
                {
                    "ok": True,
                    "mode": args.mode,
                    "input_bytes": input_bytes,
                    "passes": passes,
                    "summary": named_summary(baseline),
                    "engines": engines,
                },
                separators=(",", ":"),
            )
        )
        return 0
    except (OSError, RuntimeError, json.JSONDecodeError, subprocess.TimeoutExpired):
        print(json.dumps({"ok": False, "error": "analysis_failed"}, separators=(",", ":")))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
