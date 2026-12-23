# Rendering measurements

A material editor changes one sphere in a 64 × 64 preview grid. Does the renderer need to repaint all 4,096 previews? Femtobun can update the affected rectangle because each preview depends only on its own material. A separate test measures a moving mesh, where shading and drawing still run every frame.

## Reproduce

From the repository root with Clang and Python, choose a new output directory. The runner builds and executes the checked-in field examples locally.

```sh
python3 bench/fields/run.py work/fields
```

On a Mac with Metal and the Apple developer tools, add `--metal` for the offscreen trefoil. Use `--video` instead to also stream 64 validated frames to an installed FFmpeg with libx264. The CPU test writes a PPM of the final sphere image. The Metal test writes a PNG. All timed samples go to CSV. Each CPU benchmark holds up to three 64 MiB outputs plus input in memory.

## Apple M2 Max results

Apple Clang 21.0.0, C11, `-O3 -ffp-contract=off`, single CPU thread. Each test discards two warmups and rotates execution order across 21 measured rounds. Columns show median elapsed times. Speedups are medians of paired time ratios. The full baseline compiles the same graph with `--dense`. The timer covers computation into already allocated buffers. Input preparation, verification, readback, file encoding and display are excluded.

| Operation | Full | Optimized | Direct local control | Full / optimized |
|---|---:|---:|---:|---:|
| [Edit one 32 × 32 sphere in a 2,048² image](m2-max/studio.csv) | 43.959 ms | 14.542 µs | 14.000 µs | 3,022× |
| [Edit a 16 × 16 terrain patch on a 2,048² grid](m2-max/terrain.csv) | 7.422 ms | 2.125 µs | 1.875 µs | 3,531× |
| [Bake a new tick of the repeating wave field](m2-max/resonance.csv) | 36.489 ms | 20.500 µs | n/a | 1,773× |

The first sphere bake took 60.45 ms and the first terrain bake took 11.77 ms. Both edit tests retain their full outputs and require the caller to identify the changed rectangle. The local controls redraw exactly that area using the same sphere shader or a direct interior normal calculation. Their times show that avoiding a full rebuild explains the speedup. A renderer that already tracks edits should expect similar costs to the local control.

The wave test changes phase every round. Its 2,048² logical grid repeats every 32 cells on both axes. The compact representation occupies 16 KiB instead of 64 MiB. Expanding it to a dense buffer would cost extra. After every timed round the harness compares all 4,194,304 logical outputs byte for byte, including wrapped normal components. All comparisons passed.

## Moving mesh on Metal

The [host shader](surface.metal) draws 131,072 triangles into a 1,200 × 1,200 offscreen target. Each command buffer computes the displacement field, draws the mesh and shades it. We compare the full grid, a grid limited to the 512 × 128 coordinates actually used, and the 32 × 32 tile. All 23 frames matched byte for byte across all three modes. The largest absolute C versus Metal component difference for the tile was 0.00000215.

| Baseline divided by tiled time | GPU command time | CPU submission through GPU completion |
|---|---:|---:|
| 2,048 × 2,048 full grid | 2.149× | 1.441× |
| 512 × 128 mesh coordinates | 1.004× | 0.973× |

[Frame samples](m2-max/metal.csv) include 21 measured frames. Compilation and pipeline creation precede timing. Readback and PNG encoding follow it. The tile saves 64× in field storage versus the mesh-sized grid. Their frame times are close. These measurements do not predict frame rates for a full game, arbitrary mesh changes, global light transport or an application that already caches unchanged work.
