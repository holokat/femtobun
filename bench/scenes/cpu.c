// Two independently retained buffers. Both renderers use the same spatial index.
#ifndef __APPLE__
#define _POSIX_C_SOURCE 200809L
#endif
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include "scene.h"

static FbuScene states[2];
static uint pixels[2][FBU_PIXELS];

static double now_ns(void) {
    struct timespec t;
#if defined(__APPLE__) || defined(CLOCK_MONOTONIC_RAW)
    if (clock_gettime(CLOCK_MONOTONIC_RAW, &t)) abort();
#else
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
#endif
    return t.tv_sec * 1e9 + t.tv_nsec;
}

int main(void) {
    for (uint i = 0; i < 2; ++i) {
        double t = now_ns();
        fbu_init(&states[i]);
        if (fbu_render(&states[i],pixels[i],FBU_PIXELS) != FBU_TILES) abort();
        fprintf(stderr,"first frame %.0f ns, %zu state bytes\n",now_ns()-t,sizeof(FbuScene));
    }
    puts("tick,tiles,total_tiles,full_ns,retained_ns,changed_pixels");
    for (uint tick = 1; tick <= 26; ++tick) {
        uint changed = 0;
        int drawn[2];
        double elapsed[2];
        for (uint i = 0; i < 2; ++i) {
            uint a = (i+tick)%2;
            double start = now_ns();
            fbu_advance(&states[a],tick);
            if (a == 0) fbu_redraw(&states[a]);
            drawn[a] = fbu_render(&states[a],pixels[a],FBU_PIXELS);
            elapsed[a] = now_ns()-start;
            // The second image still holds the previous tick.
            if (i == 0) {
                for (uint j = 0; j < FBU_PIXELS; ++j)
                    changed += pixels[0][j] != pixels[1][j];
            }
        }
        if (drawn[0] != FBU_TILES || drawn[1] < 0 ||
            memcmp(pixels[0],pixels[1],sizeof(pixels[0]))) {
            fprintf(stderr,"frame mismatch at tick %u\n",tick);
            return 1;
        }
        if (tick > 2) printf("%u,%d,%u,%.0f,%.0f,%u\n",tick,drawn[1],FBU_TILES,elapsed[0],elapsed[1],changed);
    }
}
