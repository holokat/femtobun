#!/usr/bin/env python3
"""Compare the generated CLF parser's selected hardware path with scalar C11.

The inputs are deterministic and local.  They cover normal long requests and
long malformed lines, the latter exercising SIMD newline recovery without a
downloaded benchmark dataset.
"""

from __future__ import annotations

import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DRIVER = Path(__file__).with_name("driver.c")


def command(args: list[str]) -> None:
    subprocess.run(args, check=True, capture_output=True, text=True)


def main() -> int:
    clang = shutil.which("clang")
    if clang is None:
        raise SystemExit("clang is required")

    sys.path.insert(0, str(ROOT))
    from femtobun.clf import emit_clf_c, summarize_clf  # pylint: disable=import-outside-toplevel
    valid_record = (
        b'127.0.0.1 - - [10/Oct/2000:13:55:36 -0700] "GET /'
        + b"x" * 448
        + b' HTTP/1.1" 200 2326\n'
    )
    malformed_record = b"\x00" + b"x" * 511 + b"\n"
    workloads = {
        "short_request": valid_record.replace(b"x" * 448, b"index.html") * 16_384,
        "valid_long_request": valid_record * 16_384,
        "malformed_long_line": malformed_record * 16_384,
    }

    with tempfile.TemporaryDirectory(prefix="fbu-clf-simd-") as temporary:
        directory = Path(temporary)
        source = directory / "kernel.c"
        source.write_text(
            emit_clf_c(
                symbol="bench_kernel", maximum_bytes=1 << 28, module_hash="simd-benchmark"
            ),
            encoding="utf-8",
        )
        binaries: dict[str, Path] = {}
        for name, flags in (("selected", []), ("scalar", ["-DFBU_CLF_FORCE_SCALAR"])):
            binary = directory / name
            command([clang, "-std=c11", "-O3", "-DNDEBUG", *flags, DRIVER, source, "-o", binary])
            binaries[name] = binary

        reps = 24
        results: dict[str, object] = {}
        for workload, data in workloads.items():
            expected = list(summarize_clf(data).to_values())
            data_path = directory / f"{workload}.log"
            data_path.write_bytes(data)
            samples_by_variant: dict[str, dict[str, float | int | list[int]]] = {}
            trials = {name: [] for name in binaries}
            for trial in range(11):
                for name in (list(binaries) if trial % 2 else list(reversed(binaries))):
                    completed = subprocess.run(
                        [binaries[name], "memory", data_path, str(reps)],
                        check=True,
                        capture_output=True,
                        text=True,
                    )
                    payload = json.loads(completed.stdout)
                    if payload["summary"] != expected:
                        raise RuntimeError(f"{name} disagreed with the interpreter")
                    if trial >= 2:
                        trials[name].append(payload["elapsed_ns"] // reps)
            for name, samples in trials.items():
                median_ns = statistics.median(samples)
                samples_by_variant[name] = {
                    "median_ns_per_pass": median_ns,
                    "throughput_mib_s": len(data) / median_ns * 1_000_000_000 / (1024 * 1024),
                    "samples_ns_per_pass": samples,
                    "summary": expected,
                }
            selected = samples_by_variant["selected"]["median_ns_per_pass"]
            scalar = samples_by_variant["scalar"]["median_ns_per_pass"]
            results[workload] = {
                "bytes": len(data),
                "results": samples_by_variant,
                "selected_over_scalar": scalar / selected,
                "paired_speedup": statistics.median(
                    a / b for a, b in zip(trials["scalar"], trials["selected"])
                ),
            }
    print(
        json.dumps(
            {
                "architecture": os.uname().machine,
                "records": 16_384,
                "reps": reps,
                "workloads": results,
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
