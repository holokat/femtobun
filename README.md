# Femtobun

Femtobun is a small programming-language experiment built for software agents. Its programs are compact typed graphs with stable numeric IDs, deterministic binary encoding, checked patches, explicit resource contracts, and native lowering through Clang. JSON exists as a readable inspection format, but formatting and key order carry no meaning.

Version 0.3 adds a practical access-log program. It accepts caller-owned bytes in Apache Common Log Format and produces a fixed summary of request volume, response bytes, malformed records, status classes, and HTTP methods:

```text
clf_reduce(clf_parse(log))
```

The compiler fuses the graph into one forward parser. The native kernel does not allocate memory, retain visitor data, or create intermediate records. It writes sixteen `u64` fields through this ABI:

```c
void kernel(const uint8_t *data, uint64_t len, uint64_t *out);
```

## Measured result

The checked-in v0.3 benchmark analyzes the Internet Traffic Archive's real 205,242,368-byte NASA Kennedy Space Center trace on an Apple M2 Max. Femtobun, C, Rust, and an independent Python oracle agree on all sixteen outputs, including 1,891,674 valid records, 41 malformed records, and 38,695,973,491 known response bytes.

| Kernel | In-memory median | Empirical p05 to p95 | Relative to C |
|---|---:|---:|---:|
| Femtobun | 179.465 ms | 176.593 to 214.342 ms | 1.1195x |
| C | 200.915 ms | 198.233 to 210.556 ms | 1.0000x |
| Rust | 208.169 ms | 204.787 to 215.542 ms | 0.9652x |

Femtobun's observed median time was 10.68% lower than C in the in-memory track and 11.36% lower in a separate fresh-process track. The empirical ranges overlap, and this run does not establish statistical significance or general language superiority. All variants scan the complete runtime input and return the same aggregate. Their final machine code differs, but this run does not isolate which code-shape differences caused the timing gap.

The canonical module is 38 bytes. Its generated parser source is 11,914 bytes, its kernel object is 4,064 bytes, and its linked shared-driver executable is 34,408 bytes. These are separate representation layers. Median peak RSS was about 207 MB for all three variants because the measurement includes the 205.2 MB file mapping. Each kernel performs zero dynamic allocations.

[bench/clf/README.md](bench/clf/README.md) explains the grammar, dataset restrictions, method, and limitations. [bench/clf/results.json](bench/clf/results.json) contains 31 in-memory and 31 fresh-process samples per variant, five RSS observations, build commands, hashes, section sizes, and retained disassembly.

Version 0.2 remains as a controlled runtime-buffer comparison. Its Femtobun and C paths compile to the same object bytes and have no meaningful observed speed difference. Version 0 remains as a historical algorithmic-specialization experiment that replaced a range traversal with a closed form. See [bench/buffer/README.md](bench/buffer/README.md) and [REPORT.md](REPORT.md). Version 0.3 preserves the earlier canonical module bytes, hashes, and semantics.

## Try the Bunlog application

Bunlog turns the v0.3 kernel into a local tool. Choose or drop an Apache Common Log Format file to see request totals, response bytes, malformed lines, status classes, and method counts. Femtobun-only mode performs one practical analysis. Comparison mode runs Femtobun, C, and Rust against the same upload, rejects any aggregate mismatch, and reports calibrated time per pass and throughput.

```sh
python3 -m unittest discover -s app/tests -v
python3 app/server.py
```

Open `http://127.0.0.1:8765` in a browser. The server binds only to IPv4 loopback, accepts one streamed upload at a time, rejects files above 256 MiB before reading the body, and launches every native build and call through `sandbox/run`. It returns only allowlisted aggregates and removes the temporary upload before reporting success. See [app/README.md](app/README.md) for the privacy boundary, toolchain requirements, and crash-recovery behavior.

## Why agents get a different interface

Agents do not need to edit source text. They can address semantic objects directly and ask the toolchain to reject stale or over-broad changes.

- Stable numeric IDs identify inputs and graph nodes.
- Canonical `.fbu` bytes give every valid module one exact SHA-256 identity.
- `inspect MODULE --node ID` returns only the requested dependency slice.
- `analyze` reports bounds, passes, allocation, complexity, ABI, and selected lowering.
- `.fbp.json` patches carry an exact base hash and expected old values.
- Patch envelopes can freeze the public interface and restrict touched node IDs.
- `diff` reports semantic changes by ID instead of comparing formatting.
- Structured error codes give agents a repair target.

The included buffer patch changes parity from even to odd by modifying node `20` only. The v0.3 access-log program uses two nodes and a fixed 38-byte canonical encoding. The tool verifies a complete proposed module before it writes the result. This is a concrete agent-edit protocol, not evidence that Femtobun already wins a controlled agent evaluation.

## Safe quick start

The commands in this README assume a source checkout. The wheel contains the `femtobun` package and `fbu` command, but not the repository's examples, application, benchmarks, or sandbox scripts.

The `verify` and `run-bytes` commands below do not compile or run native code. The unit-test command skips native tests unless `FBU_RUN_NATIVE_TESTS=1` is set:

```sh
python3 -m unittest discover -s tests -v
./fbu verify examples/clf_summary.fbu
./fbu run-bytes examples/clf_summary.fbu examples/apache_common.log
```

The sample reports one valid GET, one 2xx response, and 2,326 response bytes.

On macOS, run native compilation and calls through the included sandbox:

```sh
FBU_RUN_NATIVE_TESTS=1 sandbox/run \
  --python -m unittest discover -s tests -v
```

Inspect the resource contract and emit reviewed C inside the sandbox:

```sh
sandbox/run ./fbu analyze examples/clf_summary.fbu
sandbox/run ./fbu emit-c \
  examples/clf_summary.fbu \
  .sandbox-work/run/clf.c
```

Apply the stable-ID parity patch:

```sh
sandbox/run ./fbu apply \
  examples/sum_even_buffer_squares.fbu \
  examples/buffer_even_to_odd.fbp.json \
  .sandbox-work/run/sum_odd_buffer_squares.fbu
```

Prepare the real trace outside the no-network sandbox, then reproduce the practical comparison:

```sh
python3 bench/clf/prepare_dataset.py
FBU_SANDBOX_WORK_DIR="$PWD/.sandbox-work/clf-benchmark" \
  sandbox/run --python bench/clf/run.py \
  --trials 31 --file-trials 31 --target-ms 200 --rss-runs 5
```

The sandbox denies network access, confines writes to its disposable work directory, disables core dumps, and imposes CPU, memory, process, descriptor, file-size, and wall-time limits. It is suitable for this reviewed repository and accidental compiler failures. It shares the macOS kernel and is not a VM or a boundary for hostile native code. See [sandbox/README.md](sandbox/README.md).

## Requirements

- Python 3.9 or newer for the verifier, interpreter, graph tools, and tests.
- macOS for `sandbox/run` and the recorded benchmark procedure.
- Clang from Xcode or standalone Command Line Tools for `fbu compile`.
- A full Xcode installation selected through `xcode-select` or `FBU_DEVELOPER_DIR` for Bunlog and the recorded benchmark procedure.
- Rust for optional C versus Rust versus Femtobun comparisons. Femtobun-only Bunlog analysis does not require Rust.

The package has no runtime Python dependencies.

## Repository map

```text
femtobun/
  femtobun/              model, verifier, codec, lowering, patches, CLI
  examples/              v0, v1, and v2 JSON, canonical modules, and sample input
  tests/                 semantic, encoding, patch, native, and oracle tests
  app/                   Bunlog loopback server, exact protocol, and browser UI
  bench/clf/             practical access-log comparison and evidence
  bench/buffer/          shared-driver C/Rust/Femtobun comparison and evidence
  bench/                 historical v0 comparison
  sandbox/               macOS isolation profile and resource monitor
  SPEC.md                implemented v0, v1, and v2 language definition
  REPORT.md              historical v0 specialization report
  VERIFICATION.md        recorded verification commands and artifact hashes
```

## Current boundary

Femtobun 0.3 is a bounded domain language, not a general-purpose replacement for C or Rust. It demonstrates three results: semantic intent can enable an algorithmic rewrite, a runtime-memory graph can lower to the same machine code as hand-written C, and, on one recorded workload, a fixed parser primitive produced the smallest kernel object and the lowest observed median time among the three implementations.

The next useful milestone is a controlled agent-edit evaluation, followed by a configurable record or transaction workload. That evaluation should measure edit success, context bytes, compiler repair cycles, incidental changes, stale-edit detection, and resource-contract violations against C and Rust tooling.

The name was coined for this project. Exact-name web searches on September 2, 2026 found no established programming language called Femtobun. This is not trademark or registry clearance.

## License

Femtobun is available under the [MIT License](LICENSE).
