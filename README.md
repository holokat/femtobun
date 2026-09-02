# Femtobun

Femtobun is a small programming-language experiment built for software agents. Its programs are compact typed graphs with stable numeric IDs, deterministic binary encoding, checked patches, explicit resource contracts, and native lowering through Clang. JSON exists as a readable inspection format, but formatting and key order carry no meaning.

Version 0.2 adds a usable runtime-buffer program. It accepts a caller-owned array of `u64` values, keeps the even values, squares them with wrapping arithmetic, and returns their wrapping sum:

```text
sum(filter(square(elements(values)), parity(elements(values), 0)))
```

The compiler fuses that graph into one loop. The native kernel reads the input once, allocates no memory, creates no intermediate arrays, and has this ABI:

```c
uint64_t kernel(const uint64_t *data, uint64_t len);
```

## Measured result

The checked-in v0.2 benchmark processes 2,000,000 runtime-generated values per call on an Apple M2 Max. It uses the same driver, buffer contents, timer, repetition count, and checksum for Femtobun, C, and Rust.

| Kernel | Median time per call | Empirical p05 to p95 | Relative to C |
|---|---:|---:|---:|
| C | 501,999 ns | 495,210 to 520,969 ns | 1.0000× |
| Femtobun | 504,230 ns | 495,371 to 521,530 ns | 0.9956× |
| Rust | 505,242 ns | 498,477 to 518,737 ns | 0.9936× |

Femtobun and C compiled to the exact same 744-byte kernel object with the same SHA-256. Their small timing difference cannot come from different kernel instructions and is consistent with measurement variation. On this workload and host, the two source paths reached the same native kernel. This does not show a wide speed advantage.

The canonical Femtobun module is 69 bytes. The equivalent kernel-only C and Rust sources are 546 and 552 bytes. Those are different representation layers, so this is a code-representation comparison, not a deployed-size claim. Process RSS was about 17.8 MB for all three variants, including the 16 MB caller buffer. Each kernel performs zero dynamic allocations.

[bench/buffer/README.md](bench/buffer/README.md) explains the method and limitations. [bench/buffer/results.json](bench/buffer/results.json) contains all 31 raw samples, five RSS observations per variant, build commands, hashes, section sizes, and retained disassembly.

Femtobun v0 remains available as a historical algorithmic-specialization experiment. Its 63-byte range program recognized a closed-form identity and ran 136,611× faster than a C traversal at `n=2,000,000`. It matched, but did not beat, hand-written C using the same identity. See [REPORT.md](REPORT.md). Version 0.2 preserves the v0 module bytes, hash, semantics, and generated C.

## Why agents get a different interface

Agents do not need to edit source text. They can address semantic objects directly and ask the toolchain to reject stale or over-broad changes.

- Stable numeric IDs identify inputs and graph nodes.
- Canonical `.fbu` bytes give every valid module one exact SHA-256 identity.
- `inspect --node ID` returns only the requested dependency slice.
- `analyze` reports bounds, passes, allocation, complexity, ABI, and selected lowering.
- `.fbp.json` patches carry an exact base hash and expected old values.
- Patch envelopes can freeze the public interface and restrict touched node IDs.
- `diff` reports semantic changes by ID instead of comparing formatting.
- Structured error codes give agents a repair target.

The included buffer patch changes parity from even to odd by modifying node `20` only. The tool verifies the complete proposed module before it writes the result. This is a concrete agent-edit protocol, not evidence that Femtobun already beats every established language in an agent evaluation.

## Safe quick start

Python-only verification and interpretation cannot execute generated native code:

```sh
python3 -m unittest discover -s tests -v
./fbu verify examples/sum_even_buffer_squares.fbu
./fbu run-buffer \
  examples/sum_even_buffer_squares.fbu \
  examples/sample_values.json
```

The sample returns `336`.

On macOS, run native compilation and calls through the included sandbox:

```sh
FBU_RUN_NATIVE_TESTS=1 sandbox/run \
  --python -m unittest discover -s tests -v
```

Inspect the resource contract and emit reviewed C inside the sandbox:

```sh
sandbox/run ./fbu analyze examples/sum_even_buffer_squares.fbu
sandbox/run ./fbu emit-c \
  examples/sum_even_buffer_squares.fbu \
  .sandbox-work/run/buffer.c
```

Apply the stable-ID parity patch:

```sh
sandbox/run ./fbu apply \
  examples/sum_even_buffer_squares.fbu \
  examples/buffer_even_to_odd.fbp.json \
  .sandbox-work/run/sum_odd_buffer_squares.fbu
```

Reproduce the full buffer comparison:

```sh
FBU_SANDBOX_WORK_DIR="$PWD/.sandbox-work/buffer-benchmark" \
  sandbox/run --python bench/buffer/run.py \
  --work-dir .sandbox-work/buffer-benchmark/runs \
  --output .sandbox-work/buffer-benchmark/results.json
```

The sandbox denies network access, confines writes to its disposable work directory, disables core dumps, and imposes CPU, memory, process, descriptor, file-size, and wall-time limits. It is suitable for this reviewed repository and accidental compiler failures. It shares the macOS kernel and is not a VM or a boundary for hostile native code. See [sandbox/README.md](sandbox/README.md).

## Requirements

- Python 3.9 or newer for the verifier, interpreter, graph tools, and tests.
- macOS for `sandbox/run` and the recorded benchmark procedure.
- Xcode command-line tools or Xcode for native C compilation.
- Rust for the C versus Rust versus Femtobun buffer comparison.

The package has no runtime Python dependencies.

## Repository map

```text
femtobun/
  femtobun/              model, verifier, codec, lowering, patches, CLI
  examples/              v0 and v1 JSON, canonical modules, checked patches
  tests/                 semantic, encoding, patch, native, and oracle tests
  bench/buffer/          shared-driver C/Rust/Femtobun comparison and evidence
  bench/                 historical v0 comparison
  sandbox/               macOS isolation profile and resource monitor
  SPEC.md                implemented v0 and v0.2 language definition
  REPORT.md              historical v0 specialization report
  VERIFICATION.md        recorded verification commands and artifact hashes
```

## Current boundary

Femtobun 0.2 is a bounded reduction language, not a general-purpose replacement for C or Rust. It now demonstrates two separate ideas: high-level intent can enable an algorithmic rewrite, and a runtime-memory graph can lower to the same machine code as hand-written C.

The next useful milestone is a controlled agent-edit evaluation, followed by a second runtime primitive with records or tagged results. That work should measure edit success, context bytes, compiler repair cycles, incidental changes, and stale-edit detection against C and Rust tooling.

The name was coined for this project. Exact-name web searches on September 2, 2026 found no established programming language called Femtobun. This is not trademark or registry clearance.

## License

Femtobun is available under the [MIT License](LICENSE).
