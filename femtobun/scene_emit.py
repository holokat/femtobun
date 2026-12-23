"""Emit bounded scene state, tile scheduling, and matching CPU and Metal renderers."""

from __future__ import annotations

from .scene import Scene
from .scene_shader import shader_source


def _dimensions(scene: Scene) -> str:
    return f"""// Femtobun scene/0. Width, height and tile size are in pixels.
#define FBU_WIDTH {scene.width}u
#define FBU_HEIGHT {scene.height}u
#define FBU_TILE {scene.tile}u
#define FBU_N {len(scene.objects)}u
#define FBU_WORDS ((FBU_N+31u)/32u)
#define FBU_COLS ((FBU_WIDTH+FBU_TILE-1u)/FBU_TILE)
#define FBU_ROWS ((FBU_HEIGHT+FBU_TILE-1u)/FBU_TILE)
#define FBU_TILES (FBU_COLS*FBU_ROWS)
#define FBU_PIXELS (FBU_WIDTH*FBU_HEIGHT)
"""


def _floats(values) -> str:
    return ", ".join(f"{v:.9e}f" for v in values)


def _records(scene: Scene) -> str:
    index = {obj.id: i for i, obj in enumerate(scene.objects)}
    lines = ["static const uint fbu_ids[FBU_N] = {" + ", ".join(map(str, index)) + "};",
             "static const FbuBody fbu_initial[FBU_N] = {"]
    for obj in scene.objects:
        fields = (*obj.a, obj.radius, *obj.b, obj.roughness, *obj.color, 0)
        lines.append("    {" + _floats(fields) + "},")
    lines.append("};")
    lines.append(f"#define FBU_TRACKS {len(scene.orbits)}u")
    if scene.orbits:
        lines.append("static const FbuOrbit fbu_tracks[FBU_TRACKS] = {")
        for o in scene.orbits:
            lines.append(f"    {{{index[o.id]}, {o.period}, {o.phase}, " +
                         _floats((*o.u, *o.v)) + "},")
        lines.append("};")
    return "\n".join(lines) + "\n"


_STATE = r"""
_Static_assert(sizeof(FbuBody) == 48, "Metal scene records require 12 floats");
typedef struct {
    uint index, period, phase;
    float ux, uy, uz, vx, vy, vz;
} FbuOrbit;

// All arrays are caller-owned. Keep large scenes off the stack.
typedef struct {
    FbuBody bodies[FBU_N];
    uint bins[FBU_TILES * FBU_WORDS];
    uint tiles[FBU_TILES];
    uint16_t coverage[FBU_TILES];
    uint8_t pending[FBU_TILES];
    uint count;
} FbuScene;
"""

_SCHEDULE = r"""
static inline void fbu_mark(FbuScene *s, uint tile) {
    if (!s->pending[tile]) {
        s->pending[tile] = 1;
        s->tiles[s->count++] = tile;
    }
}

void fbu_redraw(FbuScene *s) {
    for (uint i = 0; i < FBU_TILES; ++i) fbu_mark(s,i);
}

// Project both the visible primitive and the entire path of its shadow to
// z=0. The penumbra and off-axis capsule radius are bounded in the scene spec.
static void fbu_index(FbuScene *s, uint i, FbuBody b, int add) {
    if (b.radius == 0.0f) return;
    float pad = 1.4f*b.radius + 0.11f*fmaxf(b.az,b.bz) + 2.0f;
    float lx = fminf(b.ax,b.bx) - b.radius - 0.5f;
    float ly = fminf(b.ay,b.by) - b.radius - 0.5f;
    float hx = fmaxf(b.ax,b.bx) + b.radius + 0.5f;
    float hy = fmaxf(b.ay,b.by) + b.radius + 0.5f;
    float sx = fminf(b.ax+0.48f*b.az,b.bx+0.48f*b.bz) - pad;
    float sy = fminf(b.ay+0.68f*b.az,b.by+0.68f*b.bz) - pad;
    float left = fminf(b.ax,b.bx) - pad;
    float top = fminf(b.ay,b.by) - pad;
    float right = fmaxf(b.ax+0.48f*b.az,b.bx+0.48f*b.bz) + pad;
    float bottom = fmaxf(b.ay+0.68f*b.az,b.by+0.68f*b.bz) + pad;
    if (right < 0 || bottom < 0 || left >= FBU_WIDTH || top >= FBU_HEIGHT) return;
    uint x0 = (uint)fmaxf(0,left)/FBU_TILE, y0 = (uint)fmaxf(0,top)/FBU_TILE;
    uint x1 = (uint)fminf(FBU_WIDTH-1u,right)/FBU_TILE;
    uint y1 = (uint)fminf(FBU_HEIGHT-1u,bottom)/FBU_TILE;
    // The sweep cannot move perpendicular to the projected light ray.
    // Bound this coordinate as a strip, expanded by half a tile at each end.
    float da = 0.68f*b.ax - 0.48f*b.ay, db = 0.68f*b.bx - 0.48f*b.by;
    float band = b.radius + 0.074f*fmaxf(b.az,b.bz) + 1.0f + 0.58f*FBU_TILE;
    float dmin = fminf(da,db)-band, dmax = fmaxf(da,db)+band;
    uint bit = 1u << (i%32u);
    for (uint y = y0; y <= y1; ++y) {
        for (uint x = x0; x <= x1; ++x) {
            float d = FBU_TILE*(0.68f*(x+0.5f) - 0.48f*(y+0.5f));
            if (d < dmin || d > dmax) continue;
            uint tile = y*FBU_COLS+x;
            uint *word = &s->bins[tile*FBU_WORDS + i/32u];
            *word = add ? (*word | bit) : (*word & ~bit);
            // Keep the caster indexed along the whole sweep: a receiver can
            // enter later. Redraw the gap only if it contains geometry now.
            float xlo = x*FBU_TILE, ylo = y*FBU_TILE;
            float xhi = xlo+FBU_TILE, yhi = ylo+FBU_TILE;
            int visible = xhi >= lx && yhi >= ly && xlo <= hx && ylo <= hy;
            int floor_shadow = xhi >= sx && yhi >= sy;
            if (visible) {
                if (add) ++s->coverage[tile];
                else --s->coverage[tile];
            }
            if (visible || floor_shadow || s->coverage[tile]) fbu_mark(s,tile);
        }
    }
}

static void fbu_replace(FbuScene *s, uint i, FbuBody next) {
    FbuBody old = s->bodies[i];
    if (!memcmp(&old,&next,sizeof(next))) return;
    fbu_index(s,i,old,0);
    s->bodies[i] = next;
    fbu_index(s,i,next,1);
}

int fbu_set(FbuScene *s, uint id, FbuBody b) {
    if (!s || !(b.radius == 0 || (b.radius >= 0.25f && b.radius <= 4096.0f)) ||
        !(fabsf(b.ax) <= 32768 && fabsf(b.ay) <= 32768 && fabsf(b.bx) <= 32768 &&
          fabsf(b.by) <= 32768 && b.az >= b.radius && b.az <= 32768 &&
          b.bz >= b.radius && b.bz <= 32768 && b.red >= 0 && b.red <= 1 &&
          b.green >= 0 && b.green <= 1 && b.blue >= 0 && b.blue <= 1 &&
          b.roughness >= 0 && b.roughness <= 1)) return 0;
    b.pad = 0;
    for (uint i = 0; i < FBU_N; ++i) {
        if (id == fbu_ids[i]) {
            fbu_replace(s,i,b);
            return 1;
        }
    }
    return 0;
}

void fbu_advance(FbuScene *s, uint tick) {
#if FBU_TRACKS
    for (uint k = 0; k < FBU_TRACKS; ++k) {
        FbuOrbit o = fbu_tracks[k];
        uint phase = (tick % o.period + o.phase) % o.period;
        double angle = 6.283185307179586 * phase / o.period;
        double c = cos(angle), v = sin(angle);
        double dx = c*o.ux + v*o.vx, dy = c*o.uy + v*o.vy, dz = c*o.uz + v*o.vz;
        FbuBody base = fbu_initial[o.index], next = s->bodies[o.index];
        next.ax = (float)(base.ax+dx); next.ay = (float)(base.ay+dy);
        next.bx = (float)(base.bx+dx); next.by = (float)(base.by+dy);
        next.az = fmaxf(next.radius,(float)(base.az+dz));
        next.bz = fmaxf(next.radius,(float)(base.bz+dz));
        fbu_replace(s,o.index,next);
    }
#else
    (void)s; (void)tick;
#endif
}

void fbu_init(FbuScene *s) {
    memset(s,0,sizeof(*s));
    memcpy(s->bodies,fbu_initial,sizeof(s->bodies));
    fbu_redraw(s);
    for (uint i = 0; i < FBU_N; ++i) fbu_index(s,i,s->bodies[i],1);
    fbu_advance(s,0);
}

// Return the stable ID at a pixel center. Zero denotes the floor or outside.
uint fbu_pick(const FbuScene *s, uint x, uint y) {
    if (!s || x >= FBU_WIDTH || y >= FBU_HEIGHT) return 0;
    uint tile = (y/FBU_TILE)*FBU_COLS + x/FBU_TILE;
    FbuHit h = fbu_trace(s->bodies,s->bins + tile*FBU_WORDS,x+0.5f,y+0.5f);
    return h.index == FBU_N ? 0 : fbu_ids[h.index];
}

// Call only after a successful dispatch using the current tile list.
void fbu_complete(FbuScene *s) {
    for (uint i = 0; i < s->count; ++i) s->pending[s->tiles[i]] = 0;
    s->count = 0;
}

int fbu_render(FbuScene *s, uint *pixels, size_t count) {
    if (!s || !pixels || count < FBU_PIXELS) return -1;
    int work = (int)s->count;
    for (uint k = 0; k < s->count; ++k) {
        uint tile = s->tiles[k];
        uint left = (tile%FBU_COLS)*FBU_TILE, top = (tile/FBU_COLS)*FBU_TILE;
        const uint *mask = s->bins + tile*FBU_WORDS;
        for (uint y = top; y < top+FBU_TILE && y < FBU_HEIGHT; ++y) {
            for (uint x = left; x < left+FBU_TILE && x < FBU_WIDTH; ++x)
                pixels[y*FBU_WIDTH+x] = fbu_pixel(s->bodies,mask,x,y);
        }
    }
    fbu_complete(s);
    return work;
}

// Independent of indexing and dirty state. Intended for small validation scenes.
int fbu_reference(const FbuScene *s, uint *pixels, size_t count) {
    if (!s || !pixels || count < FBU_PIXELS) return 0;
    for (uint y = 0; y < FBU_HEIGHT; ++y)
        for (uint x = 0; x < FBU_WIDTH; ++x)
            pixels[y*FBU_WIDTH+x] = fbu_pixel(s->bodies,NULL,x,y);
    return 1;
}
"""


def emit_scene_c(scene: Scene) -> str:
    return _dimensions(scene) + shader_source(False) + _STATE + _records(scene) + _SCHEDULE


def emit_scene_metal(scene: Scene) -> str:
    return _dimensions(scene) + shader_source(True)
