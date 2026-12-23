# Practical access-log benchmark

This benchmark turns Femtobun v0.3 into a useful fixed-memory access-log analyzer. It reads Apache Common Log Format bytes and returns request volume, malformed-record count, response-byte volume, HTTP status classes, and method counts. It does not retain or print hosts, users, or request targets.

Apache documents Common Log Format as `%h %l %u %t "%r" %>s %b`. The final fields contain the response status and response-body size, with `-` used when the size is unavailable. See the [Apache log documentation](https://httpd.apache.org/docs/current/logs.html).

## Real input

The recorded run uses the Internet Traffic Archive's July 1995 NASA Kennedy Space Center HTTP trace. The [archive record](https://ita.ee.lbl.gov/html/contrib/NASA-HTTP.html) says the trace may be freely redistributed and asks users to limit analysis of preserved hosts and requests to general traffic patterns. This benchmark follows that restriction. It publishes only aggregate counts, hashes, and performance measurements.

Pinned files:

| File | Bytes | SHA-256 |
|---|---:|---|
| `NASA_access_log_Jul95.gz` | 20,676,672 | `199109ed0f273e095da6ccd5fc9dc4cd8bb58daa06d62135e62090fea9d27488` |
| Expanded trace | 205,242,368 | `96551161b5bdcaacbc3c17fa108191c478fb35dfe87895c16e34a8f6552bf29a` |

The dataset is not stored in Git. Fetch and verify it outside the no-network benchmark sandbox:

```sh
python3 bench/clf/prepare_dataset.py
```

The script downloads about 20.7 MB and creates a rebuildable 205.2 MB expanded file under `.sandbox-work/`. It refuses existing files with the wrong size or hash.

## Useful result

All three native implementations and the independent Python oracle returned the same 16 values for the full trace:

| Metric | Count |
|---|---:|
| Physical lines | 1,891,715 |
| Valid CLF records | 1,891,674 |
| Malformed records | 41 |
| Known response bytes | 38,695,973,491 |
| Records with missing byte size | 19,686 |
| 1xx / 2xx / 3xx / 4xx / 5xx | 0 / 1,701,534 / 179,200 / 10,864 / 76 |
| GET / HEAD / POST / other | 1,887,609 / 3,952 / 111 / 2 |

A malformed line increments only the physical and malformed counts. Parsing resumes at the next LF. Content errors never trap the kernel.

## Recorded performance

The final run used an Apple M2 Max and processed the 205,242,368-byte mapped trace per call. Each variant has 31 interleaved in-memory samples, 31 fresh-process samples, and five RSS observations.

| Kernel | In-memory median | Empirical p05 to p95 | Parser throughput | Relative to C |
|---|---:|---:|---:|---:|
| Femtobun | 179.465 ms | 176.593 to 214.342 ms | 1,090.7 MiB/s | 1.1195x |
| C | 200.915 ms | 198.233 to 210.556 ms | 974.2 MiB/s | 1.0000x |
| Rust | 208.169 ms | 204.787 to 215.542 ms | 940.3 MiB/s | 0.9652x |

Fresh-process median completion time was 193.068 ms for Femtobun, 217.812 ms for C, and 224.593 ms for Rust. This scope starts before process launch and ends after JSON output and process exit. The filesystem cache was warm.

Femtobun's observed median time was 10.68% lower than C in the in-memory track and 11.36% lower in the fresh-process track. The empirical ranges overlap and contain slow outliers. These are measurements from one host and trace, not a significance result or a general language ranking.

## Interpretation

All variants scan the complete runtime input and return the same aggregate. Their final machine code differs, but the retained run does not isolate which code-shape differences caused the timing gap. Femtobun records the request start and first literal space, validates escapes during the scan, and classifies the method at the closing quote. The same strategy is available to C and Rust, so the result is evidence for this implementation on this workload, not an unreachable language ceiling.

## Size and memory

| Representation | Femtobun | C | Rust |
|---|---:|---:|---:|
| Authored JSON or source | 449 B | 10,389 B | 9,729 B |
| Canonical Femtobun module | 38 B | n/a | n/a |
| Generated or compiled source | 11,914 B | 10,389 B | 9,729 B |
| Kernel object | 4,064 B | 5,032 B | 5,880 B |
| Shared-driver executable | 34,408 B | 34,496 B | 34,712 B |

The 38-byte module selects a parser primitive implemented by the Femtobun compiler. It is not comparable to the full C or Rust implementation in isolation. The generated backend source and native artifacts are listed separately for that reason.

Median peak RSS was about 207 MB for every variant because the measurement includes the 205.2 MB file mapping. Each timed kernel performs one forward pass and no dynamic allocation.

## Reproduce the run

After preparing the dataset, run compilation and every native executable inside the included macOS sandbox:

This procedure requires a full Xcode installation selected through `xcode-select` or `FBU_DEVELOPER_DIR`. Standalone Command Line Tools do not provide the SDK layout expected by the runner. Rust is required for the Rust control.

```sh
FBU_SANDBOX_WORK_DIR="$PWD/.sandbox-work/clf-benchmark" \
  sandbox/run --python bench/clf/run.py \
  --trials 31 --file-trials 31 --target-ms 200 --rss-runs 5
```

The runner verifies both dataset hashes, runs an independent regex-based Python oracle, checks 21 edge corpora, builds every kernel, and compares every native result before recording timings. C and generated Femtobun C use Apple Clang with `-O3 -DNDEBUG -fno-lto`. Rust uses `no_std`, `opt-level=3`, abort-on-panic, one code-generation unit, and no LTO. All variants use the same C ABI, mapping, driver, timer, output checks, checksum, and trial order.

[results.json](results.json) contains every raw sample, build command, toolchain record, file hash, artifact size, object section listing, and retained disassembly. Its SHA-256 is `8d5c655b3683ca7aca89567d486ef22a2b2f852d3d376ed08a0b0b06ea13bc40`.

## Limits

This trace contains 1995 HTTP/1.x traffic. It does not represent modern TLS termination, HTTP/2 or HTTP/3, current bot traffic, or Combined-format User-Agent and Referer fields. The run uses one arm64 Mac, warm filesystem cache, no LTO, no PGO, and no handwritten SIMD. The host ran macOS 27.0 build `26A5416b`, a beta build. The run did not set a common target CPU or minimum deployment target across Clang and Rust. RSS samples are dominated by the mapped input. Parser throughput is not a memory-bandwidth measurement.

## NEON comparison

Run `python3 bench/clf/simd_bench.py` to compare the selected backend against `FBU_CLF_FORCE_SCALAR` on generated test inputs. The runner alternates order, skips two warmups and records nine paired rounds of 24 passes per variant. Every result must match the Python interpreter. On an Apple M2 Max the [recorded medians of paired speedups](simd-m2-max.json) were 1.44× for short requests, 7.52× for long valid requests and 9.43× for malformed long lines. These synthetic records isolate request scanning and recovery. The historical NASA results above measure a different build and workload.
