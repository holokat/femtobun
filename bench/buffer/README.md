# Runtime-buffer benchmark

This benchmark compares Femtobun 0.2.0, C, and Rust on one bounded reduction over caller-owned memory. C recorded a median of 501,999.1875 ns per call, Femtobun recorded 504,229.65625 ns, and Rust recorded 505,241.5390625 ns. Their empirical p05 to p95 ranges overlap. These samples do not support a claim of statistical significance or general language superiority.

The Femtobun and C kernel objects are byte-for-byte identical. Both are 744 bytes, both contain 228 bytes of machine-code text, and both have SHA-256 `09b8f3e9aae8c7cb4eee4e1231527fed2b70d1ebc0d75b5c88f81d20555078ce`. The timing differences between those two rows therefore do not show a kernel code-generation advantage.

[results.json](results.json) contains the raw samples, sanitized build commands, toolchain versions, correctness records, object inspection, artifact hashes, and RSS observations. Its SHA-256 is `28c838442a5500154acef5870d4d3d18d49f725bd54373e8dad93da09e266057`.

## Workload

Each kernel exports the same C ABI:

```c
uint64_t bench_kernel(const uint64_t *values, uint64_t len);
```

For each value in the read-only buffer, the kernel keeps even values, squares them with `u64` wrapping multiplication, and adds them with `u64` wrapping addition:

```text
acc = 0
for value in values[0:len]:
    if value & 1 == 0:
        acc = wrapping_u64(acc + wrapping_u64(value * value))
return acc
```

The recorded input had 2,000,000 elements, or 16,000,000 logical bytes per call. The shared driver allocated 2,000,015 elements so it could select 16 overlapping views without changing the work per call. SplitMix64 generated the values at process runtime from seed `4027431518`. The first view contained 999,374 even values and produced `15363540845336895980`.

The kernel limit is 4,194,304 elements. The benchmark driver reserves 15 elements for shifted views, so its maximum requested length is 4,194,289.

## Timing result

The driver calibrated one common count of 256 calls from the C implementation. It then ran 31 trials per implementation in seeded random order. Every call processed the same number of elements. `CLOCK_MONOTONIC_RAW` measured kernel calls, result checks, checksum mixing, and loop control. Buffer allocation, generation, and the initial 16-view validation ran outside that timer.

The percentile columns below are empirical percentiles of the 31 observations. They are not confidence intervals.

| Implementation | p05 ns/call | Median ns/call | p95 ns/call | Median ns/element | Median logical bytes/s |
|---|---:|---:|---:|---:|---:|
| C | 495,209.716796875 | 501,999.1875 | 520,969.482421875 | 0.25099959375 | 31,872,561,546.725613 |
| Femtobun | 495,370.9296875 | 504,229.65625 | 521,529.541015625 | 0.252114828125 | 31,731,572,710.326874 |
| Rust | 498,477.130859375 | 505,241.5390625 | 518,737.466796875 | 0.25262076953125 | 31,668,021,654.927208 |

“Logical bytes/s” is the input length divided by elapsed time. It is not measured DRAM bandwidth. The repeated overlapping views make the result dependent on this machine's cache behavior.

## Shared driver and correctness

The 4,031-byte [driver.c](driver.c) was compiled once and linked with each kernel object. It owns and fills the buffer, derives expected values for all 16 views, checks every kernel return, updates a checksum consumed after the timed loop, and prints one validated JSON record. The C and Femtobun kernels were compiled with Apple Clang at `-O3 -fno-lto`; Rust used `opt-level=3`, `panic=abort`, one code-generation unit, and a separate object. Clang linked all three executables with the same driver object and `-Wl,-dead_strip`.

The separate 2,527-byte [oracle.py](oracle.py) reproduces SplitMix64, the input digest, even count, all 16 view results, and the timed checksum in Python. The runner compared all three native implementations with that oracle at lengths 0, 1, 2, 3, 7, 8, 15, 16, 17, 31, 32, 33, and 1,000. It also checked the 2,000,000-element timed result and checksum. The timed checksum was `13912520130693093546`.

The runtime buffer and separate, non-LTO kernel objects keep the input contents out of the compiler's translation unit. The v0 range formula cannot replace this traversal because the kernel must read caller-provided values.

## Artifact and memory sizes

| Implementation | Source representation | Source bytes | Kernel object bytes | `__text` bytes | Executable bytes |
|---|---|---:|---:|---:|---:|
| Femtobun | Canonical `.fbu` / generated C | 69 / 626 | 744 | 228 | 34,232 |
| C | Authored C kernel | 546 | 744 | 228 | 34,224 |
| Rust | Authored Rust kernel | 552 | 672 | 268 | 34,264 |

The 69-byte Femtobun file is compact canonical binary IR for this fixed graph family. The 546-byte C and 552-byte Rust files are authored textual kernel sources. Those numbers describe different representation scopes. The generated C backend for the Femtobun module is 626 bytes. Source-byte ratios between the 69-byte IR and the authored text would not measure general language concision. The 4,031-byte shared driver is excluded from the source column and included in every linked executable.

Peak RSS came from five fresh one-call processes per implementation using `/usr/bin/time -l`:

| Implementation | RSS samples, bytes | p05 bytes | Median bytes | p95 bytes |
|---|---|---:|---:|---:|
| C | 17,776,640; 17,776,640; 17,776,640; 17,776,640; 17,776,640 | 17,776,640 | 17,776,640 | 17,776,640 |
| Femtobun | 17,809,408; 17,809,408; 17,793,024; 17,793,024; 17,793,024 | 17,793,024 | 17,793,024 | 17,809,408 |
| Rust | 17,793,024; 17,793,024; 17,793,024; 17,793,024; 17,793,024 | 17,793,024 | 17,793,024 | 17,793,024 |

Each RSS value includes the caller-owned buffer, shared driver, executable, loader, stack, and shared libraries. The kernels themselves allocate no memory. Five page-granular observations are too few to support a process-memory ranking.

## Environment and execution

The recorded run completed on an Apple M2 Max (`arm64`, 12 logical CPUs, 64 GiB) under macOS 27.0 build `26A5416b`. The tools were Apple Clang 21.0.0 (`clang-2100.3.30.1`), Rust 1.91.1, and Python 3.13.14. The result was generated at `2026-09-02T04:17:16Z`.

Compilation and execution ran through [`sandbox/run`](../../sandbox/run). The sandbox denied network access, confined writes to a disposable work directory, limited each process to 60 CPU seconds, capped sampled aggregate RSS at 4 GiB, capped each output file at 512 MiB, and applied a five-minute wall timeout.

An equivalent full run is:

```sh
FBU_SANDBOX_WORK_DIR="$PWD/.sandbox-work/buffer-full" \
  sandbox/run --python bench/buffer/run.py \
  --work-dir .sandbox-work/buffer-full/runs \
  --output .sandbox-work/buffer-full/results.json
```

The checked-in JSON records sanitized inner build and execution data. It does not embed the outer `sandbox/run` command.

## Limits

- This is one synthetic reduction, one SplitMix64 seed, one buffer size, one host, and one recorded run.
- The host ran a macOS 27.0 beta build, so this is exploratory evidence rather than a stable release-platform result.
- The runner did not pin CPU cores. Scheduling, power state, temperature, and other system activity can affect the samples.
- The p05 and p95 values are empirical sample percentiles. No effect-size confidence interval or significance test was calculated.
- Femtobun currently emits C and uses the same Clang backend as the C implementation. Their identical objects confirm that this case compares two source paths to the same kernel code.
- The Rust source uses a small `unsafe` ABI boundary to borrow the caller's pointer as a slice. It performs no buffer copy or allocation.
- RSS is whole-process memory, while the language contract's zero-allocation statement covers the kernel.
- Object, section, and Mach-O executable sizes depend on this target and toolchain. They are not deployed package sizes.
- The benchmark omits cold-cache controls, hardware performance counters, energy measurement, LTO, PGO, target-specific tuning, and additional architectures.
