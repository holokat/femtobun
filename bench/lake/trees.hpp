#pragma once
#include "mesh.hpp"

// Layered alpine conifers for the lake scene.  Foliage cards use the renderer's
// soft two-sided pine material, while the small exposed framework keeps each
// silhouette readable against the water and distant slopes.
namespace lake_trees {

constexpr float kPi = 3.14159265358979323846f;

struct Rng {
    uint32_t state;
    explicit Rng(unsigned seed) : state(seed ? seed : 0x9e3779b9u) {}
    uint32_t next() {
        state ^= state << 13;
        state ^= state >> 17;
        state ^= state << 5;
        return state;
    }
    float unit() { return float(next() & 0x00ffffffu) / 16777215.0f; }
    float signedUnit() { return unit() * 2.0f - 1.0f; }
};

inline V blend(V a, V b, float t) { return a * (1.0f - t) + b * t; }
inline V radial(float angle) { return V{cosf(angle), 0.0f, sinf(angle)}; }

inline V needleColor(bool gold, float elevation, float sparkle, Rng& rng) {
    if (gold) {
        V shade = blend(rgb(0x6f4b18), rgb(0xd39735), 0.28f + elevation * 0.57f);
        return blend(shade, rgb(0xf0c763), sparkle * (0.11f + 0.12f * rng.unit()));
    }
    V shade = blend(rgb(0x031b1d), rgb(0x245338), 0.22f + elevation * 0.60f);
    return blend(shade, rgb(0x5d8b43), sparkle * (0.07f + 0.10f * rng.unit()));
}

// Overlap rings with different angular offsets. The lower edges split
// into long tips, with a second, shaded set of triangles underneath.
inline void pine(Mesh& m, V foot, float height, unsigned seed, int lod, bool gold = false) {
    Rng rng(seed);
    int material = gold ? 6 : 5;
    int layers = lod == 0 ? 15 : lod == 1 ? 10 : 6;
    int arms = lod == 0 ? 13 : lod == 1 ? 9 : 6;
    float radius = height * (.14f + .056f * rng.unit());
    float start = .11f + .14f * rng.unit();
    V lean = radial(6.28f * rng.unit()) * (.036f * height * rng.unit());
    auto axis = [&](float t) { return foot + V{0, height * t, 0} + lean * (t * t); };
    m.rod(foot, axis(.69f), height * .012f, lod ? 4 : 8, rgb(0x553220), 1);
    for (int i = 0; i < layers; ++i) {
        float t = float(i) / (layers - 1);
        float y = start + t * (.88f - start);
        float width = radius * powf(1.f - .91f * t, .79f) * (.92f + .17f * rng.unit());
        float rotation = 2.f * kPi * rng.unit();
        V apex = axis(std::min(1.f, y + .19f + .046f * rng.unit()));
        V trunk = axis(y + .02f);
        V ends[14];
        for (int j = 0; j < arms; j++) {
            float a = rotation + (j + .16f * rng.signedUnit()) * 2.f * kPi / arms;
            ends[j] = axis(y) + radial(a) * width * (.76f + .32f * rng.unit())
                      + V{0, width * .21f * rng.signedUnit(), 0};
        }
        ends[arms] = ends[0];
        for (int j = 0; j < arms; j++) {
            V a = ends[j], b = ends[j + 1];
            V col = needleColor(gold, t, rng.unit() * (.38f + .62f * t), rng)
                    * (.58f + .48f * rng.unit());
            if (lod >= 2) {
                m.tri(apex, a, b, col, material);
                m.tri(trunk, b, a, col * .51f, material);
                continue;
            }
            V fork = (a + b) * .5f;
            V mid = blend(fork, apex, .28f);
            V tip = fork + (fork - trunk) * (.16f + .22f * rng.unit())
                  - V{0, width * (.07f + .22f * rng.unit()), 0};
            m.tri(apex, a, mid, col, material);
            m.tri(apex, mid, b, col * .90f, material);
            m.tri(a, tip, mid, col * 1.25f, material);
            m.tri(mid, tip, b, col * 1.13f, material);
            m.tri(trunk, b, tip, col * .46f, material);
            m.tri(trunk, tip, a, col * .44f, material);
            if (lod == 0) {
                for (int side : {-1, 1}) {
                    V wing = side == 1 ? a : b;
                    V spur = blend(tip, wing, .57f) + (wing - trunk) * .25f;
                    spur.y -= width * .21f * rng.unit();
                    m.tri(mid, wing, spur, col * .78f, material);
                    m.tri(mid, spur, tip, col * 1.26f, material);
                    V needle = blend(wing,spur,.42f) + .24f*(wing-trunk);
                    needle.y -= .10f*width;
                    m.tri(blend(mid,wing,.57f),needle,spur,col*.91f,material);
                    m.tri(blend(mid,tip,.62f),spur,blend(tip,needle,.32f),col*1.14f,material);
                }
            }
        }
    }
}
}  // namespace lake_trees
using lake_trees::pine;
