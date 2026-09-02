# Verification record

Recorded on September 2, 2026. This is an operator-recorded command summary, not a signed attestation.

## Femtobun 0.2 test suite

The complete suite ran through `sandbox/run` with native tests enabled:

```text
FBU_RUN_NATIVE_TESTS=1 sandbox/run --python -m unittest discover -s tests -v
Ran 46 tests in 1.856s
OK
exit 0
```

The suite covers both wire revisions, canonical round trips, exact JSON types, malformed binary input, graph types and lineage, cycles, dead nodes, stable-ID queries, atomic patch preconditions, touch envelopes, interpreter behavior, independent benchmark-oracle logic, and generated C lowering.

Native tests compiled and loaded v0 range kernels and the v1 buffer kernel inside the sandbox. They compared valid calls with the interpreter. Two child processes deliberately violated the v1 ABI. A null pointer with `len=1` and a valid pointer with `len=max_items+1` both terminated by signal. Core dumps were disabled.

## Canonical modules and CLI

Packing `examples/sum_even_buffer_squares.json` reproduced the checked-in v1 module byte for byte:

```text
69 bytes
1be409a6f07a31012bcfac6640467628faffd04420076b1eee7c3f6577580ae2
```

The existing v0 module also remains byte-identical after decoding and encoding:

```text
63 bytes
d8885d43d03adc7a3ac9130b0e5e12771625ccb5d0b36279719585c11f154669
```

`run-buffer` evaluated `[3, 4, 5, 8, 13, 16]` and returned `336`. `analyze` reported one input pass, `O(n)` time, zero kernel heap bytes, zero dynamic allocations, a maximum of 4,194,304 elements, and at most 33,554,432 bytes of caller-owned input.

Applying `examples/buffer_even_to_odd.fbp.json` produced SHA-256 `1f53115c5e88fcd020fcc97a3966e322d035e61615f3a76cfdbbad9a24783cf6`. The semantic diff contained one modified node, ID `20`, no additions or removals, and no interface change.

Fresh C emission with symbol `bench_kernel` matched `bench/buffer/generated/femtobun_buffer.c` byte for byte. That file is 626 bytes with SHA-256 `097f58486681232bade13e2b658b9de43f2c87afe23ac0b7ccb245a52699d4ee`.

## Runtime-buffer benchmark

The full comparison ran as one Python process under `sandbox/run`:

```text
n=2,000,000
31 process-level timing trials per variant
256 kernel calls per trial
75 ms calibration target
5 fresh-process RSS observations per variant
```

Femtobun, C, and Rust used the same C driver, allocation procedure, deterministic SplitMix64 dataset, 16 overlapping views, timer, checksum, and repetition count. A separate Python implementation reproduced the generator, input digest, all view results, even-element count, and final timed checksum. Thirteen boundary and tail lengths were checked before timing.

All 31 timed payloads from all three variants matched this reference:

```text
input digest: 7009746913363961171
even elements: 999374
first-view result: 15363540845336895980
timed checksum: 13912520130693093546
```

The medians were 501,999 ns per call for C, 504,230 ns for Femtobun, and 505,242 ns for Rust. The Femtobun and C kernel objects were both 744 bytes with identical SHA-256 `09b8f3e9aae8c7cb4eee4e1231527fed2b70d1ebc0d75b5c88f81d20555078ce`. Retained disassembly shows runtime loads and the loop in every variant.

The checked-in evidence file has SHA-256:

```text
28c838442a5500154acef5870d4d3d18d49f725bd54373e8dad93da09e266057  bench/buffer/results.json
```

It contains 31 raw samples per variant, five RSS observations per variant, build commands, compiler versions, source and artifact hashes, object section output, and disassembly. A path scan found no repository, user-home, Cargo, Rustup, or Xcode installation path. Local paths were replaced with `$REPO`, `$RUN_DIR`, `$HOME`, `$RUSTC`, `$PYTHON`, and `$DEVELOPER_DIR` without changing measured values.

## Isolation boundary

The macOS sandbox denied network access and allowed writes only in the selected `.sandbox-work` child. The supervisor imposed a 60-second CPU limit per process, a sampled 4 GiB aggregate resident-memory ceiling for observed descendants, a 512 MiB per-file limit, 128 open files, 128 monitored processes, no core dumps, and a five-minute wall timeout.

The test and benchmark runs completed within those limits. This process sandbox shares the host kernel. It lowers the risk of accidental compiler and native-code failures but does not replace a hardware-backed VM for hostile inputs.

## Historical v0 evidence

The original range-specialization benchmark remains in `bench/results.json` and [REPORT.md](REPORT.md). Its public JSON SHA-256 is `513d9435b24f29eb88e0d1529694643a1a5a8c6616a9b2bd3a71beae11301c63`. Version 0.2 preserves the canonical v0 module and emitted specialized C that produced that result.
