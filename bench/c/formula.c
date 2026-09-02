#include <stdint.h>

__attribute__((visibility("default"), noinline))
uint64_t bench_kernel(uint64_t n) {
    if (n == 0) return UINT64_C(0);
    __uint128_t q = (n - UINT64_C(1)) >> 1;
    __uint128_t total = UINT64_C(4) * q * (q + 1) * (2 * q + 1) / 6;
    return (uint64_t)total;
}
