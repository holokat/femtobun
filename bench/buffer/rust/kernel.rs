#![no_std]

const MAX_ITEMS: u64 = 4_194_304;

extern "C" {
    fn abort() -> !;
}

#[no_mangle]
#[inline(never)]
pub unsafe extern "C" fn bench_kernel(values: *const u64, len: u64) -> u64 {
    if len > MAX_ITEMS || (len != 0 && values.is_null()) {
        abort();
    }
    if len == 0 {
        return 0;
    }
    let values = core::slice::from_raw_parts(values, len as usize);
    let mut acc = 0_u64;
    for &value in values {
        if value & 1 == 0 {
            acc = acc.wrapping_add(value.wrapping_mul(value));
        }
    }
    acc
}
