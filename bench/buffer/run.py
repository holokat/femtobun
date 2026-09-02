#!/usr/bin/env python3
"""Build and benchmark the runtime-buffer pipeline against C and Rust."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import re
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Sequence


ROOT = Path(__file__).resolve().parents[2]
BUFFER_ROOT = Path(__file__).resolve().parent
DEFAULT_WORK = ROOT / ".bench-work" / "buffer"
MAX_BENCH_ITEMS = 4_194_304 - 15
PAYLOAD_KEYS = {
    "len",
    "reps",
    "seed",
    "input_digest",
    "even_count",
    "kernel_result",
    "checksum",
    "elapsed_ns",
}

sys.path.insert(0, str(ROOT))
from bench.run import (  # noqa: E402
    CommandResult,
    developer_directory,
    host_record,
    macos_sdk,
    run,
    sanitize_public_paths,
    summarize,
    tool,
    version,
)
from bench.buffer.oracle import reference_payload  # noqa: E402
from femtobun.codec import decode  # noqa: E402
from femtobun.lower import emit_c  # noqa: E402


@dataclass(frozen=True)
class Variant:
    key: str
    label: str
    command: List[str]
    source: Path
    object_file: Path
    executable: Path
    canonical_source: Path | None = None
    generated_source: Path | None = None


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(128 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def compile_c(compiler: str, source: Path, output: Path, env: Dict[str, str]) -> CommandResult:
    return run(
        [compiler, "-std=c11", "-O3", "-DNDEBUG", "-fno-lto", "-c", source, "-o", output],
        env=env,
    )


def link(compiler: str, driver: Path, kernel: Path, output: Path, env: Dict[str, str]) -> CommandResult:
    return run(
        [compiler, "-O3", "-fno-lto", driver, kernel, "-Wl,-dead_strip", "-o", output],
        env=env,
    )


def build_variants(
    run_dir: Path,
    env: Dict[str, str],
    developer_dir: Path,
) -> tuple[List[Variant], Dict[str, Any]]:
    clang = tool(env, "clang")
    rustc = shutil.which("rustc")
    if rustc is None:
        raise RuntimeError("rustc is required for the buffer comparison")

    generated_dir = run_dir / "generated"
    object_dir = run_dir / "objects"
    binary_dir = run_dir / "bin"
    evidence_dir = run_dir / "evidence"
    for directory in (generated_dir, object_dir, binary_dir, evidence_dir):
        directory.mkdir(parents=True, exist_ok=False)

    build: Dict[str, Any] = {"commands": [], "timings_ms": {}}
    driver_source = BUFFER_ROOT / "driver.c"
    driver_object = object_dir / "driver.o"
    compiled_driver = compile_c(clang, driver_source, driver_object, env)
    build["commands"].append(compiled_driver.command)
    build["timings_ms"]["shared_driver_object"] = compiled_driver.elapsed_ns / 1e6

    module_path = ROOT / "examples" / "sum_even_buffer_squares.fbu"
    module = decode(module_path.read_bytes())
    generated_source = generated_dir / "femtobun_buffer.c"
    started = time.perf_counter_ns()
    generated_source.write_text(
        emit_c(module, symbol="bench_kernel"),
        encoding="utf-8",
    )
    build["timings_ms"]["femtobun_frontend"] = (time.perf_counter_ns() - started) / 1e6

    variants: List[Variant] = []
    for key, label, source, canonical in (
        ("femtobun", "Femtobun buffer", generated_source, module_path),
        ("c", "C buffer", BUFFER_ROOT / "c" / "kernel.c", None),
    ):
        object_file = object_dir / f"{key}.o"
        executable = binary_dir / key
        compiled = compile_c(clang, source, object_file, env)
        linked = link(clang, driver_object, object_file, executable, env)
        build["commands"].extend([compiled.command, linked.command])
        build["timings_ms"][f"{key}_object"] = compiled.elapsed_ns / 1e6
        build["timings_ms"][f"{key}_link"] = linked.elapsed_ns / 1e6
        variants.append(
            Variant(
                key,
                label,
                [str(executable)],
                source,
                object_file,
                executable,
                canonical,
                generated_source if key == "femtobun" else None,
            )
        )

    rust_source = BUFFER_ROOT / "rust" / "kernel.rs"
    rust_object = object_dir / "rust.o"
    rust_executable = binary_dir / "rust"
    rust_build = run(
        [
            rustc,
            "--edition=2021",
            "--crate-type=lib",
            "--emit=obj",
            "-C",
            "opt-level=3",
            "-C",
            "panic=abort",
            "-C",
            "codegen-units=1",
            rust_source,
            "-o",
            rust_object,
        ],
        env=env,
    )
    rust_link = link(clang, driver_object, rust_object, rust_executable, env)
    build["commands"].extend([rust_build.command, rust_link.command])
    build["timings_ms"]["rust_object"] = rust_build.elapsed_ns / 1e6
    build["timings_ms"]["rust_link"] = rust_link.elapsed_ns / 1e6
    variants.append(
        Variant(
            "rust",
            "Rust buffer",
            [str(rust_executable)],
            rust_source,
            rust_object,
            rust_executable,
        )
    )

    build["toolchain"] = {
        "developer_dir": str(developer_dir),
        "clang": version([clang, "--version"], env),
        "rust": version([rustc, "--version"], env),
        "python": version([sys.executable, "--version"], env),
    }
    build["shared_driver"] = file_record(driver_source)
    return variants, build


def parse_payload(result: CommandResult, length: int, reps: int, seed: int) -> Dict[str, int]:
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    if len(lines) != 1:
        raise RuntimeError(f"benchmark must print exactly one JSON line: {result.command!r}")
    payload = json.loads(lines[0])
    if not isinstance(payload, dict) or set(payload) != PAYLOAD_KEYS:
        raise RuntimeError(f"benchmark payload has unexpected fields: {payload!r}")
    for key, value in payload.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise RuntimeError(f"benchmark field {key} must be a nonnegative integer")
    if payload["len"] != length or payload["reps"] != reps or payload["seed"] != seed:
        raise RuntimeError("benchmark payload did not echo its requested inputs")
    return payload


def execute(
    variant: Variant,
    length: int,
    reps: int,
    seed: int,
    env: Dict[str, str],
) -> tuple[Dict[str, int], CommandResult]:
    result = run([*variant.command, str(length), str(reps), str(seed)], env=env, timeout=120)
    return parse_payload(result, length, reps, seed), result


def comparable_payload(payload: Dict[str, int]) -> Dict[str, int]:
    return {key: value for key, value in payload.items() if key != "elapsed_ns"}


def calibrate(
    baseline: Variant,
    length: int,
    seed: int,
    env: Dict[str, str],
    target_ns: int,
) -> int:
    reps = 1
    for _ in range(8):
        payload, _ = execute(baseline, length, reps, seed, env)
        elapsed = max(1, payload["elapsed_ns"])
        if elapsed >= target_ns:
            return reps
        factor = max(2, min(128, math.ceil(target_ns / elapsed)))
        reps = min(1_000_000, reps * factor)
    return reps


def file_record(path: Path) -> Dict[str, Any]:
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": sha256(path)}


def artifact_record(variant: Variant) -> Dict[str, Any]:
    result = {
        "authored_source": file_record(variant.source),
        "kernel_object": file_record(variant.object_file),
        "executable": file_record(variant.executable),
    }
    if variant.canonical_source is not None:
        result["canonical_source"] = file_record(variant.canonical_source)
    if variant.generated_source is not None:
        result["generated_backend_source"] = file_record(variant.generated_source)
    return result


def inspect_object(variant: Variant, env: Dict[str, str]) -> Dict[str, Any]:
    otool = tool(env, "otool")
    size_tool = tool(env, "size")
    disassembly = run([otool, "-tvV", variant.object_file], env=env)
    sections = run([size_tool, "-m", variant.object_file], env=env)
    return {"disassembly": disassembly.stdout, "sections": sections.stdout}


def peak_rss_samples(
    variant: Variant,
    length: int,
    seed: int,
    runs: int,
    env: Dict[str, str],
) -> List[int]:
    samples = []
    for _ in range(runs):
        result = run(
            ["/usr/bin/time", "-l", *variant.command, str(length), "1", str(seed)],
            env=env,
            timeout=120,
            check=False,
        )
        if result.returncode != 0 or not result.stdout.strip():
            raise RuntimeError(
                f"RSS run failed for {variant.key} with exit {result.returncode}: {result.stderr}"
            )
        payload = parse_payload(result, length, 1, seed)
        if payload["elapsed_ns"] < 0:  # pragma: no cover, validated above
            raise RuntimeError("invalid RSS payload")
        match = re.search(
            r"^\s*(\d+)\s+maximum resident set size\s*$",
            result.stderr,
            re.MULTILINE,
        )
        if match is None:
            raise RuntimeError(f"cannot parse peak RSS for {variant.key}")
        samples.append(int(match.group(1)))
    return samples


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, default=DEFAULT_WORK)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--developer-dir", type=Path)
    parser.add_argument("--n", type=int, default=2_000_000)
    parser.add_argument("--trials", type=int, default=31)
    parser.add_argument("--target-ms", type=float, default=75.0)
    parser.add_argument("--data-seed", type=int, default=0xF00DBA5E)
    parser.add_argument("--order-seed", type=int, default=0xB00F)
    parser.add_argument("--rss-runs", type=int, default=5)
    args = parser.parse_args()
    if not 0 < args.n <= MAX_BENCH_ITEMS:
        parser.error(f"n must be between 1 and {MAX_BENCH_ITEMS}")
    if args.trials < 5 or args.target_ms <= 0 or args.rss_runs < 1:
        parser.error("trials must be at least 5, target-ms positive, and rss-runs positive")
    for name in ("data_seed", "order_seed"):
        value = getattr(args, name)
        if isinstance(value, bool) or not 0 <= value <= (1 << 64) - 1:
            parser.error(f"{name.replace('_', '-')} must be a u64 integer")
    if sys.platform != "darwin":
        parser.error("the buffer benchmark currently requires macOS")

    try:
        selected_developer_dir = developer_directory(args.developer_dir)
    except (OSError, RuntimeError) as error:
        parser.error(f"cannot discover the Xcode developer directory: {error}")
    env = {
        "DEVELOPER_DIR": str(selected_developer_dir),
        "HOME": os.environ.get("HOME", ""),
        "LANG": "C",
        "LC_ALL": "C",
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "CARGO_HOME": os.environ.get("CARGO_HOME", ""),
        "CLANG_MODULE_CACHE_PATH": os.environ.get("CLANG_MODULE_CACHE_PATH", ""),
        "RUSTUP_HOME": os.environ.get("RUSTUP_HOME", ""),
        "SWIFT_MODULE_CACHE_PATH": os.environ.get("SWIFT_MODULE_CACHE_PATH", ""),
        "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
        "SDKROOT": str(macos_sdk(selected_developer_dir)),
    }

    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    work_root = args.work_dir.expanduser().resolve()
    run_dir = work_root / f"run-{stamp}-{os.getpid()}"
    run_dir.mkdir(parents=True, exist_ok=False)
    variants, build = build_variants(run_dir, env, selected_developer_dir)
    build["runner"] = file_record(Path(__file__).resolve())
    build["python_oracle"] = file_record(BUFFER_ROOT / "oracle.py")

    correctness: Dict[str, Any] = {"python_oracle": {}}
    for length in (0, 1, 2, 3, 7, 8, 15, 16, 17, 31, 32, 33, 1000):
        expected = reference_payload(length, 1, args.data_seed)
        correctness["python_oracle"][str(length)] = expected
        for variant in variants:
            payload, _ = execute(variant, length, 1, args.data_seed, env)
            comparable = comparable_payload(payload)
            if comparable != expected:
                raise RuntimeError(
                    f"{variant.key} disagreed with the Python oracle at length {length}"
                )
            correctness.setdefault(variant.key, {})[str(length)] = payload["kernel_result"]

    baseline = next(variant for variant in variants if variant.key == "c")
    reps = calibrate(
        baseline,
        args.n,
        args.data_seed,
        env,
        int(args.target_ms * 1e6),
    )
    expected_timed = reference_payload(args.n, reps, args.data_seed)
    baseline_payload, _ = execute(baseline, args.n, reps, args.data_seed, env)
    if comparable_payload(baseline_payload) != expected_timed:
        raise RuntimeError("C baseline disagreed with the Python oracle after calibration")

    raw: Dict[str, List[Dict[str, int]]] = {variant.key: [] for variant in variants}
    rng = random.Random(args.order_seed)
    for trial in range(args.trials):
        order = list(variants)
        rng.shuffle(order)
        for variant in order:
            payload, process = execute(variant, args.n, reps, args.data_seed, env)
            if comparable_payload(payload) != expected_timed:
                raise RuntimeError(f"{variant.key} produced a mismatched timed payload")
            raw[variant.key].append(
                {
                    "trial": trial,
                    "elapsed_ns": payload["elapsed_ns"],
                    "process_elapsed_ns": process.elapsed_ns,
                    "checksum": payload["checksum"],
                }
            )

    summary: Dict[str, Any] = {}
    for variant in variants:
        per_call = [sample["elapsed_ns"] / reps for sample in raw[variant.key]]
        process_times = [sample["process_elapsed_ns"] for sample in raw[variant.key]]
        timing = summarize(per_call)
        median = timing["median"]
        rss = peak_rss_samples(
            variant,
            args.n,
            args.data_seed,
            args.rss_runs,
            env,
        )
        summary[variant.key] = {
            "label": variant.label,
            "reps_per_trial": reps,
            "internal_ns_per_call": timing,
            "process_elapsed_ns": summarize(process_times),
            "median_ns_per_element": median / args.n,
            "median_elements_per_second": args.n * 1e9 / median,
            "median_logical_bytes_per_second": args.n * 8e9 / median,
            "peak_rss_bytes": {"samples": rss, "summary": summarize(rss)},
            "artifacts": artifact_record(variant),
            "inspection": inspect_object(variant, env),
        }

    c_median = summary["c"]["internal_ns_per_call"]["median"]
    for item in summary.values():
        item["speedup_vs_c"] = c_median / item["internal_ns_per_call"]["median"]

    result = {
        "schema": "femtobun.buffer-benchmark/0",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "warning": (
            "One allocation-free buffer reduction on one host and dataset. "
            "Logical bytes per second is not measured memory bandwidth."
        ),
        "workload": {
            "name": "sum wrapping squares of even values in a runtime u64 buffer",
            "n": args.n,
            "input_bytes": args.n * 8,
            "kernel_max_items": 4_194_304,
            "benchmark_max_items": MAX_BENCH_ITEMS,
            "trials": args.trials,
            "target_trial_ms": args.target_ms,
            "data_generator": "splitmix64.v1",
            "data_seed": args.data_seed,
            "trial_order_seed": args.order_seed,
            "integer_semantics": "u64 wrapping multiplication, addition, and checksum",
            "timed_scope": "kernel calls, result checks, checksum mixing, and loop control",
            "correctness_oracle": "independent Python reproduction of SplitMix64, all 16 views, and the timed checksum",
        },
        "host": host_record(env),
        "build": build,
        "correctness": correctness,
        "timed_reference": expected_timed,
        "summary": summary,
        "raw_samples": raw,
        "run_directory": str(run_dir),
    }
    result = sanitize_public_paths(result, run_dir, selected_developer_dir)
    output = args.output or (run_dir / "results.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "output": str(output), "run_directory": str(run_dir)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
