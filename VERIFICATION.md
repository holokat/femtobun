# Verification record

Recorded on September 2, 2026 and refreshed at 12:49 JST. This is an operator-recorded command summary, not a signed attestation.

## Current implementation and sandbox

The following suite ran through `sandbox/run` with `FBU_RUN_NATIVE_TESTS=1`:

```text
python3.13 -m unittest discover -s tests -v
Ran 30 tests in 1.079s
OK
exit 0
```

The suite compiled and loaded generic and specialized even and odd kernels. It called small boundary values and `2^32` on specialized kernels. It also covered canonical encoding, exact JSON types, structured malformed-input errors, stale patch checks, touch envelopes, graph verification, and interpreter behavior.

A separate sandboxed Python 3.9 compatibility run completed the same 30-test discovery set with the opt-in native test skipped. A five-trial benchmark smoke run at `n=1000` built and executed all seven variants under the final sandbox wrapper. Its public-path scan found no repository, user-home, package-manager, or Xcode installation paths in the generated JSON.

The final CLI smoke check compiled the checked-in module to a native object, applied the even-to-odd patch, and interpreted the resulting module at input `10`, returning `165`. All generated files stayed under the disposable sandbox work directory.

A one-byte read from a user file outside the sandbox content allowlist failed with `Operation not permitted` and exit 1. `--timeout nan` was rejected before launch with exit 2.

The supervisor was started around `/bin/sleep 37` and interrupted with Ctrl-C. It reported `supervisor received SIGINT`, returned 130, and a follow-up exact-process query found no lingering sleep process. A separate one-second wall-time test killed an observed child that had created a new session and returned 124.

Python 3.13, Rust 1.91.1, and Apple Clang 21.0.0 each launched successfully through the narrowed file-content allowlist.

## Language and agent protocol

Packing the JSON example reproduced the checked-in 63-byte module byte for byte. Its SHA-256 is:

```text
d8885d43d03adc7a3ac9130b0e5e12771625ccb5d0b36279719585c11f154669
```

Applying `examples/even_to_odd.fbp.json` produced module SHA-256 `9cd31820a28f7dec699318ba2099d25290ea7d5abcc65747c04b62543794b4e2`. Running that module with input `10` returned `165`. Its semantic diff contained one modified node, ID `20`, no additions or removals, and no interface change.

Fresh specialized C emission for the even example matched `bench/generated/femtobun_specialized.c` byte for byte.

## Benchmark artifact integrity

The public benchmark data has SHA-256:

```text
513d9435b24f29eb88e0d1529694643a1a5a8c6616a9b2bd3a71beae11301c63  bench/results.json
```

The original local capture had SHA-256 `8a1d19f637c122dc5131d9b668148dc27692aac19ce661b5df5721c048b5ab74`. The public copy replaces only repository, run-directory, Python, and home-directory path strings with stable placeholders. A structural comparison confirmed that every numeric and Boolean value is unchanged.

The 31-trial benchmark predates the last verifier and sandbox hardening changes. The even specialized C emission stayed byte-identical, so those changes do not alter the recorded benchmark kernel. The full 31-trial run was not repeated under the final sandbox revision. The current native suite and targeted safety checks were repeated under that revision.
