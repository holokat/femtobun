// Link two separately compiled versions of the same generated field.
#ifndef __APPLE__
#define _POSIX_C_SOURCE 200809L
#endif
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "field.h"

extern int full(const float *, size_t, uint, FbuCell *, size_t);
#define COUNT (FBU_W * FBU_H)
static FbuCell baseline[COUNT * FBU_RES * FBU_RES], current[FBU_CELLS];
static float src[COUNT];

static double now(void) {
    struct timespec t;
#if defined(__APPLE__) || defined(CLOCK_MONOTONIC_RAW)
    if (clock_gettime(CLOCK_MONOTONIC_RAW, &t)) abort();
#else
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
#endif
    return t.tv_sec * 1e9 + t.tv_nsec;
}

static void compare(void) {
    for (uint z = 0; z < FBU_H * FBU_RES; ++z) {
        for (uint x = 0; x < FBU_W * FBU_RES; ++x) {
            FbuCell cell = fbu_sample(current, x, z);
            if (memcmp(&cell, &baseline[z * FBU_W * FBU_RES + x], sizeof(cell))) {
                FbuCell b = baseline[z * FBU_W * FBU_RES + x];
                fprintf(stderr, "got %a %a %a %a vs %a %a %a %a\n",
                        cell.x, cell.y, cell.z, cell.w, b.x, b.y, b.z, b.w);
                fprintf(stderr, "mismatch at %u,%u\n", x, z);
                exit(1);
            }
        }
    }
}

#ifdef TERRAIN
// Independent local implementation for the non-wrapping interior benchmark.
// Keep the height cache in the same cell layout as the compiler's kernel.
static void local(FbuCell *out, uint x, uint z, uint extent) {
    for (uint j = z; j < z + extent; ++j)
        for (uint i = x; i < x + extent; ++i)
            out[j*FBU_W+i].x = fmaxf(src[j*FBU_W+i], 0);
    for (uint j = z-1; j <= z+extent; ++j) {
        for (uint i = x-1; i <= x+extent; ++i) {
            FbuCell *p = out + j*FBU_W+i;
            float dx = p[-1].x - p[1].x;
            float dz = p[-(int)FBU_W].x - p[FBU_W].x;
            float s = 1.0f / sqrtf(dx*dx + 4.0f + dz*dz);
            p->y = dx*s;
            p->z = 2.0f*s;
            p->w = dz*s;
        }
    }
}
#elif defined(STUDIO)
// Directly redraw the known affected swatch without region scheduling.
static void local(FbuCell *out, uint x, uint z, uint extent) {
    (void)extent;
    FbuCell m = fbu_eval(src, x, z, 0);
    for (uint py = 0; py < FBU_RES; ++py) {
        for (uint px = 0; px < FBU_RES; ++px) {
            uint offset = (z*FBU_RES + py)*FBU_PW + x*FBU_RES + px;
            out[offset] = fbu_sphere(m, px, py);
        }
    }
}
#endif
#if defined(TERRAIN) || defined(STUDIO)
static FbuCell reference[FBU_CELLS];
#endif

#ifdef STUDIO
// Expose the last measured frame for independent inspection, outside timing.
static void export_frame(const char *path) {
    FILE *f = fopen(path, "wb");
    if (!f) abort();
    fprintf(f, "P6\n%u %u\n255\n", FBU_PW, FBU_PH);
    for (uint i = 0; i < FBU_CELLS; ++i) {
        float rgb[] = {current[i].x, current[i].y, current[i].z};
        for (int j = 0; j < 3; ++j) {
            float c = fmaxf(0, fminf(1, rgb[j]));
            float srgb = c <= 0.0031308f ? c * 12.92f : 1.055f * powf(c, 1.0f/2.4f) - 0.055f;
            if (fputc((int)(srgb*255 + 0.5f), f) == EOF) abort();
        }
    }
    if (fclose(f)) abort();
}
#endif

int main(int argc, char **argv) {
    for (size_t i = 0; i < COUNT; ++i) src[i] = (float)((i * 811u % 701u) / 43.0 - 5);
#ifdef STUDIO
    for (size_t i = 0; i < COUNT; ++i) src[i] = (float)(i % 67) / 66.0f;
#endif
    double start = now();
    if (!fbu_bake(src, COUNT, 0, current, FBU_CELLS)) abort();
    double init = now() - start;
    fprintf(stderr, "first bake %.0f ns\n", init);
#if defined(TERRAIN) || defined(STUDIO)
    memcpy(reference, current, sizeof(reference));
#endif
    puts("round,extent,dense_ns,optimized_ns,manual_local_ns");
    for (uint round = 0; round < 23; ++round) {
        uint tick = round + 1;
        double times[3] = {0};
        uint extent = 0;
#ifdef TERRAIN
        extent = 16;
        uint x = 8 + (round*353u) % (FBU_W-64), z = 8 + (round*541u) % (FBU_H-64);
        for (uint j = z; j < z + extent; ++j)
            for (uint i = x; i < x + extent; ++i)
                src[j*FBU_W+i] += (float)tick;
        const uint methods = 3;
#elif defined(STUDIO)
        uint x = round*11u % FBU_W, z = round*7u % FBU_H;
        src[z*FBU_W+x] = src[z*FBU_W+x] < 0.5f ? 0.91f : 0.09f;
        extent = 1;
        const uint methods = 3;
#else
        const uint methods = 2;
#endif
        for (uint k = 0; k < methods; ++k) {
            uint method = (round + k) % methods;
            start = now();
            if (method == 0) {
                if (!full(src, COUNT, tick, baseline, COUNT * FBU_RES * FBU_RES)) abort();
            } else {
#if defined(TERRAIN) || defined(STUDIO)
                if (method == 1) {
                    if (!fbu_update(src, COUNT, tick-1, tick, current, FBU_CELLS,
                                    x, z, extent, extent)) abort();
                } else {
                    local(reference, x, z, extent);
                }
#else
                if (!fbu_bake(src, COUNT, tick, current, FBU_CELLS)) abort();
#endif
            }
            times[method] = now() - start;
        }
        compare();
#if defined(TERRAIN) || defined(STUDIO)
        if (memcmp(reference, baseline, sizeof(reference))) abort();
#endif
        if (round >= 2) printf("%u,%u,%.0f,%.0f,%.0f\n", round-2, extent, times[0], times[1], times[2]);
    }
#ifdef STUDIO
    if (argc == 2) export_frame(argv[1]);
#else
    (void)argc; (void)argv;
#endif
}
