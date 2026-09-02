#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define MAX_BYTES UINT64_C(268435456)
#define SUMMARY_SLOTS 16

extern void bench_kernel(const uint8_t *data, uint64_t len, uint64_t *out);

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

static uint64_t elapsed_ns(struct timespec start, struct timespec end) {
    return (uint64_t)(end.tv_sec - start.tv_sec) * UINT64_C(1000000000)
        + (uint64_t)(end.tv_nsec - start.tv_nsec);
}

static uint64_t rotate_left_17(uint64_t value) {
    return (value << 17) | (value >> 47);
}

static int valid_summary(const uint64_t *summary) {
    uint64_t statuses = UINT64_C(0);
    uint64_t methods = UINT64_C(0);
    for (unsigned index = 6; index <= 11; ++index) statuses += summary[index];
    for (unsigned index = 12; index <= 15; ++index) methods += summary[index];
    return summary[0] == summary[1] + summary[2]
        && statuses == summary[1]
        && methods == summary[1]
        && summary[4] <= UINT64_C(1)
        && summary[5] <= summary[1];
}

static uint64_t mix_summary(uint64_t checksum, const uint64_t *summary, uint64_t rep) {
    checksum ^= rep + UINT64_C(0x9e3779b97f4a7c15);
    for (unsigned index = 0; index < SUMMARY_SLOTS; ++index) {
        uint64_t tagged = summary[index]
            + UINT64_C(0x9e3779b97f4a7c15) * (uint64_t)(index + 1U);
        checksum = rotate_left_17(checksum ^ tagged) + UINT64_C(0x6a09e667f3bcc909);
    }
    return checksum;
}

static void print_payload(
    const char *mode,
    uint64_t len,
    uint64_t reps,
    uint64_t prefault_digest,
    uint64_t checksum,
    uint64_t duration,
    const uint64_t *summary
) {
    printf(
        "{\"mode\":\"%s\",\"len\":%" PRIu64 ",\"reps\":%" PRIu64
        ",\"prefault_digest\":%" PRIu64 ",\"checksum\":%" PRIu64
        ",\"elapsed_ns\":%" PRIu64 ",\"summary\":[",
        mode, len, reps, prefault_digest, checksum, duration
    );
    for (unsigned index = 0; index < SUMMARY_SLOTS; ++index) {
        printf(index == 0 ? "%" PRIu64 : ",%" PRIu64, summary[index]);
    }
    puts("]}");
}

int main(int argc, char **argv) {
    if (argc != 4 || (strcmp(argv[1], "memory") != 0 && strcmp(argv[1], "file") != 0)) {
        fprintf(stderr, "usage: %s memory|file DATA_PATH REPS\n", argv[0]);
        return 2;
    }
    const int memory_mode = strcmp(argv[1], "memory") == 0;
    uint64_t reps = parse_u64(argv[3]);
    if (reps == UINT64_C(0) || (!memory_mode && reps != UINT64_C(1))) {
        fputs("REPS must be positive and must be one in file mode\n", stderr);
        return 2;
    }

    int descriptor = open(argv[2], O_RDONLY);
    if (descriptor < 0) {
        perror("open");
        return 3;
    }
    struct stat metadata;
    if (fstat(descriptor, &metadata) != 0) {
        perror("fstat");
        close(descriptor);
        return 3;
    }
    if (metadata.st_size < 0 || (uint64_t)metadata.st_size > MAX_BYTES) {
        fputs("input file is outside the CLF benchmark bound\n", stderr);
        close(descriptor);
        return 3;
    }
    uint64_t len = (uint64_t)metadata.st_size;
    const uint8_t *data = NULL;
    if (len != UINT64_C(0)) {
        void *mapping = mmap(NULL, (size_t)len, PROT_READ, MAP_PRIVATE, descriptor, 0);
        if (mapping == MAP_FAILED) {
            perror("mmap");
            close(descriptor);
            return 3;
        }
        data = (const uint8_t *)mapping;
    }
    close(descriptor);

    uint64_t summary[SUMMARY_SLOTS] = {0};
    uint64_t expected[SUMMARY_SLOTS] = {0};
    uint64_t prefault_digest = UINT64_C(0);
    if (memory_mode) {
        for (uint64_t index = UINT64_C(0); index < len; index += UINT64_C(4096)) {
            prefault_digest = rotate_left_17(prefault_digest ^ data[index])
                + UINT64_C(0x9e3779b97f4a7c15);
        }
        if (len != UINT64_C(0)) {
            prefault_digest = rotate_left_17(prefault_digest ^ data[len - UINT64_C(1)]);
        }
        bench_kernel(data, len, expected);
        if (!valid_summary(expected)) {
            fputs("warmup produced an invalid summary\n", stderr);
            if (len != UINT64_C(0)) munmap((void *)data, (size_t)len);
            return 4;
        }
    }

    struct timespec start;
    struct timespec end;
    if (clock_gettime(CLOCK_MONOTONIC_RAW, &start) != 0) return 5;
    uint64_t checksum = UINT64_C(0x243f6a8885a308d3);
    for (uint64_t rep = UINT64_C(0); rep < reps; ++rep) {
        bench_kernel(data, len, summary);
        if (!valid_summary(summary)
            || (memory_mode && memcmp(summary, expected, sizeof(summary)) != 0)) {
            fputs("kernel produced an invalid or unstable summary\n", stderr);
            if (len != UINT64_C(0)) munmap((void *)data, (size_t)len);
            return 4;
        }
        checksum = mix_summary(checksum, summary, rep);
    }
    if (clock_gettime(CLOCK_MONOTONIC_RAW, &end) != 0) return 5;

    print_payload(
        memory_mode ? "memory" : "file",
        len,
        reps,
        prefault_digest,
        checksum,
        elapsed_ns(start, end),
        summary
    );
    if (len != UINT64_C(0) && munmap((void *)data, (size_t)len) != 0) {
        perror("munmap");
        return 3;
    }
    return 0;
}
