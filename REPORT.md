# Femtobun v0 report

This is the historical range-specialization report. Femtobun's current consumer examples include Dustbun in [apps/dustbun/README.md](apps/dustbun/README.md) and Boulderbun in [apps/boulderbun/README.md](apps/boulderbun/README.md). The retained practical performance measurement remains the v0.3 real-data access-log analyzer in [bench/clf/README.md](bench/clf/README.md), and the v0.2 runtime-buffer control remains in [bench/buffer/README.md](bench/buffer/README.md).

## Result

Femtobun v0 is implemented, tested, sandboxed, and benchmarked. Its canonical source is a 63-byte typed graph. The compiler verifies the structural and input-bound preconditions for one reduction family, applies a preimplemented closed-form rewrite, and emits a native function with zero language-managed heap allocation.

The name was coined for this project. Exact-name web searches on September 2, 2026 found no established programming language called Femtobun. This is a best-effort naming check, not trademark or registry clearance. The design combines known compiler ideas in a new implementation and makes no world-first claim for the individual mechanisms.

At dynamic `n=2,000,000`, the specialized Femtobun program recorded a median 2.331 internally timed harness nanoseconds per invocation across 31 trials. The Clang `-O3` C loop recorded 318,443 ns in the same harness. The measured ratio was 136,611×.

The hand-written closed-form C oracle recorded 2.309 ns. Its measured throughput was 0.935% higher, equivalently its time per invocation was 0.926% lower. This small observed gap has no effect-size interval and should not be treated as a stable population difference. Femtobun did not beat the C oracle. It recognized the exact graph shape and selected a preimplemented identity without requiring the module to spell out that identity.

## Measured table

Workload: sum the squares of every even unsigned integer in `[0, n)`, with a `u64` wrapping result and `n <= 2^32`.

| Implementation | Median harness ns/invocation | Empirical p05 to p95 ns | Speed vs C loop | Peak RSS bytes | Main artifact bytes | Authored or canonical bytes |
|---|---:|---:|---:|---:|---:|---:|
| Femtobun specialized | 2.331 | 2.317 to 2.374 | 136,611× | 1,753,088 | 33,912 | 63 |
| C formula oracle | 2.309 | 2.285 to 2.349 | 137,888× | 1,736,704 | 33,912 | 286 |
| Rust loop | 317,675 | 314,990 to 324,265 | 1.002× | 1,933,312 | 354,176 | 1,307 |
| Femtobun rule disabled | 317,737 | 314,856 to 327,285 | 1.002× | 1,753,088 | 33,920 | 63 |
| C loop | 318,443 | 313,925 to 321,780 | 1.000× | 1,753,088 | 33,912 | 310 |
| Swift loop | 319,308 | 314,617 to 324,420 | 0.997× | 6,127,616 | 60,264 | 1,087 |
| Python loop | 86,837,958 | 84,047,521 to 92,045,250 | 0.00367× | 14,483,456 | See note | 1,386 |

The artifact column measures each main file, not a deployed dependency closure. This limitation applies to every dynamically linked executable. The Python field is the 34,640-byte interpreter launcher and is especially unsuitable for a language artifact comparison. The table uses internal harness timing; Python's median external process-completion time was 286.282 ms, compared with 86.838 ms inside its timer.

## What produced the speed difference

The input remains dynamic at runtime. The `.fbu` program preserves these operations as a semantic graph:

```text
range(n) -> parity(even) -> square -> filter -> sum(wrap_u64)
```

The `n <= 2^32` contract ensures that each square fits in `u64`. After matching the exact graph, the compiler applies this hard-coded rule for `n > 0`:

```text
q = floor((n - 1) / 2)
result = 4q(q + 1)(2q + 1) / 6 mod 2^64
```

The generated C uses `__uint128_t` intermediates and a runtime input-bound check. Operator inspection during the original run found straight-line AArch64 code with no loop, while the C baseline retained a loop with multiply-accumulate instructions. Those disassemblies were not retained. Disabling the Femtobun rewrite produced 317,737 ns, close to the C and Rust loop measurements. Together with correctness spot checks, that control supports the conclusion that the measured gap came from the rewrite rather than erased work. It is not a proof over the full `u32` input domain.

## Method

- Host: Apple M2 Max, 12 logical CPUs, 64 GB, `arm64`.
- Host OS: macOS 27.0 build `26A5416b`, a beta build.
- Pinned native toolchain: Xcode 26.6, SDK 26.5, Apple Clang 21.0.0, Swift 6.3.3.
- Rust: 1.91.1. Python: 3.13.14.
- Native C and Femtobun code: `-O3`.
- Rust: `opt-level=3`, wrapping arithmetic, panic abort, one codegen unit, stripped symbols.
- Swift: `-Ounchecked` with explicit wrapping operators.
- Input: `n=2,000,000` read at runtime.
- Correctness: seven input values checked against the closed-form oracle for all seven implementations.
- At the time of the v0 run, verification comprised 30 sandboxed tests, including native compilation and calls for generic and specialized even and odd kernels at small boundaries and the declared maximum where the specialized path is practical.
- Trials: 31 per implementation, interleaved in seeded random order.
- Trial calibration: a target of at least 75 ms of internally timed harness work. Median trial durations ranged from 76 to 148 ms after integer repetition calibration. Python used one invocation per sample.
- Timed scope: argument selection, function-call overhead, loop control, checksum mixing, and the kernel are all inside the internal timer. Native variants cycle through `n` to `n+15`. Python's one-invocation samples time only `n`.
- Work preservation: the result is folded into a printed checksum. The reported p05 and p95 values are empirical trial percentiles, not confidence intervals.
- Memory: one calibrated `/usr/bin/time -l` peak-RSS run per implementation.
- Execution: macOS sandbox with network denied, writes confined to a disposable directory, 60 CPU seconds per process, a 512 MB per-file ceiling, original-process-group monitoring, a sampled 4 GB aggregate RSS ceiling, and a five-minute wall timeout. The current wrapper additionally tracks descendants it observes and restricts readable file contents.
- Toolchain caveat: operator inspection during the original run found different minimum deployment targets in the Mach-O load commands, C at macOS 26.5, Rust at 11.0, and Swift at 28.0. That inspection output was not retained, and target CPU settings were not normalized.

[bench/results.json](bench/results.json) contains commands, first-line compiler versions, sanitized paths, raw samples, correctness outputs, compile timings, RSS observations, and summary main-file sizes. It does not contain source hashes, the Xcode build number, SDK path, target triples, object and text-section sizes, disassembly, the sandbox invocation, or raw `/usr/bin/time` output. Those omissions limit independent reproduction from that file alone. [VERIFICATION.md](VERIFICATION.md) retains an operator-recorded summary of the final sandbox, native, canonicalization, and patch checks.

## Code size and memory

The specialized Femtobun and C formula main Mach-O files were both 33,912 bytes. The shared driver, linker, and Mach-O alignment dominate that equality. Their single peak-RSS observations differed by 16,384 bytes in this run.

Operator inspection during the original run measured a 632-byte Femtobun kernel object with 116 bytes of machine-code text. The C loop object was also 632 bytes with 116 bytes of text. The C formula object was 616 bytes with 100 bytes of text. The object files and inspection output were not retained. Femtobun's runtime bound check and trap account for its extra instructions relative to the unchecked C formula.

The canonical Femtobun program was 63 bytes. The kernel-only C loop source was 310 bytes, so that specifically scoped file comparison is 4.92×. The 1,307-byte Rust, 1,087-byte Swift, and 1,386-byte Python rows include whole harnesses and are not comparable source-size claims. Femtobun's JSON debug projection was 627 bytes and is excluded from the canonical-size claim.

The kernel declares zero heap bytes and performs no allocation. Whole-process RSS includes the loader, shared libraries, stack, and code pages, so the language cannot promise a 0-byte process.

## Compile time

The 0.217 ms observation measures only in-process `emit_c` after Python startup, imports, decoding, verification, and analysis setup. It is not a full frontend or end-to-end compile time and is not directly comparable with the Clang subprocess. Clang took 22.913 ms to compile the generated object and 28.888 ms to link it. The C loop took 20.474 ms to compile and 30.054 ms to link. These are warm-cache local observations rather than cold build benchmarks.

## Agent manipulation result

V0 includes the mechanics needed for controlled agent edits:

- stable numeric node IDs;
- deterministic binary serialization and SHA-256 identity;
- dependency slices rooted at a requested node;
- structured diagnostic codes and node addresses;
- semantic diffs keyed by node ID;
- atomic patches with exact-base and exact-old-value checks;
- patch envelopes that freeze the interface and restrict touched nodes.

The included patch changes parity by editing node `20` only. The semantic diff reports one modified node, zero added nodes, zero removed nodes, and an unchanged interface. Tests confirm rejection of stale field values, stale module hashes, dead nodes, cycles, invalid types, and out-of-envelope edits.

This demonstrates precise manipulation. It does not establish that Femtobun is already the best language for agents. A defensible ranking needs a controlled edit corpus that compares Femtobun binary patches, Femtobun JSON edits, and established language tooling with the same models. Useful metrics include success rate, context bytes, compiler iterations, incidental edits, stale-edit detection, semantic merge conflicts, and resource-contract violations.

## Safety result

No generated native code ran before the initial sandbox was validated. The sandbox caught two setup issues during the smoke build: a missing SDK root and Swift's attempt to use a system module cache. The cache write was denied and redirected into the disposable directory. The five-trial native smoke test then passed before the full run began.

Before the isolation request, the Python verifier, interpreter on input `10`, CLI, and initial unit tests ran directly on the host. No compiled Femtobun or comparison executable ran at that stage. Native execution began only after the sandbox passed its `/usr/bin/true` check and the unit tests passed inside it. Two later host-side tooling checks compiled Python syntax and printed CLI help. Neither loaded a Femtobun module nor ran a generated or comparison executable.

The current wrapper restricts file-content reads to the project, disposable work directory, selected Python runtime, active Xcode developer directory, Cargo binary directory, Rust toolchains plus Rustup settings and update hashes, and required operating-system paths. A denial check against a file elsewhere in the user profile passed. It still permits global filename metadata and broad Mach service lookup. Its memory ceiling is sampled rather than a kernel-enforced aggregate limit, its file-size limit is per file, and an immediately reparented child that changes process group before observation could evade the external monitor. Inherited CPU, file, descriptor, and launch-time user-process limits remain in force for descendants. Supervisor signals and unexpected exceptions trigger cleanup of the original process group and observed descendants.

The sandbox reduces practical risk from accidental writes, network access, infinite loops, process growth, memory growth, and oversized output. It shares the host kernel and cannot contain a kernel vulnerability. A hardware-backed VM remains the stronger boundary for hostile compiler inputs or unreviewed third-party native code.

## What can be claimed

- Femtobun changed this bounded dynamic reduction from a loop whose work grows with `n` into a fixed machine-instruction sequence.
- It beat this source-level optimized C loop by 136,611× on the recorded host and input, an algorithmic comparison rather than a general language-speed result.
- Its observed throughput was 0.935% below the hand-written closed-form C oracle, with no interval supporting a stable difference.
- With specialization disabled, its generated loop matched C and Rust.
- Its canonical module was 4.92× smaller than the C loop source.
- Its kernel used zero language-managed heap allocation.
- Its main executable size equaled C's and its single peak-RSS observation was close on this run.
- Its stable-ID patch changed one semantic node and preserved the interface.

## What cannot be claimed

- Universal superiority over optimized C, Rust, Zig, C++, assembly, or domain libraries.
- A speed advantage when those baselines use the same formula.
- Exact process RSS, energy, latency, or native artifact size on another machine.
- Cross-platform results from one Apple Silicon host.
- A publishable language ranking from a macOS beta host with no core pinning.
- Best agent manipulation without a controlled model evaluation.
- General-purpose language status from one reduction family.

## Original next build sequence

1. Completed in v0.2: add a bounded buffer map, filter, and reduce pipeline whose benchmark reads runtime memory.
2. Add a second algorithmic primitive, such as static parse and route, with an equally optimized C control.
3. Implement fixed arrays, bounded spans, records, variants, results, and structured SSA.
4. Add fixed-capacity regions, affine ownership, explicit borrows, and computed storage bounds.
5. Add a versioned JSONL query server with reverse uses, type, effect, layout, and resource queries.
6. Add patch-local IDs, semantic rebase, concurrent merge tests, and binary `.fbp` encoding.
7. Add LLVM IR and direct AArch64 backends after semantics stabilize.
8. Run a controlled agent-edit evaluation against Rust and C structural tooling.
9. Repeat performance work on stable AArch64 and x86-64 hosts with GCC, Zig, counters, and energy instrumentation.

Femtobun is a credible seed: one real compiler, one checked graph format, one controlled agent edit path, and one measured algorithmic win with a closed-form C oracle disclosed beside it.
