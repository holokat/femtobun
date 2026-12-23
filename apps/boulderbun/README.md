# Boulderbun

Boulderbun is a read-only macOS large-file scanner with three builds:

- **Boulderbun Femtobun** sums file sizes with C generated from the 40-byte Femtobun `checked_sum` module.
- **Boulderbun Swift** sums file sizes with a checked Swift loop.
- **Boulderbun Compare** runs both engines in one process against one collected file-size array.

Both kernels use the same pointer, length, and two-word output ABI. They return the same wrapping sum and sticky overflow flag, then pass through the same Swift wrapper. The comparison build rejects a result mismatch before reporting performance.

## Build and run

```sh
cd apps/boulderbun
./build-apps.sh
open ".build/apps/Boulderbun Compare.app"
```

The two single-engine builds remain available for inspection. Use Boulderbun Compare for performance comparisons because separate applications cannot control filesystem caching, scheduling, or measurement order.

Run the tests with:

```sh
swift test -c release
```

Run the same comparison without the UI with:

```sh
swift run -c release BoulderbunBenchmark /path/to/folder
```

Regenerate the checked-in C kernel from the canonical Femtobun module with:

```sh
./regenerate-kernel.sh
```

## Safety boundary

Boulderbun asks the user to choose one folder. It reads directory entries and file-size metadata. It does not open file contents, upload data, move files, or delete files. Symbolic links are not followed.

## Measurement boundary

The comparison app reports two kinds of measurements:

- **Folder scan** includes directory enumeration, file-size metadata reads, and largest-file ranking. Engine benchmarks are excluded.
- **Engine performance** reports the median and empirical p05-to-p95 throughput range across nine rounds. Each engine processes the same collected values for the same number of passes. Round order alternates to reduce first-run and thermal bias.

The benchmark first warms both engines and doubles the shared pass count until each measured round takes at least 50 milliseconds, up to one million passes. It includes each engine's shared Swift wrapper and kernel call, but excludes folder enumeration and UI work. Results remain specific to the machine, input length, compiler, and system load.

On Apple Silicon, the generated Femtobun kernel uses NEON to sum the low and high 32-bit halves of four sizes at a time. It combines those sums and any trailing sizes in a 128-bit total. The upper word determines the sticky overflow flag. Define `FBU_CHECKED_SUM_SCALAR` when compiling the C kernel to compare against the original loop. The Swift kernel retains its compiler-selected branchless sticky-overflow loop.
