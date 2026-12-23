# Femtobun 0.7 specification

The [retained scene extension](examples/scenes/README.md) defines the scene grammar, update contract and Metal bindings. The [field graph extension](examples/fields/README.md) has its own grammar and floating-point host contract. The integer module contracts below apply to the four binary revisions.

## Status and scope

This document defines the implementation in this repository. Femtobun 0.7 is a bounded domain language with one canonical intent source schema, four compatible wire revisions, and two versioned agent-manipulation protocols:

- `femtobun.intent/0` lets an agent describe a complete supported program in one canonical ASCII line.

- `femtobun.ir/0` accepts one bounded scalar `u64` and reduces a generated range.
- `femtobun.ir/1` accepts one caller-owned buffer of `u64` values and reduces its elements.
- `femtobun.ir/2` accepts one caller-owned byte buffer and summarizes Apache Common Log Format records.
- `femtobun.ir/3` accepts one caller-owned buffer of `u64` values and returns a checked sum.

Revisions 0 and 1 support one exact five-node map, filter, and reduce graph. Revisions 2 and 3 each support one exact two-node graph. The narrow scope keeps verification, interpretation, compilation, resource analysis, binary encoding, and checked agent edits small enough to audit without third-party packages.

Femtobun uses three program representations:

- `.fbi` is canonical agent-written intent source for the supported program families.
- `.fbu` is the canonical binary consumed by the compiler.
- JSON is an import, inspection, and debugging projection.

JSON whitespace, key order, and node-record order have no semantic value. Program identity includes `program_id`, input metadata, stable IDs, graph semantics, bounds, and the fixed contract.

## Design goals

1. Give semantic objects stable numeric addresses for agent queries and edits.
2. Make every valid program serialize to one small byte sequence.
3. State arithmetic, effects, input bounds, and allocation behavior explicitly.
4. Reject hidden allocation, dynamic dispatch, exceptions, and undefined arithmetic.
5. Preserve enough intent for checked fusion and algorithmic specialization.
6. Produce a native kernel with no resident Femtobun runtime.
7. Preserve all valid earlier bytes and behavior when adding a wire revision.
8. Let agents discover, inspect, constrain, preview, record, and reverse changes through structured data.
9. Make agents state application semantics while the compiler generates graph structure and contracts.

## Intent source and elaboration

`femtobun.intent/0` is the preferred from-scratch source form for agents. It is one ASCII line with lowercase words, canonical unsigned decimal integers, and exactly one space between tokens. One optional final semicolon and one optional final line feed are accepted and normalized away. Signs, digit separators, leading zeroes, tabs, comments, extra lines, implicit defaults, and unknown tokens are rejected.

The complete grammar is:

```text
checked_sum LIMIT
clf_summary LIMIT
sum_squares range|values even|odd LIMIT
```

Limits retain the corresponding verified IR bounds. `checked_sum` and `sum_squares values` accept at most `2^24` elements, `clf_summary` accepts at most `2^29` bytes, and `sum_squares range` accepts an exclusive upper bound at most `2^32`.

`build SOURCE OUTPUT` parses `.fbi`, generates a complete typed graph, verifies it, and writes canonical `.fbu`. `source MODULE` recovers intent only when the module exactly equals the compiler's canonical expansion. Custom metadata or graph changes are not silently discarded.

Elaboration supplies the program ID, input kind, input name, stable IDs, node graph, output ID, determinism, empty effect set, zero-heap contract, and wrapping arithmetic contract. There are no agent-selectable shortcuts for those fields. The four checked-in `.fbi` examples expand byte-for-byte to the preexisting canonical modules.

## Values, types, and operations

| Primitive | Revision | Input | Output | Semantics |
|---|---|---|---|---|
| `scalar u64` | v0 | Host value | Scalar | Unsigned integer with `min=0` and a declared `max <= 2^32` |
| `buffer<u64>` | v1 | Host pointer and length | Input buffer | Caller-owned immutable elements with a declared `max_items <= 2^24` |
| `buffer<u64>` | v3 | Host pointer and length | Input buffer | Caller-owned immutable elements with a declared `max_items <= 2^24` |
| `buffer<u8>` | v2 | Host pointer and length | Input buffer | Caller-owned immutable bytes with a declared `max_bytes <= 2^29` |
| `range` | v0 | `scalar u64` | `stream<u64>` | Integers from `0` inclusive to `n` exclusive |
| `elements` | v1/v3 | `buffer<u64>` | `stream<u64>` | Buffer elements in increasing index order |
| `parity` | v0/v1 | `stream<u64>` | `stream<bool>` | `value & 1 == attrs.value`, where the attribute is `0` or `1` |
| `square` | v0/v1 | `stream<u64>` | `stream<u64>` | Multiplication modulo `2^64` |
| `filter` | v0/v1 | Value stream and mask stream | Value stream | Keeps values whose corresponding mask is true |
| `sum` | v0/v1 | `stream<u64>` | `u64` | Addition modulo `2^64` |
| `clf_parse` | v2 | `buffer<u8>` | `stream<clf_event>` | Validates physical lines and yields provisional CLF fields or a malformed event |
| `clf_reduce` | v2 | `stream<clf_event>` | `clf_summary_v0` | Produces the fixed sixteen-`u64` aggregate |
| `checked_sum` | v3 | `stream<u64>` | `checked_sum_v0` | Produces a wrapping sum and a sticky carry flag |

Streams are verifier and compiler concepts. Generated kernels do not materialize them.

The v0 shape is:

```text
sum(filter(square(range(n)), parity(range(n), p)))
```

The v1 shape is:

```text
sum(filter(square(elements(values)), parity(elements(values), p)))
```

The v2 shape is:

```text
clf_reduce(clf_parse(log))
```

The v3 shape is:

```text
checked_sum(elements(input))
```

The parity mask observes the original range or buffer value. Squaring does not change which values pass the filter. The v0 and v1 examples use input ID `1`, nodes `10`, `20`, `30`, `40`, and `50`, and output node `50`. The v2 example uses input ID `1`, parser node `10`, reducer node `20`, and output node `20`. The v3 example uses input ID `1`, elements node `10`, checked-sum node `20`, and output node `20`.

In v0, each range value is at most `2^32 - 1`, so its square also fits in `u64`. In v1, buffer elements can use the entire `u64` domain, so square and sum both use explicit wrapping arithmetic.

## Contract

Every module has this exact contract:

```json
{
  "deterministic": true,
  "effects": [],
  "heap_bytes": 0,
  "overflow": "wrap_u64"
}
```

The verifier rejects any other contract, including values that Python would compare loosely but whose JSON types differ. For an input inside its declared bound, a compiled kernel performs no allocation, I/O, system call, or global mutation. Reading the declared input is part of evaluation and is not represented as an external effect.

`effects: []` describes semantic effects outside the function result channel. V0 and v1 return their result in the native return register. V2 and v3 lower their fixed aggregate results to caller-owned output buffers because returning aggregate C structures would use target-specific conventions. Those fixed result writes are not general mutable-memory access. Static analysis reports them as `abi_result_write_bytes`, and each kernel performs no other caller-memory write.

`heap_bytes: 0` describes the compiled kernel. The reference interpreter may allocate Python objects while checking host values. A benchmark driver may allocate its input. The process also uses code pages, a stack, a loader, and shared libraries.

## Native ABIs and ownership

The v1 native interface is:

```c
uint64_t kernel(const uint64_t *data, uint64_t len);
```

The caller must satisfy these preconditions:

- `len` is no greater than the module's `max_items`.
- `data == NULL` is valid only when `len == 0`.
- For nonzero length, `data` is aligned and readable for `len * 8` bytes.
- The storage remains stable and is not concurrently mutated during the call.

The kernel traps before a dereference when `len` exceeds the declared maximum or a nonzero length is paired with a null pointer. Zero length returns zero without dereferencing the pointer. The kernel borrows the input for the duration of the call and never frees, retains, or writes it.

The implementation-wide buffer ceiling is `2^24` elements, or 128 MiB. The canonical example declares `max_items=4,194,304`, or 32 MiB. Static analysis reports that external input bound separately from the kernel's zero heap allocation.

The v2 native interface is:

```c
void kernel(const uint8_t *data, uint64_t len, uint64_t *out);
```

The caller must satisfy these preconditions:

- `len` is no greater than the module's `max_bytes`.
- `data == NULL` is valid only when `len == 0`.
- For nonzero length, `data` is readable for `len` stable bytes.
- `out` is nonnull, aligned to 8 bytes, writable for 128 bytes, and disjoint from the input.
- The input remains stable and the output remains writable for the duration of the call.

The kernel traps before reading input or writing output when the checked length or null-pointer preconditions fail. Capacity, alignment, readability, writability, and overlap are caller obligations that the three-argument ABI cannot inspect. Results accumulate in local state and all sixteen slots are written only after the scan completes.

The v2 implementation ceiling is `2^29` bytes, or 512 MiB. The canonical CLF module declares `max_bytes=2^28`, or 256 MiB. Analysis reports one input pass, `O(len)` time, zero dynamic allocations, a 128-byte output, and the declared external-input limit.

The v3 native interface is:

```c
void kernel(const uint64_t *data, uint64_t len, uint64_t *out);
```

The caller must satisfy these preconditions:

- `len` is no greater than the module's `max_items`.
- `data == NULL` is valid only when `len == 0`.
- For nonzero length, `data` is aligned to 8 bytes and readable for `len * 8` stable bytes.
- `out` is nonnull, aligned to 8 bytes, writable for 16 bytes, and disjoint from the input.
- The input remains stable and the output remains writable for the duration of the call.

The kernel traps before reading input or writing output when the checked length, null-pointer, or alignment preconditions fail. Readability, writability, capacity, and overlap are caller obligations that this ABI cannot inspect. It accumulates both result fields in local state and writes the two output slots only after the complete input scan.

The `checked_sum_v0` result is two `u64` slots:

| Slot | Field |
|---:|---|
| 0 | `wrapping_sum`: sum modulo `2^64` |
| 1 | `overflow`: sticky unsigned-addition carry flag, `0` or `1` |

The output layout is `[wrapping_sum, overflow]`. Elements are processed from index zero through `len - 1`. Each addition wraps modulo `2^64`; if any addition carries out of bit 63, `overflow` becomes `1` and remains `1`. Empty input produces `[0, 0]`. The contract's `"overflow": "wrap_u64"` entry still defines the arithmetic result; the separate output slot reports whether a wrap occurred.

The v3 implementation ceiling is `2^24` elements, or 128 MiB. The canonical checked-sum module declares `max_items=4,194,304`, or 32 MiB. The backend fuses `elements` and `checked_sum` into one pass with local accumulators. Analysis reports `O(len)` time, zero dynamic allocations, a 16-byte caller-owned output, and the declared external-input limit.

## Common Log Format profile

Revision 2 implements one fixed profile named `clf_summary/0`:

```text
record = host SP ident SP user SP timestamp SP
         DQUOTE request DQUOTE SP status SP size
```

- `host`, `ident`, and `user` are nonempty sequences of visible ASCII bytes `0x21` through `0x7e`.
- Field separators are exactly one ASCII space. Leading, repeated, tab, or trailing whitespace is invalid.
- `timestamp` is `[DD/Mon/YYYY:HH:MM:SS +HHMM]` or the negative-zone equivalent. Months use English title-case abbreviations. Day is `01..31`, hour and zone hour are `00..23`, minute and zone minute are `00..59`, and second is `00..60`. Calendar combinations such as `31/Feb` are accepted because this is a syntax and range check, not a calendar validator.
- `request` is nonempty. Literal bytes are printable ASCII other than quote and backslash. Valid escapes are `\\`, `\"`, `\b`, `\f`, `\n`, `\r`, `\t`, `\v`, and `\xHH` with two hexadecimal digits.
- Method classification uses the raw prefix before the first literal, unescaped space. Exact `GET`, `HEAD`, and `POST` have dedicated buckets. Every other raw prefix, including `-`, is `other`.
- `status` is `-` or exactly three decimal digits. Leading digits `1` through `5` select the standard class. `-`, `0xx`, and `6xx` through `9xx` are valid `other` statuses.
- `size` is `-` or one or more decimal digits whose value fits `u64`. Leading zeroes are accepted. Numeric overflow makes the complete line malformed.

LF terminates a physical line. One CR immediately before LF is removed, so CRLF is accepted. A nonempty final suffix without LF is a final line. A terminal LF does not create a phantom record. Empty physical lines, embedded CR, raw controls, non-ASCII bytes, malformed escapes, missing fields, and extra fields are malformed.

A malformed line contributes only to the physical and malformed counts. The parser resumes at the next LF. Status, method, and byte values remain provisional until the complete line validates. Runtime content never traps.

The sixteen output slots are:

| Slot | Field |
|---:|---|
| 0 | Physical lines |
| 1 | Valid records |
| 2 | Malformed records |
| 3 | Sum of known response bytes modulo `2^64` |
| 4 | Sticky response-byte-sum carry flag, `0` or `1` |
| 5 | Valid records whose size is `-` |
| 6 to 10 | Status 1xx, 2xx, 3xx, 4xx, and 5xx |
| 11 | Status other |
| 12 to 15 | GET, HEAD, POST, and other method |

Physical lines equal valid plus malformed records. Status buckets and method buckets each sum to valid records. A size token above `UINT64_MAX` makes its line malformed and does not set the aggregate carry flag.

## Verification

The verifier checks:

- a known schema and exact contract;
- exactly one input with the input kind required by its schema;
- scalar or buffer bounds within the revision ceiling;
- unique nonzero `u32` input and node IDs;
- exactly five nodes for v0/v1 or two nodes for v2/v3, with revision-specific opcodes and exact attributes;
- valid references and an acyclic graph;
- opcode signatures and derived stream types;
- matching source lineage for `filter` values and masks;
- one scalar `u64` output for v0/v1, one `clf_summary_v0` output for v2, or one `checked_sum_v0` output for v3;
- no unreachable nodes;
- the exact supported graph for that revision.

Revision-specific shape failures use `E_V0_SHAPE`, `E_V1_SHAPE`, `E_V2_SHAPE`, and `E_V3_SHAPE`. Decoding verifies the complete graph before a program can be interpreted, lowered, analyzed, inspected, or patched.

## Canonical binary encoding

All multibyte integers use shortest-form unsigned LEB128. Strings use a ULEB128 byte length followed by UTF-8. The decoder rejects nonminimal varints, invalid UTF-8, unknown versions, input kinds, or opcodes, out-of-order node records, truncation, invalid semantics, and trailing bytes.

The common structure is:

```text
module :=
    magic               4 bytes: 46 42 55 00
    version             u8: 0, 1, 2, or 3
    program_id          string
    input_record        revision-specific
    node_count          ULEB128, exactly 5 for v0/v1 or 2 for v2/v3
    node_record*        sorted by node ID
    output_id           ULEB128
```

Version 0 input records are:

```text
input_id                ULEB128
input_name              string
input_min               ULEB128
input_max               ULEB128
```

Version 1 input records are:

```text
input_kind              u8, 1 means buffer<u64>
input_id                ULEB128
input_name              string
input_max_items         ULEB128
```

Version 2 input records are:

```text
input_kind              u8, 2 means buffer<u8>
input_id                ULEB128
input_name              string
input_max_bytes         ULEB128
```

Version 3 input records use the same field layout as version 1:

```text
input_kind              u8, 1 means buffer<u64>
input_id                ULEB128
input_name              string
input_max_items         ULEB128
```

Node records are:

```text
node_id                 ULEB128
opcode                  u8
argument_count          ULEB128
argument_id*            ULEB128
parity_value?           u8, present only for parity
```

Opcode bytes are:

| Byte | Opcode |
|---:|---|
| 1 | `range` |
| 2 | `parity` |
| 3 | `square` |
| 4 | `filter` |
| 5 | `sum` |
| 6 | `elements` |
| 7 | `clf_parse` |
| 8 | `clf_reduce` |
| 9 | `checked_sum` |

Types and the fixed contract are derived rather than serialized. The canonical v0 range module remains 63 bytes with SHA-256 `d8885d43d03adc7a3ac9130b0e5e12771625ccb5d0b36279719585c11f154669`. The canonical v1 buffer module remains 69 bytes with SHA-256 `1be409a6f07a31012bcfac6640467628faffd04420076b1eee7c3f6577580ae2`. The canonical v2 CLF module remains 38 bytes with SHA-256 `fba425a9a4d6a9b883ca11211843a671521477272ad72c89a162eadce10b5313`. The canonical v3 checked-sum module is 40 bytes with SHA-256 `36ca9613b96775e9127f8716b196cc928b74e5e2057051fc13f00ed1cae50029`.

For every valid program `p`:

```text
decode(encode(p)) == p
encode(decode(encode(p))) == encode(p)
```

## Interpretation and lowering

The reference interpreter checks host values and evaluates the fixed verified pipeline in range, buffer-index, or physical-line order. It is the semantic reference for compiler tests, not part of a compiled release kernel.

The v0 optimizer recognizes even and odd square sums over a range. For even values and `n > 0`:

```text
q = floor((n - 1) / 2)
sum = 4 * q * (q + 1) * (2q + 1) / 6
```

For odd values:

```text
c = floor(n / 2)
sum = c * (4c^2 - 1) / 3
```

For each parity the compiler bounds the numerator before division at the maximum input. It uses `uint64_t` when that bound fits and `__uint128_t` otherwise, then returns the low 64 bits. The lowering report includes the selected width and arithmetic bound. With specialization disabled, the backend emits a direct range loop.

The v1 backend does not use a closed form. Arbitrary caller memory can change at any index, so a correct result must inspect every element in the worst case. It fuses `elements`, `parity`, `square`, `filter`, and `sum` into one loop with scalar locals. Analysis reports one input pass, `O(n)` time, zero dynamic allocations, and no specialization rule.

On AArch64 targets with NEON the v2 parser skips ordinary request bytes and searches for newlines during malformed-line recovery in guarded 16-byte blocks. Other targets use scalar scanning. Define `FBU_CLF_FORCE_SCALAR` to force the control path.

The v2 backend fuses `clf_parse` and `clf_reduce` into one monotonic byte scan. It does not call `strlen`, `sscanf`, `strtoull`, locale-sensitive character functions, or an allocator. It validates fields in place, commits a line atomically only after complete validation, and writes the fixed output after scanning. The interpreter and generated C use independent implementations and are checked against a third regex-based benchmark oracle.

When the v3 input limit is zero or one, the compiler emits a direct 64-bit result with zero overflow. For larger limits, the reported width describes the exact sum. The scalar fallback implements the same contract with a wrapping word and a carry flag.

The v3 backend reads each element once and delays both output writes until the scan completes. On little-endian AArch64 with NEON and 128-bit integers, the kernel sums the low and high 32-bit halves separately in 64-bit lanes. Each half sums to less than 2^56 across at most 2^24 inputs. Recombining the two totals in 128 bits and adding the final zero to three elements gives an exact sum below 2^88. Its low word is the wrapping result. Because inputs are unsigned, its upper word is nonzero exactly when at least one addition carried. Other targets and builds defining `FBU_CHECKED_SUM_SCALAR` use the scalar loop with a cold carry helper. It performs one input pass, uses `O(len)` time, requests zero kernel heap bytes, and performs zero dynamic allocations.

## Agent manipulation protocol

The CLI prints JSON on success and structured JSON for argument, language, I/O, and backend-launch errors. Every diagnostic contains a stable `code` and `message`. A diagnostic may also contain a `node_id`, a human-readable `hint`, and a machine-readable `details` object.

| Command | Purpose |
|---|---|
| `capabilities` | Describe accepted IRs, operations, limits, patch assertions, and commands |
| `verify` | Decode and verify the complete module |
| `pack` | Verify JSON and write canonical `.fbu` bytes |
| `unpack` | Print the canonical JSON projection |
| `inspect MODULE --node ID` | Return the dependency slice rooted at a stable ID |
| `query MODULE --node ID [--direction ...]` | Return transitive dependencies, consumers, or both |
| `analyze` | Report resource facts, ABI, and selected lowering |
| `diff` | Compare two graphs by stable ID |
| `apply` | Preview or apply a checked patch, optionally recording history |
| `capsule` | Bind one editable field to an exact module |
| `capsule-view` | Render the small request sent to a model |
| `apply-capsule` | Expand one integer response into a checked patch v1 transaction |
| `history` | List transaction metadata without embedded modules or patch bodies |
| `revert` | Restore an exact base module from a checked transaction receipt |
| `run` | Interpret a v0 scalar module |
| `run-buffer` | Interpret a v1 or v3 buffer module using a JSON array |
| `run-bytes` | Interpret a v2 byte-buffer module using a raw file |
| `emit-c` | Write C11-mode backend source |
| `compile` | Invoke Clang to produce a native object |

For a v3 module, `run-buffer` reports a `result` object with `wrapping_sum` and `overflow` fields.

`capabilities` returns `femtobun.capabilities/0`. It is the discovery entry point for an agent and lists the complete supported patch vocabulary. `query` returns `femtobun.query/0`. Its dependency and consumer ID lists are transitive, sorted, and paired with the relevant node records. The selected root is always included in `nodes`; the input record is included only when it belongs to the requested slice. `boundary_ids` identifies arguments referenced by returned nodes but omitted from that slice, so an agent can request them without receiving an unexpectedly broad graph.

An `femtobun.patch/0` transaction contains:

- the exact base module SHA-256;
- one or more structured operations;
- an expected old value for each destructive field change;
- an optional public-interface freeze;
- an optional allowlist of touched node IDs.

Application builds a proposed graph in memory, verifies it completely, checks the envelope, writes a temporary file, and atomically replaces the requested output path. A stale base hash, stale old value, invalid type, dead node, cycle, widened touch set, or forbidden interface change rejects the whole transaction.

Supported operations are `set_attr`, `replace_arg`, `set_input_bound`, `set_output`, `add_node`, and `remove_node`. Input-bound fields are revision-specific. V0 permits `min` and `max`, v1 and v3 permit `max_items`, and v2 permits `max_bytes`. The final graph must still satisfy its revision's exact shape.

`femtobun.patch/1` preserves all v0 fields and adds an optional `assert` object. Unknown assertion fields are rejected. Supported assertions are:

| Assertion | Requirement |
|---|---|
| `result_sha256` | Exact canonical hash of the verified result |
| `changed_nodes` | Exact sorted set of touched stable IDs |
| `unchanged_nodes` | IDs that must not be touched |
| `interface_changed` | Exact boolean interface-change result |
| `schema` | Exact result IR schema |
| `effects` | Exact result effect list |
| `heap_bytes_max` | Maximum statically reported kernel heap bytes |
| `input_passes_max` | Maximum statically reported input passes |
| `dynamic_allocations_max` | Maximum statically reported dynamic allocations |
| `lowering_rule` | Exact selected lowering rule |

An assertion mismatch rejects the whole transaction with `E_PATCH_ASSERT`, a repair hint, and expected and actual values when applicable. Patch v1 is recommended for new agent-authored changes. Patch v0 remains supported byte-for-byte as a JSON protocol.

### Edit capsules

`femtobun.edit/0` moves patch bookkeeping out of the model prompt. A trusted controller calls `capsule MODULE --node ID --field FIELD` and keeps the resulting capsule outside the model's writable area. The capsule binds the target to the complete canonical module hash and records the target kind, current value, legal domain, transitive consumers, and response type.

`capsule-view CAPSULE --request TEXT` emits only the request and the facts needed to select a replacement value. The response schema is one exact JSON object:

```json
{"v": 1}
```

`apply-capsule` validates the trusted capsule against the current module, rejects extra response fields and non-integer values, and checks the value domain. Input-bound capsules can only retain or tighten the current bound. Attribute capsules currently support parity values `0` and `1`.

The compiler expands a valid response into `femtobun.patch/1`. It supplies the canonical base hash, exact old value, one-node touch envelope, complete unchanged-ID list, interface-change assertion, schema and effect assertions, heap and allocation ceilings, input-pass ceiling, and lowering rule. The existing transaction verifier then validates the proposed module. The response does not bypass patch v1 checks.

The capsule file is authorization state, not model output. A caller that lets the model replace the capsule can authorize a different editable target. Controllers must keep the capsule outside model-writable storage and associate the response with that exact capsule.

`apply --dry-run` performs decoding, compare-and-swap checks, full result verification, envelope checks, static analysis, and every v1 assertion, then returns `femtobun.preview/0` without writing an output or history record. The preview contains the result hash, semantic diff, touched IDs, affected consumers, interface status, contract delta, resource delta, lowering delta, full result analysis, and assertion status.

Without `--dry-run`, `apply` writes the canonical result using temporary-file replacement. `--history LOG` then appends a `femtobun.transaction/0` JSONL receipt under an advisory lock and calls `fsync`. A receipt contains hashes, the original patch, impact metadata, and base64-encoded canonical before and after modules. The history path must be separate from the module, patch, and output paths. The `history` command omits embedded modules and the patch body from its display.

`revert` accepts the current module, a history log, one transaction ID, and a new output path. It restores the recorded base only if the current module's canonical hash exactly equals that receipt's result hash and the embedded base matches its recorded hash. It never searches for or applies a partial inverse patch.

## Native backend

The compiler emits C11 plus Clang or GCC extensions including `__uint128_t`, `__attribute__`, and `__builtin_trap`, then invokes Clang at `-O3`. Release kernels contain no Femtobun interpreter, allocator, collector, language-specific unwinder, reflection table, or metadata reader.

Clang still performs instruction selection, register allocation, object emission, and linking. Toolchain version, target, flags, SDK, and linker can change the native artifact. The v0.2 runtime-buffer benchmark found that the generated Femtobun C and the hand-written C control compiled to the same object bytes on the recorded host.

## Compatibility

Adding revisions 1, 2, and 3 does not reinterpret earlier modules. Version 0 through version 2 retain their magic, version bytes, opcodes, input layouts, canonical bytes, hashes, verifier semantics and interpreter results. New decoders accept all four revisions. Older decoders reject unknown versions rather than misreading them. Version 0 through version 2 generated source retains its Femtobun 0.3.0 provenance comment. Version 3 generated source identifies Femtobun 0.4.0. Femtobun 0.5 and 0.6 change only the tool and agent protocols. Femtobun 0.7 adds a source front end that elaborates to the same existing modules. The four canonical program hashes remain unchanged. Width selection and vectorization can change the generated C and its hash.

## Planned language work

The next semantic layers may add:

- fixed-width signed and unsigned integers, booleans, and unit;
- fixed arrays, bounded spans, records, tagged variants, and `Result`;
- structured SSA blocks, `if`, exhaustive `match`, and bounded loops;
- additional explicit checked, wrapping, and saturating arithmetic beyond the fixed v3 checked sum;
- affine owners, scoped shared and unique borrows, and fixed-capacity regions;
- closed effect sets for allocation, region mutation, capabilities, traps, and FFI;
- nonrecursive call graphs with computed frame, call-depth, and region bounds;
- explicit specialization ceilings to limit code growth;
- typed intent composition instead of only fixed program families;
- compiler-resolved typed holes with deterministic candidate ordering;
- patch-local IDs for concurrent agent work;
- direct LLVM IR and AArch64 backends after the semantics stabilize.

Recursion, tracing garbage collection, exceptions, closures, arbitrary pointer arithmetic, hidden allocation, reflection, and dynamic dispatch remain outside the first general version.

## Excluded claims

This specification does not promise universal superiority over C, Rust, Zig, C++, assembly, or specialized libraries. It does not bound whole-process RSS, operating-system work, compiler spills, shared-library pages, or foreign code. The intent vocabulary covers only three program families. Results inside that vocabulary do not establish general programming ability or prove that Femtobun is universally cheaper for agents. Broader claims require held-out workloads, composition, debugging, toolchains, models, and controlled measurements beyond this specification.
