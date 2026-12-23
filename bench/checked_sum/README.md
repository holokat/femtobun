# Checked sum benchmark

How much does checking for a carry on every addition cost? On little-endian AArch64 with NEON, 128-bit integers and Clang, run this from the repository root.

```sh
python3 bench/checked_sum/run.py > timings.csv
```

The driver compiles the same generated C twice at `-O3`. The control defines `FBU_CHECKED_SUM_SCALAR` to retain the original carry branch. The default build sums the low and high halves independently. Both kernels must agree with an exact scalar sum before timing begins.

The driver warms up twice and alternates call order over 21 paired rounds. Each round reuses the same in-memory array. Times are nanoseconds per kernel call, averaged over a batch. The summary reports the median of the paired scalar-to-optimized time ratios. Ratios above one favor NEON.

## Recorded run

[Raw timings](m2-max.csv) from an Apple M2 Max with Apple Clang 21.0.0.

| Input | Items | Median paired speedup |
|---|---:|---:|
| Regular file sizes from `/usr/bin` | 894 | 1.82× |
| Bounded integers | 2 | 0.99× |
| Bounded integers | 1,048,576 | 1.41× |
| Bounded integers | 4,194,304 | 1.40× |
| Full-width integers | 1,048,576 | 12.15× |

Bounded inputs are pseudorandom values below one billion. Full-width inputs deliberately exercise frequent overflow. File sizes depend on the host and exclude symbolic links. Only sizes enter the benchmark. Directory scanning and UI work are outside the measurement. The optimized object text section grew from 208 to 252 bytes on this build. Timing differences on very short arrays can be smaller than run-to-run noise.
