# Lakehouse

Explore a mountain lake in a native macOS app. The scene includes 927,641 triangles, a cedar cabin, a dock, a floating canoe, grass, reeds, pines, a mountain range, procedural clouds and planar reflections.

## Run the playground

Build on a Mac with Metal, an Apple Clang toolchain and Python 3.9 or newer. These commands use the repository root as the working directory.

```sh
python3 bench/lake/run.py work/lake --app
open work/lake/Lakehouse.app
```

The app includes its shaders and builds the landscape locally at launch. It has no network or asset downloads. The scene renders at 1920 × 1080 as the window resizes.

| Control | Action |
|---|---|
| Drag | Look around |
| W A S D | Fly forward, left, back or right |
| Q and E | Descend and ascend |
| Shift | Move faster |
| Scroll | Move along the viewing direction |
| V | Cycle through four viewpoints |
| Space | Freeze the wind and water while keeping the camera movable |
| 1 to 5 or method name | Change the active implementation |
| B or Compare this view | Measure all five methods at the current camera position and animation tick |
| Escape | Cancel an active measurement |
| H | Hide or show the controls |
| R | Reset the camera, clock, method and results |

The camera stays inside the landscape and above the water and ground. It can pass through foliage. The cabin is an exterior model.

The live GPU readout uses the last block of 24 frames. **Compare this view** freezes the scene and checks each method against the generated tile. It takes 50 GPU measurements per method after five warmups per method. It then measures the field alone over 30 batches per method. The previous comparison stays visible when you move. Choose another method to see the generated tile's time relative to that method. Keys 1 and 2 both use the full grid as the comparison.

## What Femtobun does

The generated C code for [ridge.fbf](../../examples/fields/ridge.fbf) supplies terrain relief at startup. All five versions use that terrain. [Lake.fbf](../../examples/fields/lake.fbf) defines eight waves and combines them into four channels. They control the water surface, tree and grass motion, and the pitch and height of the canoe. The field repeats every 128 animation ticks. The 24 Hz clock and wave amplitudes are artistic choices.

Femtobun proves that the 2048 × 2048 field repeats every 256 cells on both axes. One 256 × 256 tile holds all four float channels in 1 MiB. A full grid needs 64 MiB. The two inline methods evaluate the formula at each lookup and require no field grid. The comparison harness keeps the different buffers resident to avoid timing allocation. These figures describe field storage per method, not total app memory.

The host uses Objective-C++, AppKit and MetalKit. All five paths use the same mesh, 3072 × 3072 shadow map, reflection pass, main view, water composite and tone mapping. Metal function constants specialize the lookups for each path. The hand-written controls evaluate the same integer phases and use the same interpolation. The compiler uses safe Metal math with floating-point contraction disabled for all versions.

## Results on Apple M2 Max

Both runs used macOS 27.3 and Apple Clang 21.0.0. The table shows median GPU time in milliseconds per complete offscreen frame and microseconds per isolated field build. Lower is better.

| Key and method | Field storage | Frame, run 1 (ms) | Frame, run 2 (ms) | Field, run 1 (µs) | Field, run 2 (µs) |
|---|---:|---:|---:|---:|---:|
| 1. Femtobun tile | 1 MiB | 5.741 | 6.766 | 5.68 | 5.95 |
| 2. Hand-written Metal full grid | 64 MiB | 5.823 | 7.134 | 193.54 | 197.30 |
| 3. Hand-written Metal tile | 1 MiB | 5.651 | 6.910 | 5.51 | 6.02 |
| 4. Hand-written Metal inline | No grid | 5.844 | 6.965 | Inline | Inline |
| 5. Femtobun inline | No grid | 5.890 | 7.012 | Inline | Inline |

Against a full grid, Femtobun cut median frame time by **1.4% and 5.2%**. It built the field **34.1× and 33.1× faster**. The full grid itself took about 0.2 ms to build. The render passes still had to draw the same geometry and shade the same pixels.

The manual tile already uses the same periodicity. Femtobun took 1.6% more frame time in the first run and 2.1% less in the second. Neither implementation consistently led. Against hand-written inline evaluation the generated tile used 1.8% and 2.9% less frame time. The gap between runs was larger than most differences among methods. These results do not establish a general rendering speedup.

## Reproduce the comparison

```sh
python3 bench/lake/run.py work/lake-run
python3 bench/lake/run.py work/lake-check --check
python3 bench/lake/run.py bench/lake/m2-max/run-1 --summary
python3 bench/lake/run.py bench/lake/m2-max/run-2 --summary
```

The first command checks every RGBA8 pixel at 128 poses, then measures five passes over that path. All controls matched the generated tile byte for byte in both runs. The second command tests the camera, mode changes, pause, control wiring and comparison logic offscreen and writes inspection images.

Each timed run has 640 frames per method after warmup. At each pose every method takes each position in the order once. GPU timestamps cover field computation through the final composite. Wall time also includes encoding, submission and waiting for completion. Shader compilation, mesh generation, validation readback, window presentation and the controls are outside the timings. These numbers do not measure displayed frame rate.

The field test uses 96 timed batches of 16 dispatches per method, after three warmup batches. Separate compute encoders write the same tracked buffer, with a new tick each time. The elapsed GPU time per batch is divided by 16. The isolated measurements include dispatch costs and can overlap differently with other GPU work in a full frame.

Percent changes use 100 × (1 − median Femtobun time / median control time). Field speedups divide the control median by the Femtobun median. The command also reports the median of per-pose ratios separately. It can differ from the ratio of medians.

Raw data for [run 1](m2-max/run-1) and [run 2](m2-max/run-2) includes frame times, independent field timings and per-pose pixel comparisons.
