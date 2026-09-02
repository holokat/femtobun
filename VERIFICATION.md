# Verification record

Recorded on September 2, 2026 and updated on September 3, 2026. This is an operator-recorded command summary, not a signed attestation.

## Femtobun 0.7 test suite

The complete language suite ran through `sandbox/run` with native tests enabled:

```text
FBU_RUN_NATIVE_TESTS=1 FBU_SANDBOX_WORK_DIR="$PWD/.sandbox-work/v07-native" \
  sandbox/run --python -m unittest discover -s tests -q
Ran 123 tests in 4.173s
OK
exit 0
```

Eleven v0.7 tests cover intent parsing, normalized terminators, strict bounds, explicit semantics, deterministic graph elaboration, exact recovery, CLI round trips, and byte-for-byte reproduction of all four existing modules. Five synthesis-harness tests compile and execute known-good Femtobun, C, and Rust programs behind the same hidden checked-sum behavior and verify public-evidence sanitization. Nine v0.6 capsule tests and ten v0.5 transaction tests remain in the suite, along with the earlier wire, interpreter, native backend, benchmark, and compatibility coverage. All seven native tests ran inside the macOS sandbox rather than being skipped.

The v0.7 intent examples elaborate to the four preexisting canonical `.fbu` files byte-for-byte. Their hashes, verifier semantics, interpreter results, and generated C remain unchanged.

## Agent manipulation baseline

The recorded run used the checked-in harness at Git revision `36054b6d807f4df29f0f728dff51ca0d67b4831a`. Two Cloudflare-hosted coding models attempted the `odd-squares` and `lower-batch-limit` tasks in Femtobun, C, and Rust. Calls were sequential, temperature was zero, the seed was 4242, output was capped at 1,000 tokens, and one repair was allowed.

```text
15 model requests
$0.022077 estimated token cost

Femtobun: 3/4 final, 1/4 first attempt, 11,446 tokens
C:        4/4 final, 4/4 first attempt,  1,714 tokens
Rust:     4/4 final, 4/4 first attempt,  1,550 tokens
```

The C and Rust candidates compiled and ran inside `sandbox/run`. The Femtobun candidates passed through the checked transaction evaluator and interpreter in the same sandbox. An initial setup run was discarded because compiler access to the macOS SDK was missing from the sanitized sandbox environment. `safe_exec.py` now resolves and supplies `SDKROOT`; known-good C and Rust reference edits pass inside the sandbox.

The retained evidence file has SHA-256:

```text
e7a26311811ca821e690f7e476ed4bcea1b06a8613228f40a36ffd378e4cded6  bench/agent/results.json
```

The evidence includes model responses, usage, latency, repair diagnostics, and hidden-test summaries. A scan found no account ID, access token, or user-home path.

## Agent-written source benchmark

The retained v0.7 synthesis run used Git revision `2f5a88daf2e349fa93a5fc49eb16dedd61d931ae`. Two Cloudflare-hosted coding models generated a complete checked folder-size aggregation kernel from an English requirement in Femtobun, C, and Rust. All languages used the same exact JSON response schema, temperature, seed, two-attempt allowance, and Kimi thinking setting. Prompt tokens were recorded separately and excluded from the language-efficiency comparison.

```text
8 model requests
$0.003902 estimated token cost

Femtobun: 2/2 final, 2/2 first attempt,  14.0 mean completion tokens
C:        2/2 final, 1/2 first attempt, 366.0 mean completion tokens
Rust:     2/2 final, 1/2 first attempt, 223.5 mean completion tokens
```

Femtobun used 93.7% fewer completion tokens than Rust, the lower-token fully successful established-language result. The successful Femtobun source was 20 bytes including an optional final semicolon. It expanded to a 322-byte JSON graph projection, a 39-byte canonical module, and 1,378 bytes of generated C. Hidden checks compiled and executed every final result inside `sandbox/run`; the Femtobun analysis reported zero heap bytes and zero dynamic allocations.

This result covers one built-in semantic primitive, one practical task, and two models. It demonstrates language-level compression inside the supported domain, not general programming superiority. The retained evidence file has SHA-256:

```text
f521ccec2a679c23498207024c75412460d0857a53b97efff4c534be82242b9f  bench/synthesis/results.json
```

A recursive scan found no account ID, access token, or user-home path. Two exploratory runs were discarded before the retained design was frozen. The first led to optional final-semicolon normalization after both models produced the same unambiguous form. The second revealed and corrected an unstated C error-precedence requirement.

## Historical Femtobun 0.4 test suite

The complete language suite ran through `sandbox/run` with native tests enabled:

```text
FBU_RUN_NATIVE_TESTS=1 FBU_SANDBOX_WORK_DIR="$PWD/.sandbox-work/v04-final-native" \
  sandbox/run --python -m unittest discover -s tests -q
Ran 82 tests in 3.023s
OK
exit 0
```

The suite covers all four wire revisions, canonical round trips, strict JSON types, malformed binary input, graph types and lineage, cycles, dead nodes, stable-ID queries, atomic patch preconditions, touch envelopes, interpreter behavior, and generated C lowering.

The v3 coverage checks the exact `checked_sum(elements(input))` graph, version and opcode isolation, canonical bytes, empty and boundary inputs, sticky overflow across repeated wraps, host-value rejection, static resource analysis, structured CLI output, generated-code guards, exact two-slot writes, and child-process traps for invalid ABI inputs. The interpreter and native kernel agree across deterministic boundary and generated vectors. Compatibility tests keep the v0, v1, and v2 canonical bytes and generated C unchanged.

## Dustbun consumer application

The Dustbun suite and JavaScript syntax checks passed:

```text
python3 -m unittest discover -s apps/dustbun/tests -q
Ran 7 tests in 0.896s
OK

node --check apps/dustbun/web/app.js
node --check apps/dustbun/web/kernel.js
node --check apps/dustbun/web/files.js
exit 0
```

The suite verifies the loopback static-route allowlist, untrusted `Host` rejection, mutating-method rejection, response security headers, no-cache policy, exact content types, artifact hashes, deterministic WebAssembly rebuilding on the recorded toolchain, JavaScript filename grouping, byte formatting, largest-file selection, reduced-motion handling in source, and direct WebAssembly normal and overflow calls.

The 40-byte v3 module has SHA-256 `36ca9613b96775e9127f8716b196cc928b74e5e2057051fc13f00ed1cae50029`. On the September 3 toolchain, it emits 1,360 bytes of C and an 808-byte arm64 object. Dustbun compiles it to a 296-byte WebAssembly module with SHA-256 `61dae16b6408f2f2ea8fcd2b344577d5eabf09cd299eb71adbbfccbf3a36e0d8`. The build fixes initial linear memory at 131,072 bytes and maximum linear memory at 67,108,864 bytes. The app verifies that WebAssembly receipt before instantiation and runs boundary self-tests before processing a selection.

## Boulderbun native comparison

The two release applications and their shared test target built with Swift Package Manager:

```text
cd apps/boulderbun
swift test -c release
Executed 5 tests, with 0 failures

./build-apps.sh
Boulderbun Femtobun.app
Boulderbun Swift.app
exit 0
```

The tests verify equal normal and empty results, equal overflow rejection, and a real temporary-folder scan with nested files and largest-file ranking. Both application bundles passed ad hoc code-signing verification.

The release executable was 483,312 bytes for Boulderbun Femtobun and 476,160 bytes for Boulderbun Swift on this toolchain. These are complete SwiftUI executables, not standalone kernel sizes.

A manual side-by-side run selected the same repository folder in both applications. Each found 1,674 regular files, returned exactly 466,586,035 bytes, and produced the same largest-file order. After removing an avoidable allocation from the native bridge, the final observed UI runs reported 2.21 billion size values per second for Femtobun and 3.08 billion for Swift. This is one small-vector observation with rounded rate values, not a stable benchmark. It shows that Femtobun does not yet beat Swift on this checked-sum kernel.

The folder enumeration, metadata reads, ranking code, SwiftUI view, release build configuration, and timing harness are shared. The engine rate repeats the real selected size vector for at least 150 milliseconds. Total scan time remains sensitive to filesystem cache state and should not be used as the language comparison.

## Historical Femtobun 0.3 test suite

The complete language suite ran through `sandbox/run` with native tests enabled:

```text
FBU_RUN_NATIVE_TESTS=1 FBU_SANDBOX_WORK_DIR="$PWD/.sandbox-work/release-native-tests" \
  sandbox/run --python -m unittest discover -s tests -v
Ran 67 tests in 2.343s
OK
exit 0
```

At the v0.3 release, the suite covered the first three wire revisions, canonical round trips, strict JSON types, malformed binary input, graph types and lineage, cycles, dead nodes, stable-ID queries, atomic patch preconditions, touch envelopes, interpreter behavior, and generated C lowering.

The v2 coverage checks the full CLF grammar, LF and CRLF handling, final unterminated lines, malformed-line recovery, escapes, timestamp ranges, methods, status classes, `u64` byte-size parsing, aggregate carry, bounds, CLI behavior, canonical bytes, resource analysis, and checked patches. Twenty-one benchmark corpora and 1,000 deterministic random byte strings match an independent regex-based oracle. Native v0, v1, and v2 kernels match their interpreters. Separate child processes confirm that invalid nonzero null inputs and inputs above declared ABI bounds trap without core dumps.

## Bunlog application

The local application suite ran without native execution:

```text
python3 -m unittest discover -s app/tests -v
Ran 12 tests in 2.528s
OK

node --check app/web/app.js
exit 0
```

These tests cover `u64` bounds and exact decimal serialization, aggregate invariants, response allowlisting, refusal to run the native runner without the sandbox marker, private `0600` upload files, deletion after success, the 256 MiB request limit, one-upload concurrency, untrusted `Host` and `Origin` rejection, and static-path traversal rejection.

Both application modes were then exercised with `examples/apache_common.log`. The Femtobun-only path compiled and ran only the Femtobun kernel. Comparison mode compiled and ran Femtobun, C, and Rust inside `sandbox/run`, calibrated 780,336 passes for the 86-byte sample, and returned identical aggregates. The API reported one valid GET, one 2xx response, and 2,326 known response bytes. No `upload-*.log` file remained afterward.

A manual Brave browser pass verified file selection, engine selection, disabled and busy states, exact aggregate rendering through JavaScript `BigInt`, calibrated time-per-pass and throughput rows, completion messaging, and the final desktop layout. Interface labels use sentence case, with uppercase retained only for HTTP method acronyms and status-class notation.

## Canonical modules and CLI

The four checked-in canonical modules have these identities:

```text
v0 range module:   63 bytes  d8885d43d03adc7a3ac9130b0e5e12771625ccb5d0b36279719585c11f154669
v1 buffer module:  69 bytes  1be409a6f07a31012bcfac6640467628faffd04420076b1eee7c3f6577580ae2
v2 CLF module:     38 bytes  fba425a9a4d6a9b883ca11211843a671521477272ad72c89a162eadce10b5313
v3 checked sum:    40 bytes  36ca9613b96775e9127f8716b196cc928b74e5e2057051fc13f00ed1cae50029
```

`verify`, `run-buffer`, and `analyze` succeeded on the v3 module. Analysis reported one `O(n)` input pass, zero dynamic allocations, zero kernel heap bytes, a 4,194,304-item and 33,554,432-byte external input limit, and a caller-owned 16-byte result buffer aligned to eight bytes. The sample values returned `49` with overflow `0`.

`verify`, `run-bytes`, and `analyze` still succeed on the v2 module. Its analysis reports one `O(n)` input pass, zero dynamic allocations, zero kernel heap bytes, a 268,435,456-byte external input limit, and a caller-owned 128-byte result buffer aligned to eight bytes.

The existing v1 sample still returns `336`. Applying `examples/buffer_even_to_odd.fbp.json` still changes node `20` only and preserves the public interface.

## Practical access-log benchmark

The final recorded comparison ran as one Python process under `sandbox/run`:

```text
FBU_SANDBOX_WORK_DIR="$PWD/.sandbox-work/clf-final-v2" \
  sandbox/run --python bench/clf/run.py \
  --trials 31 --file-trials 31 --target-ms 200 --rss-runs 5
exit 0
```

Femtobun, C, Rust, and the independent Python oracle returned the same sixteen-value summary for the 205,242,368-byte NASA trace:

```text
[1891715, 1891674, 41, 38695973491, 0, 19686, 0, 1701534,
 179200, 10864, 76, 0, 1887609, 3952, 111, 2]
```

The in-memory medians were 179.465 ms for Femtobun, 200.915 ms for C, and 208.169 ms for Rust. Fresh-process medians were 193.068 ms, 217.812 ms, and 224.593 ms. Femtobun's observed median time was 10.68% lower than C in the in-memory track and 11.36% lower in the fresh-process track. The empirical ranges overlap, so this is not a significance result or general language ranking.

The checked-in evidence file has SHA-256:

```text
8d5c655b3683ca7aca89567d486ef22a2b2f852d3d376ed08a0b0b06ea13bc40  bench/clf/results.json
```

It contains 31 in-memory and 31 fresh-process samples per variant, five RSS observations per variant, build commands, compiler records, source and artifact hashes, object section output, disassembly, timing-scope definitions, and sanitized dataset paths. A recursive scan found no user-home, repository, Xcode, Cargo, Rustup, temporary-run, or custom-dataset absolute path.

## Runtime-buffer benchmark

The v0.2 control remains reproducible. Its C and Femtobun kernels compiled to identical 744-byte objects with SHA-256 `09b8f3e9aae8c7cb4eee4e1231527fed2b70d1ebc0d75b5c88f81d20555078ce`. Recorded medians were 501,999 ns for C, 504,230 ns for Femtobun, and 505,242 ns for Rust. That evidence supports equivalent native generation on one workload, not a speed advantage.

The retained evidence file has SHA-256:

```text
28c838442a5500154acef5870d4d3d18d49f725bd54373e8dad93da09e266057  bench/buffer/results.json
```

## Isolation boundary

The macOS sandbox denies network access and confines writes to the selected work directory. The supervisor applies CPU, wall-time, memory, file-size, descriptor, process, and core-dump limits. It passes a sanitized environment and an exact work-root marker to application runners. Bunlog sets the sandbox's own wall timeout to 150 seconds and waits up to 180 seconds, allowing the supervisor to terminate descendants before the outer server timeout.

This process sandbox shares the host kernel. It reduces risk from mistakes in this reviewed project but does not replace a hardware-backed VM for hostile compiler inputs or unreviewed native code.

## Historical v0 evidence

The original range-specialization benchmark remains in `bench/results.json` and [REPORT.md](REPORT.md). Its public JSON SHA-256 is `513d9435b24f29eb88e0d1529694643a1a5a8c6616a9b2bd3a71beae11301c63`. Version 0.5 preserves the earlier canonical modules, semantics, and generated C.
