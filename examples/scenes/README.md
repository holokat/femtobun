# Retained 3D scenes

A scene stores objects, a spatial index and a list of tiles that need drawing. The host keeps the last image. Moving one object invalidates its old and new footprints, including potential changes to shadows and surfaces that were hidden. The caller supplies object edits or an animation tick. It does not have to calculate screen damage.

## First render

From the repository root on a Mac with Metal and Clang, render [the orrery](orrery.fbs) into a new directory. Video encoding requires FFmpeg with libx264. Omit `--video` to write just the first PNG and frame measurements.

```sh
python3 bench/scenes/run.py work/orrery --scene examples/scenes/orrery.fbs --frames 96 --video
```

[The smaller eclipse scene](eclipse.fbs) shows a sphere passing in front of and behind another object. Inspect it or generate both parts of a Metal application with these commands.

```sh
./fbu scene examples/scenes/eclipse.fbs
./fbu scene examples/scenes/eclipse.fbs --target c -o work/scene.h
./fbu scene examples/scenes/eclipse.fbs --target metal -o work/scene.metal
```

## Source

The experimental `femtobun.scene/0` format uses ASCII, one instruction per line. A `#` starts a comment. The source limit is 128 KiB. Scene source is separate from field graphs and integer modules.

```text
scene WIDTH HEIGHT TILE
ID sphere X Y Z R RED GREEN BLUE ROUGH
ID capsule AX AY AZ BX BY BZ R RED GREEN BLUE ROUGH
FIRST ring SEGMENTS CX CY CZ UX UY UZ VX VY VZ R RED GREEN BLUE ROUGH
FIRST radial SOURCE TOTAL CX CY
orbit ID PERIOD PHASE UX UY UZ VX VY VZ
follow ID RING PERIOD PHASE
```

- The first line sets the image dimensions, each 1 to 4,096 pixels, and a tile edge of 8, 16 or 32. The orthographic camera looks down the z axis. Right is +x, down is +y, and +z points toward the viewer. The floor is at zero. World units equal pixels.
- Each ID is a unique positive 31-bit integer. The scene supports 1 to 512 bodies after expansion. Radius ranges from 0.25 to 4,096. Both endpoints must be at least one radius above the floor. Color and roughness range from 0 to 1.
- A ring connects 6 to 192 samples of `C + U cos(t) + V sin(t)` with rounded line segments. IDs start at FIRST and increase by one per segment. The end connects to the first point.
- A radial array reuses an earlier body's initial shape and material. TOTAL counts the original. The other TOTAL minus one bodies rotate about (CX, CY) at equal angular intervals. The generated IDs begin at FIRST. Copies are independent after compilation.
- An orbit translates both endpoints from their original positions. The phase angle is `2π × ((tick + PHASE) mod PERIOD) / PERIOD`. PERIOD is an integer from 1 to 65,535. PHASE is a nonnegative integer below PERIOD. Each target can have one track. A follow instruction borrows U and V from a prior ring. Place the object's initial center at the ring center to follow the rail. The track follows the continuous ellipse, while the rail uses straight segments.
- The compiler checks each orbit's coordinate extrema using the length of the two coefficients on that axis. It rejects possible floor penetration. Motion is kinematic. The renderer does not resolve collisions.

## Host API

Compile the generated header in one translation unit with Clang in C11 mode. It uses Clang vector types. Link the math library if required. Avoid fast math. The host supplies a suitably aligned `FbuScene` and a separate persistent array of `FBU_PIXELS` 32-bit words. Large scenes should use heap or static storage. The renderer allocates no heap memory.

```c
#include "scene.h"

static FbuScene state;
static uint32_t pixels[FBU_PIXELS];

int frame(uint32_t tick) {
    fbu_advance(&state, tick);
    return fbu_render(&state, pixels, FBU_PIXELS);
}

int main(void) {
    fbu_init(&state);
    return frame(0) < 0;
}
```

- `fbu_init` builds the tile index, advances to tick zero and requests a full draw. Keep state and pixels together for all subsequent frames.
- `fbu_set(&state, id, body)` returns 1 for a valid replacement and 0 for failure. Use the same endpoints for a sphere. Set the radius to zero to hide an object. To restore it, submit the saved body. Edits can be batched. Never write the state arrays directly. A later `fbu_advance` recomputes tracked positions from the compiled base pose and preserves material and radius changes.
- `fbu_pick(&state, x, y)` returns the current nearest ID at pixel center. It returns zero on the floor or outside the frame. Equal depths favor the earlier declaration.
- `fbu_render` returns the number of tiles drawn or -1 on a null pointer or insufficient capacity. Failure leaves outstanding work pending. Packed words have red in the low byte, then green, blue and opaque alpha. Define `FBU_AA4` to average four subpixel radiance samples. Call `fbu_redraw` when replacing a pixel buffer or requiring a complete redraw.
- `fbu_reference` bypasses the index and tests every body for each pixel. Use it on small validation scenes. It shares the shading equations with both optimized paths.

For Metal, generate the matching C header and Metal source from the same scene. Use the CPU scheduler and dispatch one threadgroup per pending tile. The example uses 64 threads per group. Bind bodies, bin masks, tile IDs and the persistent output at indices 0 to 3. Skip empty lists. Only call `fbu_complete` after the GPU successfully consumes that exact state. Avoid concurrent mutation. See the [shared-buffer host](../../bench/scenes/render.m).

## Why the shadow bounds work

Lighting uses one fixed key direction proportional to (-0.48, -0.68, 1), a bounded soft shadow approximation and studio reflections. A point at height z projects onto the floor at (x + 0.48z, y + 0.68z). Receivers above the floor can lie anywhere along the sweep. Each tile has a bit mask of candidate bodies and a count of bodies whose visible bounds intersect it.

For a blocker of radius r and maximum center height Z, the penumbra test has support up to `r + 0.65 + 0.06h` at distance h along the light ray. Because its normalized vertical component exceeds 0.768 and receivers are above the floor, `h ≤ (Z + r + 0.65) / (0.768 - 0.06)`. Projecting the support into screen coordinates gives a conservative axis margin of `1.4r + 0.11Z + 2` pixels. A second bound uses `0.68x - 0.48y`, which stays constant along the projected light ray. This trims the corners of a rectangular sweep.

A receiver entering the gap later must still find the caster. The index therefore keeps the whole bounded sweep. Only the redraw list skips tiles in the gap where neither the visible body nor its floor shadow overlaps and no other body can receive a shadow. Changing the light model requires changing these bounds too.
