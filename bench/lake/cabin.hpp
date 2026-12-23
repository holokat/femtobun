#pragma once

#include "mesh.hpp"

// Alpine cedar A-frame.  The glazed
// gable looks toward +Z/the lake, while the service wall settles into the rise.
// Main cabin: x=5, z=-1; deck: z=2.6..4.6; dock leads from x=2.7 toward +Z.
inline void buildCabin(Mesh& m) {
    auto p = [](float x, float y, float z) { return V{x, y, z}; };
    const V cedar = rgb(0x6B3E29), cedarLight = rgb(0xA76B42), cedarDark = rgb(0x382018);
    const V cedarEdge = rgb(0xC48755), charcoal = rgb(0x17191A), seam = rgb(0x303235);
    const V stone = rgb(0x4A4A45), stoneLight = rgb(0x756F65), iron = rgb(0x1C2021);
    const V glass = rgb(0xD6A45E) * 1.3f, glassHot = rgb(0xFFD18A) * 1.3f;
    const V curtain = rgb(0xD7B77D), lamp = rgb(0xFFB14A) * 3.0f;
    const V red = rgb(0x892121), redHi = rgb(0xBB3021), rope = rgb(0xBFA778);
    const V moss = rgb(0x31443A), canvas = rgb(0xC2A57B), black = rgb(0x101112);

    // Pier feet and a low stone foundation follow the bank down toward water.
    for (int i = 0; i < 5; ++i) {
        float x = 1.25f + i * 1.88f;
        m.box(p(x, 0.78f, -3.7f), p(0.48f, 1.12f, 0.48f), stone, 0);
        m.box(p(x, 0.78f, 2.00f), p(0.42f, 1.10f, 0.42f), stoneLight, 0);
    }
    m.box(p(5.0f, 1.12f, -1.0f), p(8.15f, 0.36f, 6.9f), stone, 0);
    m.box(p(5.0f, 1.36f, -1.0f), p(7.92f, 0.22f, 6.68f), cedarDark, 1);

    // Continuous sheathing closes the gaps between siding courses from every angle.
    for(float x : {.978f,9.022f})m.box(p(x,2.5f,-1.f),p(.08f,2.20f,6.8f),cedarDark,1);
    m.box(p(5.f,2.50f,-4.29f),p(8.12f,2.20f,.08f),cedarDark,1);
    m.tri(p(.84f,3.45f,-4.37f),p(9.16f,3.45f,-4.37f),p(5.f,8.24f,-4.37f),cedar,1);
    for(int side : {-1,1}) {
        m.beam(p(5.f,8.22f,-4.47f),p(5.f+side*4.2f,3.48f,-4.47f),.19f,.16f,cedarDark,1);
    }
    // Warm, staggered cedar board courses on the visible side walls.
    for (int row = 0; row < 12; ++row) {
        float y = 1.52f + row * 0.178f;
        V tone = (row % 4 == 0) ? cedarLight : (row % 3 == 0 ? cedarDark : cedar);
        m.box(p(0.91f, y, -1.0f), p(0.105f, 0.155f, 6.76f), tone, 1);
        m.box(p(9.09f, y, -1.0f), p(0.105f, 0.155f, 6.76f), tone, 1);
        m.box(p(5.0f, y, -4.36f), p(8.02f, 0.155f, 0.10f), tone, 1);
    }
    // Front-gable side jambs, a sheltered service door, and small rear window.
    m.box(p(1.10f, 2.58f, 2.58f), p(0.30f, 2.42f, 0.30f), cedarDark, 1);
    m.box(p(8.90f, 2.58f, 2.58f), p(0.30f, 2.42f, 0.30f), cedarDark, 1);
    m.box(p(5.0f, 1.46f, 2.69f), p(7.82f, 0.13f, 0.16f), cedarEdge, 1);
    m.box(p(8.65f, 2.58f, -1.55f), p(0.14f, 2.05f, 1.12f), black, 0);
    m.box(p(8.53f, 2.58f, -1.55f), p(0.08f, 1.82f, 0.93f), cedar, 1);
    m.rod(p(8.42f, 2.58f, -1.00f), p(8.42f, 2.58f, -0.78f), 0.045f, 8, iron, 2);
    m.box(p(4.9f, 3.25f, -4.42f), p(2.24f, 1.34f, 0.08f), glass * 0.58f, 3);
    m.box(p(4.9f, 3.25f, -4.48f), p(2.50f, 1.60f, 0.10f), cedarDark, 1);
    m.box(p(4.9f, 3.25f, -4.56f), p(2.25f, 1.35f, 0.04f), glass * 0.62f, 3);

    // The front is a tall triangular lantern, divided into irregular warm panes.
    const float fz = 2.645f;
    m.quad(p(1.25f, 1.52f, fz), p(4.92f, 1.52f, fz), p(4.92f, 3.45f, fz), p(1.25f, 3.45f, fz), glass * 0.80f, 3);
    m.quad(p(5.08f, 1.52f, fz), p(8.75f, 1.52f, fz), p(8.75f, 3.45f, fz), p(5.08f, 3.45f, fz), glass * 0.66f, 3);
    m.tri(p(1.28f, 3.55f, fz), p(4.92f, 3.55f, fz), p(4.92f, 7.73f, fz), glassHot * 0.83f, 3);
    m.tri(p(5.08f, 3.55f, fz), p(8.72f, 3.55f, fz), p(5.08f, 7.73f, fz), glass * 0.74f, 3);
    // Side panels close the join between the window and the roof.
    m.quad(p(1.48f, 1.72f, 2.616f), p(2.66f, 1.72f, 2.616f), p(2.42f, 5.00f, 2.616f), p(1.48f, 4.15f, 2.616f), curtain * 0.72f, 0);
    m.quad(p(7.55f, 1.72f, 2.616f), p(8.48f, 1.72f, 2.616f), p(8.48f, 4.52f, 2.616f), p(7.30f, 5.45f, 2.616f), curtain * 0.58f, 0);
    // Dark steel mullions trace the gable and give the glass a graphic silhouette.
    for (int i = 0; i < 7; ++i) {
        float x = 1.28f + i * 1.24f;
        float top = 3.62f + 1.11f * (x < 5.0f ? (x - 1.28f) : (8.72f - x));
        m.beam(p(x, 1.43f, 2.70f), p(x, top, 2.70f), 0.07f, 0.07f, iron, 2);
    }
    m.beam(p(1.18f, 3.50f, 2.69f), p(5.0f, 7.96f, 2.69f), 0.10f, 0.08f, iron, 2);
    m.beam(p(8.82f, 3.50f, 2.69f), p(5.0f, 7.96f, 2.69f), 0.10f, 0.08f, iron, 2);
    m.beam(p(1.18f, 3.48f, 2.69f), p(8.82f, 3.48f, 2.69f), 0.09f, 0.07f, iron, 2);
    m.beam(p(5.0f, 1.40f, 2.69f), p(5.0f, 7.96f, 2.69f), 0.105f, 0.08f, iron, 2);

    // A deep charcoal standing-seam roof, deliberately oversized against snow and rain.
    m.quad(p(0.42f, 3.22f, -5.18f), p(5.0f, 8.25f, -5.18f), p(5.0f, 8.25f, 3.18f), p(0.42f, 3.22f, 3.18f), charcoal, 2);
    m.quad(p(5.0f, 8.25f, -5.18f), p(9.58f, 3.22f, -5.18f), p(9.58f, 3.22f, 3.18f), p(5.0f, 8.25f, 3.18f), charcoal, 2);
    m.beam(p(5.0f, 8.33f, -5.23f), p(5.0f, 8.33f, 3.25f), 0.12f, 0.10f, seam, 2);
    for (int i = 1; i < 8; ++i) {
        float t = i / 8.0f;
        float lx = 5.0f - 4.52f * t, rx = 5.0f + 4.52f * t;
        float y = 8.29f - 4.962f * t;
        m.beam(p(lx, y, -5.21f), p(lx, y, 3.22f), 0.032f, 0.032f, seam, 2);
        m.beam(p(rx, y, -5.21f), p(rx, y, 3.22f), 0.032f, 0.032f, seam, 2);
    }
    // Chimney sits on the rear roof, capped and soot-darkened.
    m.box(p(3.12f, 6.84f, -2.85f), p(0.72f, 3.25f, 0.72f), stone, 0);
    m.box(p(3.12f, 8.49f, -2.85f), p(0.92f, 0.18f, 0.92f), iron, 2);
    m.box(p(3.12f, 8.64f, -2.85f), p(0.66f, 0.16f, 0.66f), black, 0);

    // Deck boards point toward the lake; their gaps and low railing catch raking sun.
    m.box(p(5.0f, 1.32f, 3.60f), p(8.20f, 0.20f, 2.02f), cedarDark, 1);
    for (int i = 0; i < 28; ++i) {
        float z = 2.66f + i * 0.068f;
        m.box(p(5.0f, 1.445f, z), p(8.03f, 0.045f, 0.052f), (i % 5 == 0 ? cedarLight : cedar), 1);
    }
    for (int i = 0; i < 5; ++i) {
        float x = i == 1 ? 3.36f : 1.16f + i * 1.92f;
        m.box(p(x, 0.70f, 4.46f), p(0.17f, 1.48f, 0.17f), cedarDark, 1);
        m.rod(p(x, 1.42f, 4.48f), p(x, 2.05f, 4.48f), 0.035f, 8, iron, 2);
    }
    for (float h : {1.75f, 2.05f}) {
        float radius = h > 2 ? .042f : .018f;
        for (float x : {1.16f, 8.84f})
            m.rod(p(x,h,4.48f), p(x,h,2.79f), radius, 8, iron, 2);
        m.rod(p(1.16f,h,4.48f), p(2.06f,h,4.48f), radius, 8, iron, 2);
        m.rod(p(3.36f,h,4.48f), p(8.84f,h,4.48f), radius, 8, iron, 2);
    }
    for (float x : {2.06f}) m.rod(p(x,1.42f,4.48f),p(x,2.05f,4.48f),.035f,8,iron,2);
    // Open central steps down to the small foot pier.
    for (int i = 0; i < 3; ++i)
        m.box(p(2.72f, 1.20f - i * 0.20f, 4.68f + i * 0.32f), p(1.28f, 0.16f, 0.58f), cedar, 1);

    // Two low chairs, a table, lanterns and firewood.
    for (int side : {-1, 1}) {
        float x = 5.25f + side * 1.25f;
        m.box(p(x, 1.78f, 3.52f), p(0.86f, 0.12f, 0.80f), canvas, 0);
        m.box(p(x, 2.15f, 3.82f), p(0.86f, 0.72f, 0.11f), cedarDark, 1);
        for (int leg : {-1, 1}) m.rod(p(x + leg * 0.32f, 1.38f, 3.30f), p(x + leg * 0.32f, 1.75f, 3.30f), 0.055f, 8, iron, 2);
    }
    m.rod(p(5.0f, 1.46f, 3.48f), p(5.0f, 2.03f, 3.48f), 0.09f, 8, iron, 2);
    m.ellipsoid(p(5.0f, 2.04f, 3.48f), p(0.68f, 0.08f, 0.68f), 16, cedarLight, 1);
    m.box(p(7.65f, 1.75f, 3.03f), p(0.82f, 0.55f, 0.42f), black, 0);
    for (int i = 0; i < 4; ++i) m.rod(p(7.35f + i * 0.20f, 1.72f, 2.82f), p(7.35f + i * 0.20f, 1.72f, 3.22f), 0.10f, 8, cedar, 1);
    for (float x : {2.0f, 7.95f}) {
        m.rod(p(x, 1.48f, 4.08f), p(x, 1.88f, 4.08f), 0.035f, 8, iron, 2);
        m.box(p(x, 1.92f, 4.08f), p(0.24f, 0.05f, 0.24f), iron, 2);
        m.ellipsoid(p(x, 2.065f, 4.08f), p(0.10f, 0.12f, 0.10f), 10, lamp, 4);
    }

    // Narrow foot pier and a longer floating dock, irregular boards and wet piling caps.
    m.box(p(2.72f, 0.76f, 5.45f), p(1.18f, 0.18f, 1.22f), cedarDark, 1);
    m.box(p(2.72f, 0.51f, 8.70f), p(1.48f, 0.18f, 5.34f), cedarDark, 1);
    for (int i = 0; i < 20; ++i) {
        float z = 6.10f + i * 0.27f;
        m.box(p(2.72f, 0.625f, z), p(1.36f, 0.045f, 0.235f), (i % 4 == 0 ? cedarLight : cedar), 1);
    }
    for (float z : {5.00f, 7.00f, 10.85f}) {
        m.rod(p(1.92f, -0.18f, z), p(1.92f, 1.16f, z), 0.11f, 10, cedarDark, 1);
        m.rod(p(3.52f, -0.18f, z), p(3.52f, 1.12f, z), 0.11f, 10, cedarDark, 1);
        m.ellipsoid(p(1.92f, 1.18f, z), p(0.18f, 0.09f, 0.18f), 10, iron, 2);
    }
    // A tied red canoe with a flared hull and open interior.
    auto hull = [&](float t, int side, int ring) {
        const float widths[] = {0, .40f, .56f, .49f, .32f, 0};
        const float levels[] = {-.13f, .05f, .47f, .47f, .15f, .15f};
        float flare = t*t*t*t;
        return p(.84f + side*widths[ring]*(1.f-t*t), levels[ring]+.21f*flare, 8.62f+2.47f*t);
    };
    for (int side : {-1,1}) for (int i = 0; i < 24; i++) {
        float a=i/12.f-1, b=(i+1)/12.f-1;
        for (int j = 0; j < 5; j++)
            m.quad(hull(a,side,j),hull(b,side,j),hull(b,side,j+1),hull(a,side,j+1),
                   j==2 ? cedarLight : j>=3 ? cedarDark : j==1 ? redHi : red,16);
    }
    for (float z : {7.55f, 9.69f}) m.box(p(.84f,.42f,z),p(.83f,.06f,.18f),cedarLight,17);
    m.rod(p(1.25f, 0.49f, 7.28f), p(2.00f, 0.88f, 7.03f), 0.025f, 8, rope, 0);
    m.rod(p(1.25f, 0.49f, 9.72f), p(2.00f, 0.88f, 10.84f), 0.025f, 8, rope, 0);
    m.rod(p(0.60f, 0.49f, 7.20f), p(0.95f, 0.49f, 9.48f), 0.035f, 8, cedarLight, 17);
    m.ellipsoid(p(0.98f, 0.49f, 9.68f), p(0.16f, 0.035f, 0.38f), 10, cedarLight, 17);

    // A few planted mossy stones anchor the join between deck, bank, and water.
    for (int i = 0; i < 6; ++i) {
        float x = 0.55f + i * 1.65f;
        float z = 3.95f + (i % 3) * 0.42f;
        m.ellipsoid(p(x, 0.26f, z), p(0.38f, 0.22f, 0.30f), 10, (i % 2 ? moss : stone), 0);
    }
}
