# Femtobun v0 specification

## Status and scope

This document describes the implementation in this repository. V0 accepts one bounded `u64` input and a five-node family of range reductions. It is deliberately narrow enough to verify, interpret, compile, and benchmark without third-party packages.

Femtobun uses two representations:

- `.fbu` is the canonical binary program.
- JSON is an import, inspection, and debug projection.

The compiler consumes `.fbu`. JSON whitespace, key order, and formatting have no semantic value.

## Design goals

1. Give semantic objects stable numeric addresses for agent queries and edits.
2. Make serialization deterministic and small.
3. Expose integer, effect, and memory semantics to the verifier.
4. Reject hidden allocation, dynamic dispatch, exceptions, and undefined arithmetic.
5. Preserve enough intent for the compiler to change algorithms safely.
6. Produce native code with no resident language runtime.

## Primitive values and operations

V0 has one input type, one scalar output type, and two internal stream types. Stream types never exist at runtime. They describe a reduction to the compiler.

| Primitive | Input | Output | Semantics |
|---|---|---|---|
| `scalar u64` | Host argument | Scalar | Unsigned integer with an explicit declared bound |
| `range` | `u64 n` | `stream<u64>` | Values from `0` inclusive to `n` exclusive |
| `parity` | `stream<u64>` | `stream<bool>` | `value & 1 == attrs.value`, where value is `0` or `1` |
| `square` | `stream<u64>` | `stream<u64>` | Exact square because `n <= 2^32` bounds every range value |
| `filter` | Value stream, mask stream | Value stream | Keeps lanes whose mask is true |
| `sum` | `stream<u64>` | `u64` | Addition modulo `2^64` |

The current example is equivalent to:

```text
sum(filter(square(range(n)), parity(range(n), 0)))
```

Node IDs, rather than names or source positions, connect the graph. The example uses input ID `1` and node IDs `10`, `20`, `30`, `40`, and `50`.

## Contract

Every v0 module has this fixed contract:

```json
{
  "deterministic": true,
  "effects": [],
  "heap_bytes": 0,
  "overflow": "wrap_u64"
}
```

The verifier rejects any other contract, including JSON values that compare loosely in Python but have different types. For inputs inside the declared bounds, the generated kernel performs no allocation, I/O, system calls, or global mutation. An out-of-contract input traps. The process still uses executable pages, a stack, the system loader, and shared libraries. `heap_bytes: 0` describes language-managed kernel allocation, not whole-process RSS.

## Verification

The verifier checks:

- schema and contract equality;
- one `u64` input with `min=0` and `max <= 2^32`;
- unique nonzero `u32` input and node IDs;
- known opcodes and exact attribute shapes;
- valid references and an acyclic graph;
- opcode signatures and derived stream types;
- matching range lineage for `filter` values and masks;
- a scalar `u64` output;
- absence of unreachable nodes;
- the exact supported five-node reduction shape.

The `2^32` bound ensures that every range element is at most `2^32 - 1`. Its square fits in `u64`. The reduction sum uses explicit wrapping semantics.

## Canonical binary encoding

All multibyte integers use shortest-form unsigned LEB128. Strings use a ULEB128 byte length followed by UTF-8. The decoder rejects nonminimal varints, invalid UTF-8, unknown opcodes, out-of-order node records, truncated data, invalid graph semantics, and trailing bytes.

```text
module :=
    magic               4 bytes: 46 42 55 00
    version             u8, currently 0
    program_id          string
    input_id            ULEB128
    input_name          string
    input_min           ULEB128
    input_max           ULEB128
    node_count          ULEB128
    node_record*        sorted by node ID
    output_id           ULEB128

node_record :=
    node_id             ULEB128
    opcode              u8
    argument_count      ULEB128
    argument_id*        ULEB128
    parity_value?       u8, present only for parity
```

Opcode bytes are:

| Byte | Opcode |
|---:|---|
| 1 | `range` |
| 2 | `parity` |
| 3 | `square` |
| 4 | `filter` |
| 5 | `sum` |

Types and the fixed v0 contract are derived rather than serialized. The canonical example is 63 bytes and has SHA-256 `d8885d43d03adc7a3ac9130b0e5e12771625ccb5d0b36279719585c11f154669`.

For any valid program `p`, the implementation maintains:

```text
decode(encode(p)) == p
encode(decode(encode(p))) == encode(p)
```

## Agent manipulation protocol

The CLI returns JSON for success and uses structured JSON for specified argument, language, I/O, and backend-launch failures. Errors include a stable code, message, and node ID when available. An unexpected Python runtime or operating-system fault can still fall outside this protocol.

Implemented queries and transformations are:

| Command | Purpose |
|---|---|
| `verify` | Decode and validate the complete module |
| `unpack` | Produce the canonical JSON projection |
| `inspect --node ID` | Return the dependency slice rooted at one stable ID |
| `analyze` | Return resource facts and the selected lowering rule |
| `diff` | Compare graphs by stable node ID |
| `apply` | Apply a checked patch and atomically replace the output path |
| `run` | Execute with the reference interpreter |
| `emit-c` | Produce C11-mode code with documented Clang/GCC extensions |
| `compile` | Invoke Clang to produce a native object |

An `.fbp.json` transaction includes:

- the exact base module SHA-256;
- one or more structured operations;
- an expected old value for destructive field changes;
- an optional interface freeze;
- an optional allowlist of touched node IDs.

The included patch changes only `node 20 / attrs.value` from `0` to `1`. Application builds a proposed graph in memory, verifies it completely, checks the envelope, then writes a temporary file and replaces the output path. Replacement is atomic to readers but is not advertised as power-loss durable. A stale base hash, stale field value, invalid type, dead node, widened touch set, or interface change rejects the whole transaction.

V0 supports `set_attr`, `replace_arg`, `set_input_bound`, `set_output`, `add_node`, and `remove_node`. Node additions and removals must be paired as needed so the final verified program still has the exact five-node shape. Exact-base matching avoids silent semantic rebases. Patch-local IDs and concurrent semantic merges remain future work.

## Lowering rule

The optimizer recognizes this graph shape:

```text
sum(filter(square(range(n)), parity(range(n), p)))
```

For even values, it applies this identity:

```text
q = floor((n - 1) / 2), for n > 0
sum = 4 * q * (q + 1) * (2q + 1) / 6
```

For odd values, it applies this identity:

```text
c = floor(n / 2)
sum = c * (4c^2 - 1) / 3
```

The backend uses `__uint128_t` intermediates. The declared input bound keeps each arithmetic result representable in that type. The final conversion implements modulo `2^64`. A runtime precondition check traps when `n` exceeds the declared maximum. These identities are trusted compiler rules checked by interpreter comparisons and native boundary tests. V0 does not emit a machine-checkable proof certificate.

With specialization disabled, the backend emits the direct loop. This gives a control for the graph representation and Clang backend without the algebraic rule.

## Native backend

The v0 compiler emits C11 plus Clang extensions including `__uint128_t`, `__attribute__`, and `__builtin_trap`, then invokes Clang at `-O3`. Release programs contain no Femtobun interpreter, allocator, collector, Femtobun-specific unwinder, reflection table, or metadata reader. Clang and the platform may still emit compact-unwind metadata.

The C backend limits the current claim. Final instruction selection, register allocation, object formatting, and linking come from Clang. Toolchain version, target, flags, SDK, and linker can change the native artifact.

## Planned general language

The next semantic layer will add:

- fixed-width signed and unsigned integers, booleans, and unit;
- fixed arrays, bounded spans, records, tagged variants, and `Result`;
- structured SSA blocks, `if`, exhaustive `match`, and bounded loops;
- explicit checked, wrapping, and saturating arithmetic;
- affine owners, scoped shared and unique borrows, and fixed-capacity regions;
- closed effect sets for allocation, region mutation, capabilities, traps, and FFI;
- nonrecursive call graphs with computed frame, call-depth, and region bounds;
- explicit specialization ceilings to limit code growth;
- direct LLVM IR and AArch64 backends after semantic stability.

Recursion, tracing GC, exceptions, closures, arbitrary pointer arithmetic, hidden allocation, reflection, and dynamic dispatch stay outside the first general version.

## Claims excluded by the specification

The specification does not promise universal superiority over C, Rust, Zig, C++, assembly, or specialized libraries. It does not bound process RSS, operating-system work, compiler spills, shared-library pages, or foreign code. It does not prove that agents manipulate Femtobun better than every established language. Those are empirical questions with workload, toolchain, model, and environment dependencies.
