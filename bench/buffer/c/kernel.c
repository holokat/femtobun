#include <stdint.h>

#define MAX_ITEMS UINT64_C(4194304)

__attribute__((visibility("default"), noinline))
uint64_t bench_kernel(const uint64_t *values, uint64_t len) {
    if (len > MAX_ITEMS) __builtin_trap();
    if (len != UINT64_C(0) && values == (const uint64_t *)0) __builtin_trap();
    uint64_t acc = UINT64_C(0);
    for (uint64_t index = UINT64_C(0); index < len; ++index) {
        uint64_t value = values[index];
        if ((value & UINT64_C(1)) == UINT64_C(0)) {
            acc += value * value;
        }
    }
    return acc;
}
