#include <errno.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

extern uint64_t bench_kernel(uint64_t n);

static uint64_t parse_u64(const char *text) {
    char *end = NULL;
    errno = 0;
    unsigned long long value = strtoull(text, &end, 10);
    if (errno != 0 || end == text || *end != '\0') {
        fprintf(stderr, "invalid unsigned integer: %s\n", text);
        exit(2);
    }
    return (uint64_t)value;
}

static uint64_t rotate_left_17(uint64_t value) {
    return (value << 17) | (value >> 47);
}

static uint64_t elapsed_ns(struct timespec start, struct timespec end) {
    return (uint64_t)(end.tv_sec - start.tv_sec) * UINT64_C(1000000000)
        + (uint64_t)(end.tv_nsec - start.tv_nsec);
}

int main(int argc, char **argv) {
    if (argc != 3) {
        fprintf(stderr, "usage: %s N REPS\n", argv[0]);
        return 2;
    }
    uint64_t n = parse_u64(argv[1]);
    uint64_t reps = parse_u64(argv[2]);
    if (reps == 0 || n > UINT64_C(4294967280)) {
        fprintf(stderr, "N or REPS is outside the benchmark contract\n");
        return 2;
    }

    uint64_t kernel_result = bench_kernel(n);
    uint64_t warmup = bench_kernel(n + 1);
    struct timespec start;
    struct timespec end;
    if (clock_gettime(CLOCK_MONOTONIC_RAW, &start) != 0) return 3;
    uint64_t checksum = UINT64_C(0x6a09e667f3bcc909) ^ warmup;
    for (uint64_t rep = 0; rep < reps; ++rep) {
        uint64_t value = bench_kernel(n + (rep & UINT64_C(15)));
        checksum = rotate_left_17(checksum ^ value) + UINT64_C(0x9e3779b97f4a7c15);
    }
    if (clock_gettime(CLOCK_MONOTONIC_RAW, &end) != 0) return 3;
    uint64_t duration = elapsed_ns(start, end);
    printf(
        "{\"n\":%" PRIu64 ",\"reps\":%" PRIu64
        ",\"kernel_result\":%" PRIu64 ",\"checksum\":%" PRIu64
        ",\"elapsed_ns\":%" PRIu64 "}\n",
        n, reps, kernel_result, checksum, duration
    );
    return 0;
}
