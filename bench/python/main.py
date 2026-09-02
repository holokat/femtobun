from __future__ import annotations

import json
import sys
import time


MASK64 = (1 << 64) - 1


def bench_kernel(n: int) -> int:
    acc = 0
    for value in range(n):
        if value & 1 == 0:
            acc = (acc + value * value) & MASK64
    return acc


def rotate_left_17(value: int) -> int:
    return ((value << 17) | (value >> 47)) & MASK64


def main() -> int:
    if len(sys.argv) != 3:
        print(f"usage: {sys.argv[0]} N REPS", file=sys.stderr)
        return 2
    n = int(sys.argv[1])
    reps = int(sys.argv[2])
    if reps <= 0 or n > 4_294_967_280:
        print("N or REPS is outside the benchmark contract", file=sys.stderr)
        return 2
    kernel_result = bench_kernel(n)
    warmup = bench_kernel(n + 1)
    checksum = 0x6A09E667F3BCC909 ^ warmup
    start = time.perf_counter_ns()
    for rep in range(reps):
        value = bench_kernel(n + (rep & 15))
        checksum = (rotate_left_17(checksum ^ value) + 0x9E3779B97F4A7C15) & MASK64
    elapsed_ns = time.perf_counter_ns() - start
    print(
        json.dumps(
            {
                "n": n,
                "reps": reps,
                "kernel_result": kernel_result,
                "checksum": checksum,
                "elapsed_ns": elapsed_ns,
            },
            separators=(",", ":"),
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
