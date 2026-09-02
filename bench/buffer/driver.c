#include <errno.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#define MAX_ITEMS UINT64_C(4194304)
#define VIEW_COUNT UINT64_C(16)

extern uint64_t bench_kernel(const uint64_t *values, uint64_t len);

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

static uint64_t splitmix64(uint64_t *state) {
    *state += UINT64_C(0x9e3779b97f4a7c15);
    uint64_t value = *state;
    value = (value ^ (value >> 30)) * UINT64_C(0xbf58476d1ce4e5b9);
    value = (value ^ (value >> 27)) * UINT64_C(0x94d049bb133111eb);
    return value ^ (value >> 31);
}

static uint64_t contribution(uint64_t value) {
    return (value & UINT64_C(1)) == 0 ? value * value : UINT64_C(0);
}

int main(int argc, char **argv) {
    if (argc != 4) {
        fprintf(stderr, "usage: %s LEN REPS SEED\n", argv[0]);
        return 2;
    }
    uint64_t len = parse_u64(argv[1]);
    uint64_t reps = parse_u64(argv[2]);
    uint64_t seed = parse_u64(argv[3]);
    if (reps == 0 || len > MAX_ITEMS - (VIEW_COUNT - 1)) {
        fprintf(stderr, "LEN or REPS is outside the benchmark contract\n");
        return 2;
    }

    size_t item_count = (size_t)(len + VIEW_COUNT - 1);
    uint64_t *values = malloc(item_count * sizeof(*values));
    if (values == NULL) {
        fputs("cannot allocate benchmark input\n", stderr);
        return 3;
    }

    uint64_t state = seed;
    uint64_t digest = UINT64_C(0x243f6a8885a308d3);
    for (size_t index = 0; index < item_count; ++index) {
        values[index] = splitmix64(&state);
        digest = rotate_left_17(digest ^ values[index]) + UINT64_C(0x9e3779b97f4a7c15);
    }

    uint64_t expected[16] = {0};
    uint64_t even_count = UINT64_C(0);
    for (uint64_t index = 0; index < len; ++index) {
        expected[0] += contribution(values[index]);
        even_count += (values[index] & UINT64_C(1)) == 0;
    }
    for (uint64_t view = 1; view < VIEW_COUNT; ++view) {
        expected[view] = expected[view - 1]
            - contribution(values[view - 1])
            + contribution(values[len + view - 1]);
    }
    for (uint64_t view = 0; view < VIEW_COUNT; ++view) {
        uint64_t actual = bench_kernel(values + view, len);
        if (actual != expected[view]) {
            fprintf(stderr, "kernel mismatch at view %" PRIu64 "\n", view);
            free(values);
            return 4;
        }
    }

    struct timespec start;
    struct timespec end;
    uint64_t checksum = UINT64_C(0x6a09e667f3bcc909) ^ expected[0];
    if (clock_gettime(CLOCK_MONOTONIC_RAW, &start) != 0) {
        free(values);
        return 5;
    }
    for (uint64_t rep = 0; rep < reps; ++rep) {
        uint64_t view = rep & (VIEW_COUNT - 1);
        uint64_t actual = bench_kernel(values + view, len);
        if (actual != expected[view]) {
            free(values);
            return 6;
        }
        checksum = rotate_left_17(checksum ^ actual) + UINT64_C(0x9e3779b97f4a7c15);
    }
    if (clock_gettime(CLOCK_MONOTONIC_RAW, &end) != 0) {
        free(values);
        return 5;
    }
    uint64_t duration = elapsed_ns(start, end);
    printf(
        "{\"len\":%" PRIu64 ",\"reps\":%" PRIu64 ",\"seed\":%" PRIu64
        ",\"input_digest\":%" PRIu64 ",\"even_count\":%" PRIu64
        ",\"kernel_result\":%" PRIu64 ",\"checksum\":%" PRIu64
        ",\"elapsed_ns\":%" PRIu64 "}\n",
        len, reps, seed, digest, even_count, expected[0], checksum, duration
    );
    free(values);
    return 0;
}
