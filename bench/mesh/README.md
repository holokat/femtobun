# Indexed mesh assets

Use this experimental compiler when a procedural mesh is expensive to generate and you can store the finished result. It preserves group IDs, empty groups, triangle order, UV seams, normals, colors and every floating-point bit. A host still supplies transforms, animation, materials and rendering.

## Build and restore

```sh
./fbu mesh model.fbg
./fbu mesh model.fbg --target zlib -o model.fbm
./fbu mesh model.fbm --target unpack -o restored.fbg
cmp model.fbg restored.fbg
```

The mesh command requires Rust 2024 support and system zlib with `uncompress2`. On Apple platforms use `--target lz4` to try the system Compression framework's framed LZ4 format. Other platforms reject those assets. No registry packages are downloaded. The CLI builds a temporary native tool each invocation, so its reported compile time covers the mesh compiler only. It verifies a complete round trip before it publishes the file. The default analysis uses zlib and writes no asset.

A Rust player can include [mesh.rs](../../femtobun/mesh.rs) as a module and call `mesh::decode(&asset_bytes)`. The result is the complete FBG1 stream. For benchmarking, compare it with loading raw FBG1 and with calling `compress` and `expand` directly on that stream. Include the cost of turning the restored bytes into the engine's mesh types. Measure first production of the asset separately from later loads.

## Input layout

All numbers are little-endian. The FBG1 stream begins with four ASCII bytes `FBG1` and a u32 group count from 1 to 65,535. Each group contains the following data in order.

1. Four u32 values for unique group ID, vertex count, index count and attribute mask.
2. One contiguous array per enabled attribute in the table's order. An array has exactly one vector per vertex. The components of each vector are adjacent f32 values, with no padding.
3. A u32 index array, local to the group. Its length must be divisible by three. Each index must be smaller than the vertex count.

| Mask bit | Attribute | Components |
|---|---|---:|
| 0 | Position, required | 3 |
| 1 | Normal | 3 |
| 2 | UV 0 | 2 |
| 3 | UV 1 | 2 |
| 4 | Color | 4 |

Empty groups retain their ID and mask. Unknown mask bits, duplicate group IDs, trailing data, invalid references and out-of-range indices are errors. The geometry, program and compressed payload each have a 256 MiB limit. A process may hold multiple buffers while building or restoring a mesh. Use application-specific limits for smaller budgets.

## Compiled layout

The FBM1 header contains four ASCII bytes `FBM1` and six u32 values. They encode the compression method (1 for zlib or 2 for Apple LZ4), geometry length, instruction length, compressed length, geometry CRC32 and compressed CRC32. Only the instruction stream is compressed.

The stream starts with the group count and retains each group's four header fields. For a nonempty group each component lane has one instruction. Each instruction emits one component of the original interleaved attribute. Lane references start at zero in each group.

| Opcode | Operands and meaning |
|---|---|
| 0 | Four byte planes of length vertex count, least significant byte first |
| 1 | One repeated four-byte bit pattern |
| 2 | One u8 index referencing an identical earlier lane |
| 3 | One u8 per vertex converted to f32. Used only after verifying exact round-trip bits |
| 4 | Index stream, once per group including empty groups. Zigzag-coded signed deltas from the previous index, initially zero, stored in unsigned base-128 groups |

Checksums detect accidental corruption. Hosts should validate the expected layout and asset version before use, and keep the procedural path for a changed or uncached configuration.

Run the codec, malformed-input and command-line tests with `FBU_RUN_NATIVE_TESTS=1 python3 -m unittest tests.test_mesh`.
