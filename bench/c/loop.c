#include <stdint.h>

__attribute__((visibility("default"), noinline))
uint64_t bench_kernel(uint64_t n) {
    uint64_t acc = UINT64_C(0);
    for (uint64_t value = 0; value < n; ++value) {
        if ((value & UINT64_C(1)) == UINT64_C(0)) {
            acc += value * value;
        }
    }
    return acc;
}
