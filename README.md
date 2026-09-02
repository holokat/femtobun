# Femtobun

Femtobun is a working experiment in agent-native programming. Its canonical program is a compact typed graph with stable numeric IDs. Agents inspect and patch graph nodes through structured commands. Humans can use JSON as a debug view. JSON formatting, key order, and node-record order carry no semantics. The explicit `program_id` and input name remain part of canonical identity, while graph references use numeric IDs rather than source-level names.

The name is newly coined for this project. Exact-name web searches on September 2, 2026 found no established programming language called Femtobun. That search is not trademark or registry clearance. Stable-ID graphs, SSA, effects, regions, and structural patches all have precedents. This implementation combines them around an agent-first interface without claiming that every individual mechanism is new.

The v0 compiler recognizes one useful reduction family and emits native code through Clang. On the included Apple M2 Max experiment, the 63-byte Femtobun module computed the sum of the squares of even integers below a dynamic `n` in a median 2.331 internally timed harness nanoseconds per invocation. The optimized C loop took 318,443 ns at `n=2,000,000`, a measured 136,611× difference. A hand-written closed-form C oracle took 2.309 ns in the same harness.

That result applies to this reduction, harness, and machine. Femtobun won by applying a preimplemented closed-form identity after checking an exact graph shape and input bound. It changed a traversal whose work grows with `n` into a fixed machine-instruction sequence. It did not beat the C oracle that used the same identity.

## What exists

- A deterministic `.fbu` binary encoding with five graph opcodes.
- A verifier with structured error codes, type checks, reference checks, cycle checks, stream-lineage checks, and dead-node rejection.
- A reference interpreter.
- A specialization rule for even and odd square sums over bounded ranges.
- A C11-mode bootstrap backend using Clang/GCC extensions that produces a native function with no Femtobun runtime or heap allocation.
- Stable-ID dependency slices and semantic diffs.
- Atomic `.fbp.json` patches with whole-module and field-level preconditions.
- Patch envelopes that freeze the public interface and restrict touched node IDs.
- Equivalent C, Rust, Swift, and Python benchmark programs.
- A macOS sandbox wrapper with no network access, restricted file contents and writes, inherited process and file limits, observed-descendant RSS monitoring, and a wall timeout.
- Thirty tests, including opt-in native compilation and boundary calls, plus 31 raw benchmark samples per implementation.

## Read this first

- [REPORT.md](REPORT.md) gives the result, method, caveats, and next decisions.
- [SPEC.md](SPEC.md) defines the implemented v0 semantics and binary format.
- [RESEARCH.md](RESEARCH.md) explains why C is the mandatory baseline and why no language wins every resource metric.
- [VERIFICATION.md](VERIFICATION.md) records the final sandbox, native, canonicalization, and patch checks.
- [bench/results.json](bench/results.json) contains raw samples, build commands, first-line compiler versions, correctness outputs, summary timings, RSS observations, sanitized artifact paths, and main-file sizes.

## Requirements

- Python 3.9 or newer for the verifier, interpreter, graph tools, and tests.
- macOS for the optional `sandbox/run` isolation wrapper.
- Xcode command-line tools or Xcode for native compilation.
- Rust and Swift toolchains for the full cross-language benchmark.

## Safe quick start

Run the core suite directly on any supported Python platform:

```sh
python3 -m unittest discover -s tests -v
```

On macOS, the short `sandbox/run` wrapper runs reviewed commands without network access and confines writes to `.sandbox-work/run`. It discovers the active Python and Xcode installations. Inspect and analyze the checked-in module with:

```sh
sandbox/run ./fbu verify examples/sum_even_squares.fbu
sandbox/run ./fbu inspect examples/sum_even_squares.fbu --node 50
sandbox/run ./fbu analyze examples/sum_even_squares.fbu
```

Run the native compiler-and-call checks inside the sandbox with:

```sh
FBU_RUN_NATIVE_TESTS=1 sandbox/run --python -m unittest discover -s tests -v
```

Apply the stable-ID patch that changes even numbers to odd numbers:

```sh
sandbox/run ./fbu apply \
  examples/sum_even_squares.fbu \
  examples/even_to_odd.fbp.json \
  .sandbox-work/run/sum_odd_squares.fbu
```

Run the full comparison on macOS with Clang, Rust, and Swift available:

```sh
sandbox/run --python bench/run.py --work-dir .sandbox-work/run/benchmark
```

The benchmark script creates a fresh run directory and never deletes an earlier run. See [sandbox/README.md](sandbox/README.md) for the isolation boundary. This sandbox is suitable for the reviewed code in this repository and accidental compiler failures. It is not a virtual machine or a hard boundary for hostile native code.

## Repository map

```text
femtobun/
  femtobun/              verifier, codec, lowering, patches, CLI
  examples/              JSON projection, 63-byte module, patch
  tests/                 verifier and transformation tests
  bench/                 comparison sources, runner, raw results
  sandbox/               restricted execution profile and monitor
  README.md              entry point
  RESEARCH.md            existing-language assessment
  SPEC.md                implemented language definition
  REPORT.md              measured result and interpretation
  VERIFICATION.md        final operator-recorded checks
```

## Current boundary

V0 is a small reduction language, not a general-purpose replacement for C or Rust. It establishes four pieces that can grow independently: canonical machine-editable code, checked graph rewrites, explicit resource contracts, and semantics strong enough for algorithmic specialization. The next milestone is a bounded buffer pipeline that cannot use a closed-form shortcut, followed by regions, records, variants, structured SSA, and a direct native backend.

## License

Femtobun is available under the [MIT License](LICENSE).
