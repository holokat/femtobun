# Retained rendering measurements

These trials compare two instances of the same generated renderer with separate buffers. Both use the spatial index and the same shapes, depth test, shadows and lighting. The control requests every tile on every tick. The retained renderer finds affected tiles from object changes. The harness alternates the order of the two modes and checks the complete images byte for byte after each pair. It aborts on a mismatch.

## Reproduce

Run from the repository root with Python and Clang. The first command generates both synthetic instrument boards locally. The second requires Metal on macOS. Add `--video` for FFmpeg output.

```sh
python3 bench/scenes/run.py work/board
python3 bench/scenes/run.py work/orrery --scene examples/scenes/orrery.fbs --frames 96
FBU_RUN_NATIVE_TESTS=1 python3 -m unittest tests.test_scene_parser tests.test_scene_native
```

## Apple M2 Max run

All reported speedups are medians of paired full time divided by retained time. The two time columns are independent medians. Timing excludes compilation, pixel comparisons, file output, encoding and presentation.

| Workload | Full | Retained | Paired speedup |
|---|---:|---:|---:|
| [CPU, one moving marker](m2-max/board-1.csv) | 198.333 ms | 0.134 ms | 1,490× |
| [CPU, 216 moving markers](m2-max/board-216.csv) | 197.841 ms | 35.752 ms | 5.51× |
| [Metal, orrery GPU time](m2-max/metal.csv) | 4.051 ms | 1.484 ms | 2.66× |
| [Metal, update through GPU completion](m2-max/metal.csv) | 4.624 ms | 1.990 ms | 2.39× |

The CPU run uses Apple Clang 21, `-O3 -ffp-contract=off`, one thread, one ray per pixel, 3,072 × 1,728 pixels and 8 × 8 tiles. Both boards have 216 hubs and 216 markers. A marker passes in front of and behind a hub. Each instance holds 5,246,212 bytes of scene state plus 21,233,664 bytes of pixels. Initial draws took 197 to 206 ms. After two warmups we measured one full 24-tick orbit including animation, bin maintenance, shading and writes.

One moving marker affected a median of 45 of 82,944 tiles. Three frames had zero changed pixels because of occlusion. Restricting the comparison to the 21 frames with visible changes gives 1,325×. Over the full cycle individual ratios ranged from 559× to 2,140×. Moving all markers affected a median of 11,326 tiles. This is a comparison against full redraw, not against another retained renderer.

The Metal run uses [the orrery](../../examples/scenes/orrery.fbs), 505 bodies after expansion, four moving weights, a 960 × 960 image, 16 × 16 tiles and four samples per pixel. The GPU column measures command-buffer execution. Wall time starts before motion and scheduling and ends after synchronization and retirement of the tile list. All 96 pairs matched before video encoding. The summary excludes the first two frames. A median of 532.5 of 3,600 tiles were drawn. CPU and GPU workloads differ, so their times cannot establish a CPU versus GPU speed ratio.

Static views with local motion benefit most. A camera change, global lighting change or different visibility model can invalidate the whole image. The current scene compiler fixes the camera and light. It supports spheres and capsules with analytic intersections, plus rings and radial arrays expanded at compile time. It does not load triangle meshes or compute global illumination.
