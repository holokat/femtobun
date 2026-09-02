#!/usr/bin/env python3
"""Build, verify, and measure the real-data CLF summary workload."""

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
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
CLF_ROOT = Path(__file__).resolve().parent
DEFAULT_COMPRESSED = ROOT / ".sandbox-work" / "datasets" / "NASA_access_log_Jul95.gz"
DEFAULT_DATA = ROOT / ".sandbox-work" / "nasa-log" / "NASA_access_log_Jul95"
MODULE_PATH = ROOT / "examples" / "clf_summary.fbu"
MODULE_SOURCE_PATH = ROOT / "examples" / "clf_summary.json"

COMPRESSED_BYTES = 20_676_672
COMPRESSED_SHA256 = "199109ed0f273e095da6ccd5fc9dc4cd8bb58daa06d62135e62090fea9d27488"
RAW_BYTES = 205_242_368
RAW_SHA256 = "96551161b5bdcaacbc3c17fa108191c478fb35dfe87895c16e34a8f6552bf29a"
MAX_BYTES = 1 << 28
SUMMARY_SLOTS = 16
PAYLOAD_KEYS = {
    "mode",
    "len",
    "reps",
    "prefault_digest",
    "checksum",
    "elapsed_ns",
    "summary",
}


def default_work_dir() -> Path:
    """Keep generated files inside the work area selected by sandbox/run."""

    configured_home = Path(os.environ.get("HOME", ""))
    if configured_home.name == "home":
        return configured_home.parent / "clf-runs"
    return ROOT / ".sandbox-work" / "clf-benchmark" / "runs"


DEFAULT_WORK = default_work_dir()

sys.path.insert(0, str(ROOT))
from bench.clf.oracle import summarize_bytes, summarize_path, validate_summary  # noqa: E402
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
from femtobun.codec import decode  # noqa: E402
from femtobun.lower import emit_c  # noqa: E402


@dataclass(frozen=True)
class Variant:
    key: str
    label: str
    source: Path
    object_file: Path
    executable: Path
    authored_source: Path | None = None
    canonical_source: Path | None = None
    generated_source: Path | None = None


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def file_record(path: Path, *, include_hash: bool = True) -> dict[str, Any]:
    record: dict[str, Any] = {"path": str(path), "bytes": path.stat().st_size}
    if include_hash:
        record["sha256"] = sha256(path)
    return record


def replace_private_paths(
    value: Any, substitutions: tuple[tuple[str, str], ...]
) -> Any:
    """Replace caller-selected paths before the shared repository sanitizer runs."""

    if isinstance(value, dict):
        return {
            key: replace_private_paths(item, substitutions)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [replace_private_paths(item, substitutions) for item in value]
    if not isinstance(value, str):
        return value
    for local_path, placeholder in substitutions:
        value = value.replace(local_path, placeholder)
    return value


def verify_file(path: Path, expected_bytes: int, expected_sha256: str, label: str) -> dict[str, Any]:
    if not path.is_file():
        raise RuntimeError(f"{label} not found: {path}")
    record = file_record(path)
    if record["bytes"] != expected_bytes:
        raise RuntimeError(
            f"{label} length mismatch: expected {expected_bytes}, found {record['bytes']}"
        )
    if record["sha256"] != expected_sha256:
        raise RuntimeError(
            f"{label} SHA-256 mismatch: expected {expected_sha256}, found {record['sha256']}"
        )
    return record


def compile_c(compiler: str, source: Path, output: Path, env: dict[str, str]) -> CommandResult:
    return run(
        [
            compiler,
            "-std=c11",
            "-O3",
            "-DNDEBUG",
            "-fno-lto",
            "-c",
            source,
            "-o",
            output,
        ],
        env=env,
    )


def link(compiler: str, driver: Path, kernel: Path, output: Path, env: dict[str, str]) -> CommandResult:
    return run(
        [compiler, "-O3", "-fno-lto", driver, kernel, "-Wl,-dead_strip", "-o", output],
        env=env,
    )


def build_variants(
    run_dir: Path,
    env: dict[str, str],
    developer_dir: Path,
    *,
    controls_only: bool,
) -> tuple[list[Variant], dict[str, Any]]:
    clang = tool(env, "clang")
    rustc = shutil.which("rustc", path=env["PATH"])
    if rustc is None:
        raise RuntimeError("rustc is required for the CLF comparison")

    generated_dir = run_dir / "generated"
    object_dir = run_dir / "objects"
    binary_dir = run_dir / "bin"
    for directory in (generated_dir, object_dir, binary_dir):
        directory.mkdir(parents=True, exist_ok=False)

    commands: list[list[str]] = []
    timings: dict[str, float] = {}
    driver_source = CLF_ROOT / "driver.c"
    driver_object = object_dir / "driver.o"
    compiled_driver = compile_c(clang, driver_source, driver_object, env)
    commands.append(compiled_driver.command)
    timings["shared_driver_object_ms"] = compiled_driver.elapsed_ns / 1e6

    source_specs: list[
        tuple[str, str, Path, Path | None, Path | None, Path | None]
    ] = []
    if not controls_only:
        if not MODULE_PATH.is_file():
            raise RuntimeError(
                f"Femtobun CLF module not found: {MODULE_PATH}; use --controls-only for control smoke tests"
            )
        module = decode(MODULE_PATH.read_bytes())
        generated_source = generated_dir / "femtobun_clf.c"
        started = time.perf_counter_ns()
        generated_source.write_text(emit_c(module, symbol="bench_kernel"), encoding="utf-8")
        timings["femtobun_frontend_ms"] = (time.perf_counter_ns() - started) / 1e6
        source_specs.append(
            (
                "femtobun",
                "Femtobun CLF",
                generated_source,
                MODULE_SOURCE_PATH if MODULE_SOURCE_PATH.is_file() else None,
                MODULE_PATH,
                generated_source,
            )
        )
    source_specs.append(
        ("c", "C CLF", CLF_ROOT / "c" / "kernel.c", None, None, None)
    )

    variants: list[Variant] = []
    for key, label, source, authored, canonical, generated in source_specs:
        object_file = object_dir / f"{key}.o"
        executable = binary_dir / key
        compiled = compile_c(clang, source, object_file, env)
        linked = link(clang, driver_object, object_file, executable, env)
        commands.extend([compiled.command, linked.command])
        timings[f"{key}_object_ms"] = compiled.elapsed_ns / 1e6
        timings[f"{key}_link_ms"] = linked.elapsed_ns / 1e6
        variants.append(
            Variant(
                key,
                label,
                source,
                object_file,
                executable,
                authored,
                canonical,
                generated,
            )
        )

    rust_source = CLF_ROOT / "rust" / "kernel.rs"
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
            "overflow-checks=off",
            "-C",
            "panic=abort",
            "-C",
            "codegen-units=1",
            "-C",
            "lto=off",
            rust_source,
            "-o",
            rust_object,
        ],
        env=env,
    )
    rust_link = link(clang, driver_object, rust_object, rust_executable, env)
    commands.extend([rust_build.command, rust_link.command])
    timings["rust_object_ms"] = rust_build.elapsed_ns / 1e6
    timings["rust_link_ms"] = rust_link.elapsed_ns / 1e6
    variants.append(Variant("rust", "Rust CLF", rust_source, rust_object, rust_executable))

    build = {
        "commands": commands,
        "timings": timings,
        "shared_driver": file_record(driver_source),
        "toolchain": {
            "developer_dir": str(developer_dir),
            "clang": version([clang, "--version"], env),
            "rust": version([rustc, "--version"], env),
            "python": version([sys.executable, "--version"], env),
        },
    }
    return variants, build


def parse_payload(result: CommandResult, mode: str, length: int, reps: int) -> dict[str, Any]:
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    if len(lines) != 1:
        raise RuntimeError(f"benchmark must print exactly one JSON line: {result.command!r}")
    payload = json.loads(lines[0])
    if not isinstance(payload, dict) or set(payload) != PAYLOAD_KEYS:
        raise RuntimeError(f"benchmark payload has unexpected fields: {payload!r}")
    if payload["mode"] != mode or payload["len"] != length or payload["reps"] != reps:
        raise RuntimeError("benchmark payload did not echo mode, length, and repetitions")
    for key in ("len", "reps", "prefault_digest", "checksum", "elapsed_ns"):
        value = payload[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise RuntimeError(f"benchmark field {key} must be a nonnegative integer")
    summary = payload["summary"]
    if not isinstance(summary, list):
        raise RuntimeError("benchmark summary must be an array")
    validate_summary(summary)
    return payload


def execute(
    variant: Variant,
    mode: str,
    data_path: Path,
    reps: int,
    env: dict[str, str],
    *,
    timeout: float = 180.0,
) -> tuple[dict[str, Any], CommandResult]:
    result = run(
        [variant.executable, mode, data_path, str(reps)],
        env=env,
        timeout=timeout,
    )
    return parse_payload(result, mode, data_path.stat().st_size, reps), result


def fixture_cases() -> dict[str, bytes]:
    canonical = (
        b'127.0.0.1 - frank [10/Oct/2000:13:55:36 -0700] '
        b'"GET /apache_pb.gif HTTP/1.0" 200 2326'
    )
    prefix = b'host - - [31/Dec/1999:23:59:60 +2359] '
    escaped = prefix + b'"GET /a\\x20b\\\"c\\\\d HTTP/1.1" 299 -'
    all_escapes = prefix + b'"GET \\\\ \\\" \\b \\f \\n \\r \\t \\v \\x00" 200 1'
    status_other = prefix + b'"-" - 0'
    maximum = prefix + b'"POST /upload HTTP/1.0" 599 18446744073709551615'
    one = prefix + b'"HEAD / HTTP/1.0" 000 1'
    oversized = prefix + b'"GET / HTTP/1.0" 200 18446744073709551616'
    bad_second = b'host - - [31/Dec/1999:23:59:61 +2359] "GET / HTTP/1.0" 200 1'
    bad_escape = prefix + b'"GET /bad\\q HTTP/1.0" 200 1'
    bad_escapes = b"\n".join(
        prefix + b'"GET /bad' + escape + b' HTTP/1.0" 200 1'
        for escape in (b"\\", b"\\x", b"\\x0", b"\\xGG")
    )
    timestamp_edges = b"\n".join(
        item + b' "GET" 200 1'
        for item in (
            b"host - - [01/Jan/0000:00:00:00 +0000]",
            b"host - - [31/Dec/9999:23:59:60 -2359]",
            b"host - - [00/Jan/2000:00:00:00 +0000]",
            b"host - - [32/Jan/2000:00:00:00 +0000]",
            b"host - - [01/Jax/2000:00:00:00 +0000]",
            b"host - - [01/Jan/2000:24:00:00 +0000]",
            b"host - - [01/Jan/2000:00:60:00 +0000]",
            b"host - - [01/Jan/2000:00:00:00 +2400]",
            b"host - - [01/Jan/2000:00:00:00 +0060]",
        )
    )
    statuses = b"\n".join(
        prefix + b'"GET / HTTP/1.0" ' + status + b" 1"
        for status in (b"100", b"199", b"200", b"299", b"300", b"399", b"400", b"499", b"500", b"599", b"600", b"999")
    )
    truncated = b"\n".join(canonical[:length] for length in range(1, len(canonical))) + b"\n"
    return {
        "empty": b"",
        "canonical_eof": canonical,
        "canonical_lf": canonical + b"\n",
        "canonical_crlf": canonical + b"\r\n",
        "empty_line": b"\n",
        "interior_empty": canonical + b"\n\n" + canonical + b"\n",
        "escaped_and_leap_second": escaped + b"\n",
        "all_request_escapes": all_escapes + b"\n",
        "missing_status_and_size": status_other + b"\n",
        "aggregate_overflow": maximum + b"\n" + one + b"\n",
        "oversized_size": oversized + b"\n",
        "bad_second": bad_second + b"\n",
        "bad_escape": bad_escape + b"\n",
        "bad_and_truncated_escapes": bad_escapes + b"\n",
        "timestamp_edges": timestamp_edges + b"\n",
        "empty_request": prefix + b'"" 200 1\n',
        "raw_controls": prefix + b'"GET /\x00\x7f HTTP/1.0" 200 1\n',
        "embedded_cr": canonical[:20] + b"\r" + canonical[20:] + b"\n",
        "non_ascii": canonical + b"\x80\n",
        "status_classes": statuses + b"\n",
        "truncated_prefixes": truncated,
    }


def verify_fixtures(
    variants: list[Variant],
    run_dir: Path,
    env: dict[str, str],
) -> dict[str, Any]:
    fixture_dir = run_dir / "fixtures"
    fixture_dir.mkdir()
    evidence: dict[str, Any] = {}
    for name, data in fixture_cases().items():
        path = fixture_dir / f"{name}.log"
        path.write_bytes(data)
        expected = summarize_bytes(data)
        observed: dict[str, list[int]] = {}
        for variant in variants:
            payload, _ = execute(variant, "file", path, 1, env)
            if payload["summary"] != expected:
                raise RuntimeError(
                    f"{variant.key} disagreed with the Python oracle for fixture {name}"
                )
            observed[variant.key] = payload["summary"]
        evidence[name] = {
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "oracle": expected,
            "observed": observed,
        }
    canonical_expected = [1, 1, 0, 2326, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0]
    if evidence["canonical_eof"]["oracle"] != canonical_expected:
        raise RuntimeError("independent oracle failed its canonical self-check")
    return evidence


def calibrate(
    baseline: Variant,
    data_path: Path,
    env: dict[str, str],
    target_ns: int,
    expected: list[int],
) -> int:
    reps = 1
    for _ in range(8):
        payload, _ = execute(baseline, "memory", data_path, reps, env)
        if payload["summary"] != expected:
            raise RuntimeError("C baseline disagreed with the full-data oracle during calibration")
        elapsed = max(1, payload["elapsed_ns"])
        if elapsed >= target_ns:
            return reps
        factor = max(2, min(64, math.ceil(target_ns / elapsed)))
        reps = min(100_000, reps * factor)
    return reps


def artifact_record(variant: Variant, env: dict[str, str]) -> dict[str, Any]:
    size_tool = tool(env, "size")
    sections = run([size_tool, "-m", variant.object_file], env=env)
    record: dict[str, Any] = {
        "compiled_source": file_record(variant.source),
        "kernel_object": file_record(variant.object_file),
        "object_sections": sections.stdout,
        "executable": file_record(variant.executable),
    }
    authored_source = variant.authored_source
    if authored_source is None and variant.generated_source is None:
        authored_source = variant.source
    if authored_source is not None:
        record["authored_source"] = file_record(authored_source)
    if variant.canonical_source is not None:
        record["canonical_ir"] = file_record(variant.canonical_source)
    if variant.generated_source is not None:
        record["generated_backend_source"] = file_record(variant.generated_source)
    return record


def inspect_object(variant: Variant, env: dict[str, str]) -> dict[str, str]:
    otool = tool(env, "otool")
    disassembly = run([otool, "-tvV", variant.object_file], env=env)
    return {"disassembly": disassembly.stdout}


def peak_rss_samples(
    variant: Variant,
    data_path: Path,
    runs: int,
    env: dict[str, str],
    expected: list[int],
) -> list[int]:
    samples: list[int] = []
    for _ in range(runs):
        result = run(
            ["/usr/bin/time", "-l", variant.executable, "file", data_path, "1"],
            env=env,
            timeout=180,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"RSS run failed for {variant.key} with exit {result.returncode}: {result.stderr}"
            )
        payload = parse_payload(result, "file", data_path.stat().st_size, 1)
        if payload["summary"] != expected:
            raise RuntimeError(f"{variant.key} disagreed with the oracle during RSS sampling")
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
    parser.add_argument("--compressed", type=Path, default=DEFAULT_COMPRESSED)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--work-dir", type=Path, default=DEFAULT_WORK)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--developer-dir", type=Path)
    parser.add_argument("--trials", type=int, default=31)
    parser.add_argument("--file-trials", type=int, default=31)
    parser.add_argument("--target-ms", type=float, default=200.0)
    parser.add_argument("--rss-runs", type=int, default=5)
    parser.add_argument("--order-seed", type=int, default=0xC1F2026)
    parser.add_argument(
        "--controls-only",
        action="store_true",
        help="build only C and Rust while the Femtobun CLF module is unavailable",
    )
    args = parser.parse_args()
    if args.trials < 5 or args.file_trials < 0 or args.target_ms <= 0 or args.rss_runs < 0:
        parser.error("trials must be at least 5; counts nonnegative; target-ms positive")
    if args.file_trials not in (0,) and args.file_trials < 3:
        parser.error("file-trials must be zero or at least 3")
    if isinstance(args.order_seed, bool) or not 0 <= args.order_seed <= (1 << 64) - 1:
        parser.error("order-seed must be a u64")
    if sys.platform != "darwin":
        parser.error("the CLF benchmark currently requires macOS")

    compressed_path = args.compressed.expanduser().resolve()
    data_path = args.data.expanduser().resolve()
    compressed_record = verify_file(
        compressed_path, COMPRESSED_BYTES, COMPRESSED_SHA256, "compressed NASA trace"
    )
    oracle_started = time.perf_counter_ns()
    oracle_record = summarize_path(data_path)
    oracle_elapsed = time.perf_counter_ns() - oracle_started
    if oracle_record["bytes"] != RAW_BYTES:
        raise RuntimeError(
            f"raw NASA trace length mismatch: expected {RAW_BYTES}, found {oracle_record['bytes']}"
        )
    if oracle_record["sha256"] != RAW_SHA256:
        raise RuntimeError(
            f"raw NASA trace SHA-256 mismatch: expected {RAW_SHA256}, found {oracle_record['sha256']}"
        )
    expected = oracle_record["summary"]
    if not isinstance(expected, list):  # pragma: no cover
        raise RuntimeError("oracle returned an invalid summary")

    try:
        selected_developer_dir = developer_directory(args.developer_dir)
        sdk = macos_sdk(selected_developer_dir)
    except (OSError, RuntimeError) as error:
        parser.error(f"cannot discover the Xcode toolchain: {error}")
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
        "SDKROOT": str(sdk),
    }

    work_root = args.work_dir.expanduser().resolve()
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    run_dir = work_root / f"run-{stamp}-{os.getpid()}"
    run_dir.mkdir(parents=True, exist_ok=False)
    variants, build = build_variants(
        run_dir, env, selected_developer_dir, controls_only=args.controls_only
    )
    build["runner"] = file_record(Path(__file__).resolve())
    build["python_oracle"] = file_record(CLF_ROOT / "oracle.py")

    fixture_evidence = verify_fixtures(variants, run_dir, env)
    full_evidence: dict[str, Any] = {}
    for variant in variants:
        payload, _ = execute(variant, "memory", data_path, 1, env)
        if payload["summary"] != expected:
            raise RuntimeError(f"{variant.key} disagreed with the full NASA trace oracle")
        full_evidence[variant.key] = payload

    baseline = next(variant for variant in variants if variant.key == "c")
    reps = calibrate(
        baseline,
        data_path,
        env,
        int(args.target_ms * 1e6),
        expected,
    )

    rng = random.Random(args.order_seed)
    memory_raw: dict[str, list[dict[str, int]]] = {variant.key: [] for variant in variants}
    for trial in range(args.trials):
        order = list(variants)
        rng.shuffle(order)
        for variant in order:
            payload, process = execute(variant, "memory", data_path, reps, env)
            if payload["summary"] != expected:
                raise RuntimeError(f"{variant.key} disagreed with the oracle in memory trial {trial}")
            memory_raw[variant.key].append(
                {
                    "trial": trial,
                    "elapsed_ns": payload["elapsed_ns"],
                    "process_elapsed_ns": process.elapsed_ns,
                    "checksum": payload["checksum"],
                    "prefault_digest": payload["prefault_digest"],
                }
            )

    memory_checksums = {
        sample["checksum"]
        for samples in memory_raw.values()
        for sample in samples
    }
    memory_prefault_digests = {
        sample["prefault_digest"]
        for samples in memory_raw.values()
        for sample in samples
    }
    if len(memory_checksums) != 1 or len(memory_prefault_digests) != 1:
        raise RuntimeError("memory trials did not produce stable checksums and prefault digests")

    file_raw: dict[str, list[dict[str, int]]] = {variant.key: [] for variant in variants}
    for trial in range(args.file_trials):
        order = list(variants)
        rng.shuffle(order)
        for variant in order:
            payload, process = execute(variant, "file", data_path, 1, env)
            if payload["summary"] != expected:
                raise RuntimeError(f"{variant.key} disagreed with the oracle in file trial {trial}")
            file_raw[variant.key].append(
                {
                    "trial": trial,
                    "kernel_elapsed_ns": payload["elapsed_ns"],
                    "process_elapsed_ns": process.elapsed_ns,
                    "checksum": payload["checksum"],
                }
            )

    file_checksums = {
        sample["checksum"]
        for samples in file_raw.values()
        for sample in samples
    }
    if file_checksums and len(file_checksums) != 1:
        raise RuntimeError("file trials did not produce a stable checksum")

    summary: dict[str, Any] = {}
    for variant in variants:
        per_call = [sample["elapsed_ns"] / reps for sample in memory_raw[variant.key]]
        memory_timing = summarize(per_call)
        median = memory_timing["median"]
        item: dict[str, Any] = {
            "label": variant.label,
            "reps_per_memory_trial": reps,
            "memory_ns_per_call": memory_timing,
            "median_input_bytes_per_second": RAW_BYTES * 1e9 / median,
            "memory_process_elapsed_ns": summarize(
                [sample["process_elapsed_ns"] for sample in memory_raw[variant.key]]
            ),
            "artifacts": artifact_record(variant, env),
            "inspection": inspect_object(variant, env),
        }
        if file_raw[variant.key]:
            item["file_process_elapsed_ns"] = summarize(
                [sample["process_elapsed_ns"] for sample in file_raw[variant.key]]
            )
            item["file_kernel_elapsed_ns"] = summarize(
                [sample["kernel_elapsed_ns"] for sample in file_raw[variant.key]]
            )
        if args.rss_runs:
            rss = peak_rss_samples(variant, data_path, args.rss_runs, env, expected)
            item["peak_rss_bytes"] = {"samples": rss, "summary": summarize(rss)}
        summary[variant.key] = item

    c_median = summary["c"]["memory_ns_per_call"]["median"]
    for item in summary.values():
        item["speedup_vs_c"] = c_median / item["memory_ns_per_call"]["median"]

    result = {
        "schema": "femtobun.clf-benchmark/0",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "warning": (
            "One historical CLF trace on one host. Input bytes per second is parser throughput, "
            "not measured memory bandwidth or evidence of general language superiority."
        ),
        "dataset": {
            "name": "NASA Kennedy Space Center HTTP trace, July 1995",
            "source": "https://ita.ee.lbl.gov/traces/NASA_access_log_Jul95.gz",
            "compressed": compressed_record,
            "raw": {
                "path": str(data_path),
                "bytes": oracle_record["bytes"],
                "sha256": oracle_record["sha256"],
            },
            "redistribution": "Internet Traffic Archive states that the trace may be freely redistributed",
            "privacy": (
                "The archive asks that preserved hosts and requests be used only for general traffic-pattern analysis"
            ),
        },
        "workload": {
            "profile": "clf_summary/0",
            "max_input_bytes": MAX_BYTES,
            "output_slots": SUMMARY_SLOTS,
            "summary": expected,
            "oracle_elapsed_ns": oracle_elapsed,
            "memory_trials": args.trials,
            "file_trials": args.file_trials,
            "target_memory_trial_ms": args.target_ms,
            "order_seed": args.order_seed,
            "memory_kernel_timed_scope": (
                "kernel calls, summary validation, checksum mixing, and loop control; "
                "mapping, prefault, and warmup are outside the internal timer"
            ),
            "memory_process_timed_scope": (
                "fresh process launch, open, fstat, mmap, prefault, warmup, timed calls, "
                "JSON output, unmap, and exit"
            ),
            "file_kernel_timed_scope": (
                "one kernel call, summary validation, checksum mixing, and loop control; "
                "open, fstat, and mmap are outside the internal timer"
            ),
            "file_process_timed_scope": (
                "fresh process launch, open, fstat, mmap, one kernel call, JSON output, "
                "unmap, and exit"
            ),
            "memory_cache_condition": "page sampling and one full untimed warmup precede every timed process",
            "file_cache_condition": (
                "integrity and oracle passes warm the filesystem cache; this is not a cold-cache measurement"
            ),
            "memory_checksum": next(iter(memory_checksums)),
            "file_checksum": next(iter(file_checksums)) if file_checksums else None,
        },
        "host": host_record(env),
        "build": build,
        "correctness": {
            "python_oracle": {
                "implementation": "independent bytes regex plus explicit range and overflow checks",
                "full_trace": oracle_record,
            },
            "fixtures": fixture_evidence,
            "full_trace_native": full_evidence,
        },
        "summary": summary,
        "raw_samples": {"memory": memory_raw, "file": file_raw},
        "run_directory": str(run_dir),
    }
    result = replace_private_paths(
        result,
        tuple(
            sorted(
                (
                    (str(compressed_path), "$COMPRESSED_DATA"),
                    (str(data_path), "$RAW_DATA"),
                ),
                key=lambda item: len(item[0]),
                reverse=True,
            )
        ),
    )
    result = sanitize_public_paths(result, run_dir, selected_developer_dir)
    output = args.output.expanduser().resolve() if args.output else run_dir / "results.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "output": str(output), "run_directory": str(run_dir)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
