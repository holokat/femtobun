#!/usr/bin/env python3
"""Build and benchmark Femtobun against several disclosed controls."""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import random
import re
import shutil
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Sequence


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_WORK = ROOT / ".bench-work"

sys.path.insert(0, str(ROOT))
from femtobun.codec import decode  # noqa: E402
from femtobun.lower import closed_form, emit_c  # noqa: E402


@dataclass
class CommandResult:
    command: List[str]
    stdout: str
    stderr: str
    elapsed_ns: int
    returncode: int


@dataclass
class Variant:
    key: str
    label: str
    command: List[str]
    source: Path
    artifact: Path
    canonical_source: Path | None = None
    generated_source: Path | None = None


def run(
    command: Sequence[str | Path],
    *,
    env: Dict[str, str],
    timeout: float = 120.0,
    check: bool = True,
) -> CommandResult:
    normalized = [str(item) for item in command]
    started = time.perf_counter_ns()
    completed = subprocess.run(
        normalized,
        env=env,
        text=True,
        capture_output=True,
        timeout=timeout,
    )
    elapsed = time.perf_counter_ns() - started
    if check and completed.returncode != 0:
        raise RuntimeError(
            f"command failed ({completed.returncode}): {normalized!r}\n"
            f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        )
    return CommandResult(normalized, completed.stdout, completed.stderr, elapsed, completed.returncode)


def tool(env: Dict[str, str], name: str) -> str:
    candidate = (
        Path(env["DEVELOPER_DIR"])
        / "Toolchains"
        / "XcodeDefault.xctoolchain"
        / "usr"
        / "bin"
        / name
    )
    if not candidate.exists():
        raise RuntimeError(f"Xcode tool not found: {candidate}")
    return str(candidate)


def macos_sdk(developer_dir: Path) -> Path:
    sdk = developer_dir / "Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk"
    if not sdk.exists():
        raise RuntimeError(f"macOS SDK not found: {sdk}")
    return sdk.resolve()


def developer_directory(override: Path | None) -> Path:
    if override is not None:
        return override.expanduser().resolve()
    configured = os.environ.get("DEVELOPER_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    completed = subprocess.run(
        ["/usr/bin/xcode-select", "-p"],
        text=True,
        capture_output=True,
        check=True,
        timeout=5,
    )
    return Path(completed.stdout.strip()).resolve()


def version(command: Sequence[str], env: Dict[str, str]) -> str:
    result = run(command, env=env, check=False)
    text = result.stdout.strip() or result.stderr.strip()
    return text.splitlines()[0] if text else "unavailable"


def parse_payload(result: CommandResult) -> Dict[str, Any]:
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    if not lines:
        raise RuntimeError(f"benchmark produced no JSON: {result.command!r}")
    payload = json.loads(lines[-1])
    if not isinstance(payload, dict):
        raise RuntimeError("benchmark payload is not an object")
    return payload


def percentile(values: List[float], fraction: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = fraction * (len(ordered) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def summarize(values: List[float]) -> Dict[str, float]:
    median = statistics.median(values)
    deviations = [abs(value - median) for value in values]
    return {
        "median": median,
        "mad": statistics.median(deviations),
        "p05": percentile(values, 0.05),
        "p95": percentile(values, 0.95),
        "min": min(values),
        "max": max(values),
    }


def compile_object(
    compiler: str,
    source: Path,
    output: Path,
    env: Dict[str, str],
) -> CommandResult:
    return run(
        [compiler, "-std=c11", "-O3", "-DNDEBUG", "-c", source, "-o", output],
        env=env,
    )


def link_c(compiler: str, driver: Path, kernel: Path, output: Path, env: Dict[str, str]) -> CommandResult:
    return run([compiler, "-O3", driver, kernel, "-o", output], env=env)


def build_variants(
    run_dir: Path,
    env: Dict[str, str],
    developer_dir: Path,
) -> tuple[List[Variant], Dict[str, Any]]:
    clang = tool(env, "clang")
    swiftc = tool(env, "swiftc")
    rustc = shutil.which("rustc")
    python = str(Path(sys.executable).resolve())
    if rustc is None:
        raise RuntimeError("rustc is required for the declared comparison")

    generated_dir = run_dir / "generated"
    objects_dir = run_dir / "objects"
    binaries_dir = run_dir / "bin"
    for directory in (generated_dir, objects_dir, binaries_dir):
        directory.mkdir(parents=True, exist_ok=False)

    build: Dict[str, Any] = {"commands": [], "timings_ms": {}}
    driver_source = ROOT / "bench" / "c" / "driver.c"
    driver_object = objects_dir / "driver.o"
    result = compile_object(clang, driver_source, driver_object, env)
    build["commands"].append(result.command)
    build["timings_ms"]["shared_c_driver_object"] = result.elapsed_ns / 1e6

    module_path = ROOT / "examples" / "sum_even_squares.fbu"
    module = decode(module_path.read_bytes())
    started = time.perf_counter_ns()
    specialized_text = emit_c(module, specialize=True, symbol="bench_kernel")
    build["timings_ms"]["femtobun_frontend_specialized"] = (time.perf_counter_ns() - started) / 1e6
    started = time.perf_counter_ns()
    generic_text = emit_c(module, specialize=False, symbol="bench_kernel")
    build["timings_ms"]["femtobun_frontend_generic"] = (time.perf_counter_ns() - started) / 1e6
    specialized_source = generated_dir / "femtobun_specialized.c"
    generic_source = generated_dir / "femtobun_generic.c"
    specialized_source.write_text(specialized_text, encoding="utf-8")
    generic_source.write_text(generic_text, encoding="utf-8")

    native_specs = [
        ("femtobun", "Femtobun specialized", specialized_source, module_path, specialized_source),
        ("femtobun_generic", "Femtobun rule disabled", generic_source, module_path, generic_source),
        ("c_loop", "C loop", ROOT / "bench" / "c" / "loop.c", None, None),
        ("c_formula", "C formula oracle", ROOT / "bench" / "c" / "formula.c", None, None),
    ]
    variants: List[Variant] = []
    for key, label, source, canonical, generated in native_specs:
        kernel_object = objects_dir / f"{key}.o"
        executable = binaries_dir / key
        compiled = compile_object(clang, source, kernel_object, env)
        linked = link_c(clang, driver_object, kernel_object, executable, env)
        build["commands"].extend([compiled.command, linked.command])
        build["timings_ms"][f"{key}_object"] = compiled.elapsed_ns / 1e6
        build["timings_ms"][f"{key}_link"] = linked.elapsed_ns / 1e6
        variants.append(
            Variant(key, label, [str(executable)], source, executable, canonical, generated)
        )

    rust_source = ROOT / "bench" / "rust" / "main.rs"
    rust_executable = binaries_dir / "rust_loop"
    rust_build = run(
        [
            rustc,
            "-C",
            "opt-level=3",
            "-C",
            "overflow-checks=off",
            "-C",
            "panic=abort",
            "-C",
            "codegen-units=1",
            "-C",
            "strip=symbols",
            "-C",
            f"linker={clang}",
            rust_source,
            "-o",
            rust_executable,
        ],
        env=env,
    )
    build["commands"].append(rust_build.command)
    build["timings_ms"]["rust_build"] = rust_build.elapsed_ns / 1e6
    variants.append(Variant("rust_loop", "Rust loop", [str(rust_executable)], rust_source, rust_executable))

    swift_source = ROOT / "bench" / "swift" / "main.swift"
    swift_executable = binaries_dir / "swift_loop"
    swift_build = run([swiftc, "-Ounchecked", swift_source, "-o", swift_executable], env=env)
    build["commands"].append(swift_build.command)
    build["timings_ms"]["swift_build"] = swift_build.elapsed_ns / 1e6
    variants.append(Variant("swift_loop", "Swift loop", [str(swift_executable)], swift_source, swift_executable))

    python_source = ROOT / "bench" / "python" / "main.py"
    variants.append(
        Variant("python_loop", "Python loop", [python, str(python_source)], python_source, Path(python))
    )
    build["toolchain"] = {
        "developer_dir": str(developer_dir),
        "clang": version([clang, "--version"], env),
        "swift": version([swiftc, "--version"], env),
        "rust": version([rustc, "--version"], env),
        "python": version([python, "--version"], env),
    }
    return variants, build


def execute_variant(
    variant: Variant,
    n: int,
    reps: int,
    env: Dict[str, str],
    *,
    timeout: float = 90.0,
) -> tuple[Dict[str, Any], CommandResult]:
    result = run([*variant.command, str(n), str(reps)], env=env, timeout=timeout)
    return parse_payload(result), result


def calibrate(variant: Variant, n: int, env: Dict[str, str], target_ns: int) -> int:
    reps = 1
    for _ in range(8):
        payload, _ = execute_variant(variant, n, reps, env)
        elapsed = max(1, int(payload["elapsed_ns"]))
        if elapsed >= target_ns:
            return reps
        factor = max(2, min(1000, math.ceil(target_ns / elapsed)))
        reps = min(100_000_000, reps * factor)
    return reps


def peak_rss(variant: Variant, n: int, reps: int, env: Dict[str, str]) -> int | None:
    result = run(
        ["/usr/bin/time", "-l", *variant.command, str(n), str(reps)],
        env=env,
        timeout=90.0,
        check=False,
    )
    match = re.search(r"^\s*(\d+)\s+maximum resident set size\s*$", result.stderr, re.MULTILINE)
    return int(match.group(1)) if match else None


def artifact_record(variant: Variant) -> Dict[str, Any]:
    record: Dict[str, Any] = {
        "authored_source": str(variant.source),
        "authored_source_bytes": variant.source.stat().st_size,
        "artifact": str(variant.artifact),
        "artifact_bytes": variant.artifact.stat().st_size,
    }
    if variant.canonical_source is not None:
        record["canonical_source"] = str(variant.canonical_source)
        record["canonical_source_bytes"] = variant.canonical_source.stat().st_size
    if variant.generated_source is not None:
        record["generated_backend_source"] = str(variant.generated_source)
        record["generated_backend_source_bytes"] = variant.generated_source.stat().st_size
    return record


def host_record(env: Dict[str, str]) -> Dict[str, Any]:
    def output(command: Sequence[str]) -> str:
        return run(command, env=env, check=False).stdout.strip()

    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "macos": output(["sw_vers"]),
        "hardware_model": output(["sysctl", "-n", "hw.model"]),
        "cpu": output(["sysctl", "-n", "machdep.cpu.brand_string"]),
        "logical_cpus": output(["sysctl", "-n", "hw.ncpu"]),
        "memory_bytes": output(["sysctl", "-n", "hw.memsize"]),
    }


def sanitize_public_paths(
    value: Any,
    run_dir: Path,
    developer_dir: Path | None = None,
) -> Any:
    """Replace local path prefixes while preserving all measured values."""

    if isinstance(value, dict):
        return {
            key: sanitize_public_paths(item, run_dir, developer_dir)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [sanitize_public_paths(item, run_dir, developer_dir) for item in value]
    if not isinstance(value, str):
        return value
    rustc = shutil.which("rustc")
    substitutions = [
        (str(run_dir.resolve()), "$RUN_DIR"),
        (str(ROOT.resolve()), "$REPO"),
        (str(Path(sys.executable).resolve()), "$PYTHON"),
        (str(Path.home().resolve()), "$HOME"),
    ]
    if rustc:
        substitutions.insert(3, (str(Path(rustc)), "$RUSTC"))
    if developer_dir:
        substitutions.insert(-1, (str(developer_dir.resolve()), "$DEVELOPER_DIR"))
    for local_path, placeholder in substitutions:
        value = value.replace(local_path, placeholder)
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, default=DEFAULT_WORK)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--developer-dir", type=Path)
    parser.add_argument("--n", type=int, default=2_000_000)
    parser.add_argument("--trials", type=int, default=31)
    parser.add_argument("--target-ms", type=float, default=75.0)
    parser.add_argument("--seed", type=int, default=6411)
    args = parser.parse_args()
    if not 0 < args.n <= 4_294_967_280 or args.trials < 5 or args.target_ms <= 0:
        parser.error("invalid benchmark parameters")
    if sys.platform != "darwin":
        parser.error("the full C, Rust, Swift, and Python benchmark requires macOS")
    try:
        selected_developer_dir = developer_directory(args.developer_dir)
    except (OSError, subprocess.SubprocessError) as error:
        parser.error(f"cannot discover the Xcode developer directory: {error}")
    if not selected_developer_dir.exists():
        parser.error(f"Xcode developer directory not found: {selected_developer_dir}")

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
    }
    try:
        env["SDKROOT"] = str(macos_sdk(selected_developer_dir))
    except RuntimeError as error:
        parser.error(str(error))
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    work_root = args.work_dir.expanduser().resolve()
    run_dir = work_root / f"run-{stamp}-{os.getpid()}"
    run_dir.mkdir(parents=True, exist_ok=False)
    variants, build = build_variants(run_dir, env, selected_developer_dir)

    expected = closed_form(args.n, 0)
    correctness: Dict[str, Any] = {}
    for variant in variants:
        checked_values = {}
        for value in [0, 1, 2, 3, 10, 1000, args.n]:
            payload, _ = execute_variant(variant, value, 1, env)
            wanted = closed_form(value, 0)
            got = int(payload["kernel_result"])
            if got != wanted:
                raise RuntimeError(f"{variant.key} returned {got} for {value}, expected {wanted}")
            checked_values[str(value)] = got
        correctness[variant.key] = checked_values

    target_ns = int(args.target_ms * 1e6)
    repetitions = {variant.key: calibrate(variant, args.n, env, target_ns) for variant in variants}
    raw: Dict[str, List[Dict[str, Any]]] = {variant.key: [] for variant in variants}
    rng = random.Random(args.seed)
    for trial in range(args.trials):
        order = list(variants)
        rng.shuffle(order)
        for variant in order:
            payload, command_result = execute_variant(
                variant,
                args.n,
                repetitions[variant.key],
                env,
            )
            raw[variant.key].append(
                {
                    "trial": trial,
                    "elapsed_ns": int(payload["elapsed_ns"]),
                    "external_elapsed_ns": command_result.elapsed_ns,
                    "reps": int(payload["reps"]),
                    "checksum": int(payload["checksum"]),
                }
            )

    summary: Dict[str, Any] = {}
    for variant in variants:
        samples = raw[variant.key]
        per_call = [sample["elapsed_ns"] / sample["reps"] for sample in samples]
        external_per_call = [sample["external_elapsed_ns"] / sample["reps"] for sample in samples]
        summary[variant.key] = {
            "label": variant.label,
            "reps_per_trial": repetitions[variant.key],
            "internal_ns_per_call": summarize(per_call),
            "external_ns_per_call": summarize(external_per_call),
            "peak_rss_bytes": peak_rss(variant, args.n, repetitions[variant.key], env),
            "artifacts": artifact_record(variant),
        }

    c_median = summary["c_loop"]["internal_ns_per_call"]["median"]
    for item in summary.values():
        item["speedup_vs_c_loop"] = c_median / item["internal_ns_per_call"]["median"]

    result = {
        "schema": "femtobun.benchmark/0",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "warning": "Local exploratory result. CPU cores were not pinned; inspect the host record before comparison.",
        "workload": {
            "name": "sum squares of even unsigned integers below dynamic n",
            "n": args.n,
            "expected_result": expected,
            "integer_semantics": "u64 wrapping sum, input max 2^32",
            "trials": args.trials,
            "target_trial_ms": args.target_ms,
            "seed": args.seed,
        },
        "host": host_record(env),
        "build": build,
        "correctness": correctness,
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
