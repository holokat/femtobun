"""One orthographic intersection and shading implementation for Clang and Metal."""

from __future__ import annotations

_C = r"""
#include <math.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
typedef uint32_t uint;
typedef float FbuVec __attribute__((ext_vector_type(3)));
#define V(x,y,z) ((FbuVec){(x),(y),(z)})
#define GLOBAL
#define FBU_CTZ(x) ((uint)__builtin_ctz(x))
#define FBU_SQRT(x) sqrtf(x)
"""

_METAL = r"""
#include <metal_stdlib>
using namespace metal;
typedef float3 FbuVec;
#define V(x,y,z) float3(x,y,z)
#define GLOBAL device
#define FBU_CTZ(x) ctz(x)
#define FBU_SQRT(x) sqrt(x)
"""

_SHARED = r"""
typedef struct {
    float ax, ay, az, radius;
    float bx, by, bz, roughness;
    float red, green, blue, pad;
} FbuBody;

static inline float fbu_sat(float a) {
    return a < 0.0f ? 0.0f : (a > 1.0f ? 1.0f : a);
}
static inline float fbu_dot(FbuVec a, FbuVec b) {
    return a.x*b.x + a.y*b.y + a.z*b.z;
}
static inline FbuVec fbu_unit(FbuVec v) {
    return v / FBU_SQRT(fbu_dot(v,v));
}
static inline float fbu_square(float x) { return x*x; }
static inline float fbu_lobe(float x) { return 1.0f / fbu_square(1.0f + x*x); }
static inline uint fbu_channel(float value) {
    // Linear radiance with a smooth shoulder, followed by a gamma approximation.
    return (uint)(255.0f * FBU_SQRT(value / (0.82f + value)) + 0.5f);
}

// Maximize center.z + sqrt(radius^2 - projected_distance^2) on a segment.
// Its interior critical point shifts along the projected axis by the tilt.
// Clamping to the segment handles both spherical end caps.
static inline float fbu_hit(FbuBody b, float x, float y) {
    float dx = b.bx-b.ax, dy = b.by-b.ay, dz = b.bz-b.az;
    float px = x-b.ax, py = y-b.ay, r = b.radius;
    float len2 = dx*dx + dy*dy;
    float t = dz > 0.0f ? 1.0f : 0.0f;
    if (len2 > 0.0000001f) {
        float cross2 = fbu_square(px*dy - py*dx);
        float slack = r*r*len2 - cross2;
        if (slack < 0.0f) return -1.0f;
        t = fbu_sat((px*dx + py*dy + dz*FBU_SQRT(slack/(len2+dz*dz))) / len2);
    }
    float d = r*r - fbu_square(px - t*dx) - fbu_square(py - t*dy);
    return d < 0.0f ? -1.0f : b.az + t*dz + FBU_SQRT(d);
}

static inline FbuVec fbu_normal(FbuBody b, FbuVec p) {
    FbuVec q = p - V(b.ax,b.ay,b.az);
    FbuVec axis = V(b.bx-b.ax,b.by-b.ay,b.bz-b.az);
    float len2 = fbu_dot(axis,axis);
    float t = len2 > 0.0f ? fbu_sat(fbu_dot(q,axis)/len2) : 0.0f;
    return fbu_unit(q-axis*t);
}

// Distance from the key-light ray to the projected capsule axis. A bounded
// penumbra approximates an area light. The tile index covers this entire cone.
static inline float fbu_visibility(FbuBody b, FbuVec p, FbuVec sun) {
    FbuVec a = V(b.ax,b.ay,b.az) - p;
    FbuVec axis = V(b.bx-b.ax,b.by-b.ay,b.bz-b.az);
    FbuVec projected = axis - sun * fbu_dot(axis,sun);
    float len2 = fbu_dot(projected,projected);
    float t = len2 > 1e-8f ? fbu_sat(-fbu_dot(a,projected)/len2) : 0.0f;
    FbuVec q = a + t*axis;
    float height = fbu_dot(q,sun);
    if (height <= 0.0f) return 1.0f;
    FbuVec off = q - height*sun;
    float blur = 0.65f + 0.060f * height;
    float d2 = fbu_dot(off,off);
    if (d2 >= fbu_square(b.radius+blur)) return 1.0f;
    float f = fbu_sat(0.5f + 0.5f*(FBU_SQRT(d2)-b.radius)/blur);
    return f*f*(3.0f-2.0f*f);
}

typedef struct { float depth; uint index; } FbuHit;
static inline FbuHit fbu_trace(GLOBAL const FbuBody *bodies,
                               GLOBAL const uint *mask, float x, float y) {
    float depth = 0.0f;
    uint hit = FBU_N;
    for (uint w = 0; w < FBU_WORDS; ++w) {
        uint bits = mask ? mask[w] : 0xffffffffu;
        while (bits) {
            uint i = 32u*w + FBU_CTZ(bits);
            bits &= bits - 1u;
            if (i >= FBU_N) break;
            FbuBody b = bodies[i];
            if (b.radius == 0.0f) continue;
            float d = fbu_hit(b,x,y);
            if (d > depth) { depth = d; hit = i; }
        }
    }
    FbuHit result = {depth,hit};
    return result;
}

static inline FbuVec fbu_radiance(GLOBAL const FbuBody *bodies,
                                 GLOBAL const uint *mask, float x, float y) {
    FbuHit nearest = fbu_trace(bodies,mask,x,y);
    uint hit = nearest.index;
    float depth = nearest.depth;
    FbuVec sun = fbu_unit(V(-0.48f,-0.68f,1.0f));
    FbuVec p = V(x,y,depth);
    float visibility = 1.0f;
    for (uint w = 0; w < FBU_WORDS && visibility > 0.0f; ++w) {
        uint bits = mask ? mask[w] : 0xffffffffu;
        while (bits) {
            uint i = 32u*w + FBU_CTZ(bits);
            bits &= bits - 1u;
            if (i >= FBU_N) break;
            if (i == hit || bodies[i].radius == 0.0f) continue;
            float v = fbu_visibility(bodies[i],p,sun);
            if (v < visibility) visibility = v;
        }
    }
    if (hit == FBU_N) {
        float u = x/FBU_WIDTH - 0.37f, v = y/FBU_HEIGHT - 0.31f;
        float wash = 1.0f/(1.0f + 1.6f*(u*u + v*v));
        return V(0.012f,0.028f,0.048f)*wash*(0.17f+0.83f*visibility);
    }
    FbuBody b = bodies[hit];
    FbuVec n = fbu_normal(b,p);
    FbuVec base = V(b.red,b.green,b.blue);
    float diffuse = fbu_sat(fbu_dot(n,sun));
    float gloss = 1.0f - b.roughness;
    float rim = 1.0f - fbu_sat(n.z);
    float fresnel = rim*rim*rim*rim;
    FbuVec r = n*(2.0f*n.z) - V(0,0,1);
    float soft = 0.051f + 0.23f*b.roughness;
    float studio = fbu_lobe((r.y+0.62f-0.30f*r.x)/soft)*fbu_sat(1.2f-1.5f*r.x);
    float strip = fbu_lobe((r.x-0.8f)/(0.7f*soft))*fbu_sat(-2.4f*r.z-0.12f);
    float spec = fbu_lobe((1.0f-fbu_sat(fbu_dot(r,sun)))/(soft*0.33f));
    FbuVec ambient = V(0.105f,0.144f,0.186f) * (1.0f-0.6f*n.y);
    FbuVec color = base*(ambient + V(1.42f,1.27f,1.12f)*(diffuse*visibility));
    FbuVec tint = base*0.72f + V(0.28f,0.28f,0.28f);
    color += tint*(0.12f+gloss*gloss)*(studio*(0.28f+2.9f*visibility)+spec*4.0f*visibility);
    color += V(0.57f,0.77f,1.0f)*(strip*gloss*1.25f + fresnel*0.24f);
    return color;
}

static inline uint fbu_pixel(GLOBAL const FbuBody *bodies, GLOBAL const uint *mask,
                             uint x, uint y) {
#ifdef FBU_AA4
    FbuVec color = 0.25f*(fbu_radiance(bodies,mask,x+0.125f,y+0.625f) +
                          fbu_radiance(bodies,mask,x+0.375f,y+0.125f) +
                          fbu_radiance(bodies,mask,x+0.625f,y+0.875f) +
                          fbu_radiance(bodies,mask,x+0.875f,y+0.375f));
#else
    FbuVec color = fbu_radiance(bodies,mask,(float)x+0.5f,(float)y+0.5f);
#endif
    return fbu_channel(color.x) | (fbu_channel(color.y)<<8u) |
           (fbu_channel(color.z)<<16u) | 0xff000000u;
}
"""

_KERNEL = """
kernel void fbu_tiles(device const FbuBody *bodies [[buffer(0)]],
                      device const uint *bins [[buffer(1)]],
                      device const uint *tiles [[buffer(2)]],
                      device uint *pixels [[buffer(3)]],
                      uint group [[threadgroup_position_in_grid]],
                      uint lane [[thread_index_in_threadgroup]],
                      uint lanes [[threads_per_threadgroup]]) {
    uint tile = tiles[group];
    uint left = (tile % FBU_COLS)*FBU_TILE, top = (tile / FBU_COLS)*FBU_TILE;
    for (uint i = lane; i < FBU_TILE*FBU_TILE; i += lanes) {
        uint x = left + i % FBU_TILE, y = top + i / FBU_TILE;
        if (x < FBU_WIDTH && y < FBU_HEIGHT)
            pixels[y*FBU_WIDTH+x] = fbu_pixel(bodies, bins + tile*FBU_WORDS, x, y);
    }
}
"""


def shader_source(metal: bool) -> str:
    return (_METAL if metal else _C) + _SHARED + (_KERNEL if metal else "")
