# Field graphs

Use `fbu field` to turn one scalar graph into a surface, four material channels or an image of lit spheres. The compiler emits standalone C11 or Metal Shading Language. This experimental source format is separate from the four integer wire formats. The .fbu transaction and capsule tools do not apply to fields.

## Run it

From the repository root, inspect the graph first. The report gives the required input length, physical output dimensions and byte counts.

```sh
./fbu field examples/fields/resonance.fbf
./fbu field examples/fields/resonance.fbf --target c -o work/wave.h
./fbu field examples/fields/resonance.fbf --target metal -o work/wave.metal
```

[Run the renderer and benchmarks](../../bench/fields/README.md) to see the same field displace a closed 3D mesh. The host supplies the mesh, camera, lighting, buffers and command queue. The field supplies height and normals. The [sphere example](studio.fbf) directly shades a set of independent 3D objects.

## Source

Start with `grid WIDTH DEPTH`. Each axis can have 1 to 4,096 cells. Define up to 128 scalar nodes in dependency order. A node starts with a unique positive integer ID of up to nine digits. References must name earlier nodes. Finish with one output line. The parser accepts up to 16 KiB of ASCII text.

| Node after the ID | Result at the current cell |
|---|---|
| `input` | Caller-supplied float at this location. All input nodes read the same grid. |
| `const V` | Decimal literal, optional minus, up to eight whole and nine fractional digits |
| `wave DX DZ P SPEED` | Sine of the phase below |
| `add A B`, `sub A B`, `mul A B` | Arithmetic on two nodes |
| `min A B`, `max A B` | Smaller or larger value |
| `neg A`, `abs A` | Negation or absolute value |

The final line determines the layout.

- `surface H` stores height and the unit normal proportional to `(left-right, 2, up-down)` on a unit-spaced grid. Neighbors wrap at either edge.
- `channels R G B A` stores the four referenced scalars directly.
- `spheres RES R G B ROUGHNESS` casts orthographic rays through a unit sphere per cell. Each sphere occupies a square of RES × RES pixels. Material components clamp to [0, 1]. Linear RGB can exceed 1 under bright highlights. Alpha is 1. The studio light, analytic reflection and ground shadow are local to each preview. No sphere can occlude another. Each rendered axis must fit 4,096 pixels.

## Frequency and reuse

A wave computes `sin(2π × ((DX*x + DZ*z + SPEED*tick) mod P) / P)`. The tick is an unsigned 32-bit integer. The phase is reduced with integer arithmetic before conversion to float. P is 1 to 65,535. Signed coefficients have magnitude at most 65,535.

The compiler proves a repeat distance of `P / gcd(P, abs(DX))` on x and applies the same rule to z. It uses that distance only when it divides the entire axis. Constants repeat every cell. The compiler combines dependencies by taking the least common multiple per axis. An active external input requires the entire grid. No sampled pattern or approximate frequency can justify skipping data.

The compiler removes unreachable nodes and emits shared values once per scalar evaluation. No intermediate grids are allocated. C computes normals from heights already in the output. Metal evaluates neighbors directly in the same dispatch. Pass `--dense` to force full storage for comparison.

## Host contract

The host owns the memory. Use disjoint arrays, with finite input floats of magnitude at most 65,536. The compiler rejects graphs whose estimated intermediate magnitude exceeds 10¹⁵. The host must enforce the input range and supply the complete input, even on an update. C and Metal may round floating-point results differently. Avoid fast math when checking agreement.

For C, include one emitted header per translation unit. The return value is 1 for success and 0 for a missing required pointer, insufficient capacity or invalid rectangle. The counts are elements, not bytes. Allocate `FBU_CELLS` packed four-float values, with row stride `FBU_PW`. Read wrapped pixels with `fbu_sample(dst, x, z)`.

```c
int fbu_bake(const float *src, size_t n, uint32_t tick,
             FbuCell *dst, size_t cap);
int fbu_update(const float *src, size_t n, uint32_t old_tick, uint32_t tick,
               FbuCell *dst, size_t cap, uint32_t x, uint32_t z,
               uint32_t width, uint32_t depth);
```

Call `fbu_bake` first. Graphs without external input accept NULL and zero for the source. Only external graphs emit `fbu_update`. Pass the retained output from the previous tick and a nonempty, in-bounds rectangle covering every edit in **input cells**. The compiler expands surface edits by one neighbor on each side, including wraparound, and maps a sphere edit to all its pixels. A tick change forces a full bake if any reachable wave depends on time. A stale cache, incorrect old tick or omitted edit can leave stale results. Use a full bake after changing the program.

For Metal, bind a float array at buffer 0 (one dummy float if unused), a writable float4 array at buffer 1, and the tick at buffer 2. Dispatch `fbu_bake` over `stored_pixels`, with x first. The GPU path bakes the entire proven tile each tick. The region-update API is currently C-only. Use the emitted `fbu_sample` helper in the same Metal library to look up the logical surface.
