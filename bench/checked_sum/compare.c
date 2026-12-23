#define _POSIX_C_SOURCE 200809L
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#if !defined(__aarch64__) || !defined(__ARM_NEON) || !defined(__AARCH64EL__) || !defined(__SIZEOF_INT128__)
#error "This comparison requires little-endian AArch64 with NEON and 128-bit integers"
#endif

typedef void kernel(const uint64_t *, uint64_t, uint64_t *);
extern kernel scalar, optimized;
enum { capacity = 4194304 };
static uint64_t values[capacity];

static double measure(kernel *fn, size_t n, unsigned passes) {
    struct timespec start, end;
    uint64_t output[2];
    if (clock_gettime(CLOCK_MONOTONIC, &start)) abort();
    for (unsigned i = 0; i < passes; ++i) fn(values, n, output);
    if (clock_gettime(CLOCK_MONOTONIC, &end)) abort();
    return ((end.tv_sec - start.tv_sec) * 1e9 + (end.tv_nsec - start.tv_nsec)) / passes;
}

static void compare(const char *pattern, size_t n) {
    __uint128_t total = 0;
    for (size_t i = 0; i < n; ++i) total += values[i];
    kernel *variants[] = {scalar, optimized};
    for (int i = 0; i < 2; ++i) {
        uint64_t out[2];
        variants[i](values, n, out);
        if (out[0] != (uint64_t)total || out[1] != (total > UINT64_MAX)) abort();
    }
    unsigned passes = capacity / n;
    if (passes > 131072) passes = 131072;
    for (int round = -2; round < 21; ++round) {
        double ns[2];
        unsigned first = (unsigned)round % 2;
        ns[first] = measure(variants[first], n, passes);
        ns[1-first] = measure(variants[1-first], n, passes);
        if (round >= 0)
            printf("%s,%zu,%d,%.3f,%.3f\n", pattern, n, round, ns[0], ns[1]);
    }
}

int main(void) {
    puts("pattern,items,round,scalar_ns,optimized_ns");
    const size_t lengths[] = {1, 2, 3, 4, 7, 16, 256, 65536, 1048576, capacity};
    uint64_t state = 20261223;
    for (int full = 0; full <= 1; ++full) {
        for (size_t i = 0; i < capacity; ++i) {
            state ^= state << 13;
            state ^= state >> 7;
            state ^= state << 17;
            values[i] = full ? state : state % 1000000000;
        }
        for (size_t i = 0; i < sizeof(lengths) / sizeof(lengths[0]); ++i)
            compare(full ? "full_width" : "bounded", lengths[i]);
    }
    size_t n = 0;
    while (n < capacity && scanf("%" SCNu64, &values[n]) == 1) ++n;
    if (n) compare("file_sizes", n);
}
