#ifndef FEMTOBUN_KERNEL_H
#define FEMTOBUN_KERNEL_H

#include <stdint.h>

void boulderbun_fbu_checked_sum(
    const uint64_t *data,
    uint64_t len,
    uint64_t *out
);

#endif
