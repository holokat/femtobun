#![no_std]

const MAX_BYTES: u64 = 1 << 28;
const SUMMARY_SLOTS: usize = 16;

const PHYSICAL: usize = 0;
const VALID: usize = 1;
const MALFORMED: usize = 2;
const BYTE_SUM: usize = 3;
const BYTE_SUM_OVERFLOW: usize = 4;
const BYTE_MISSING: usize = 5;
const STATUS_1XX: usize = 6;
const STATUS_OTHER: usize = 11;
const METHOD_GET: usize = 12;
const METHOD_HEAD: usize = 13;
const METHOD_POST: usize = 14;
const METHOD_OTHER: usize = 15;

extern "C" {
    fn abort() -> !;
}

#[inline]
fn is_digit(value: u8) -> bool {
    value.is_ascii_digit()
}

#[inline]
fn is_hex(value: u8) -> bool {
    value.is_ascii_hexdigit()
}

#[inline]
fn expect_byte(data: &[u8], cursor: &mut usize, value: u8) -> bool {
    if data.get(*cursor).copied() != Some(value) {
        return false;
    }
    *cursor += 1;
    true
}

fn parse_token(data: &[u8], cursor: &mut usize) -> bool {
    let start = *cursor;
    while let Some(value) = data.get(*cursor).copied() {
        if !(0x21..=0x7e).contains(&value) {
            break;
        }
        *cursor += 1;
    }
    *cursor != start
}

fn parse_two_digits(data: &[u8], cursor: &mut usize, minimum: u8, maximum: u8) -> bool {
    let Some(pair) = data.get(*cursor..*cursor + 2) else {
        return false;
    };
    let first = pair.first().copied().unwrap_or(0);
    let second = pair.get(1).copied().unwrap_or(0);
    if !is_digit(first) || !is_digit(second) {
        return false;
    }
    let value = (first - b'0') * 10 + second - b'0';
    if value < minimum || value > maximum {
        return false;
    }
    *cursor += 2;
    true
}

fn parse_month(data: &[u8], cursor: &mut usize) -> bool {
    const MONTHS: [&[u8; 3]; 12] = [
        b"Jan", b"Feb", b"Mar", b"Apr", b"May", b"Jun",
        b"Jul", b"Aug", b"Sep", b"Oct", b"Nov", b"Dec",
    ];
    let Some(value) = data.get(*cursor..*cursor + 3) else {
        return false;
    };
    if !MONTHS.iter().any(|month| value == month.as_slice()) {
        return false;
    }
    *cursor += 3;
    true
}

fn parse_timestamp(data: &[u8], cursor: &mut usize) -> bool {
    if !(expect_byte(data, cursor, b'[')
        && parse_two_digits(data, cursor, 1, 31)
        && expect_byte(data, cursor, b'/')
        && parse_month(data, cursor)
        && expect_byte(data, cursor, b'/'))
    {
        return false;
    }
    let Some(year) = data.get(*cursor..*cursor + 4) else {
        return false;
    };
    if !year.iter().copied().all(is_digit) {
        return false;
    }
    *cursor += 4;
    if !(expect_byte(data, cursor, b':')
        && parse_two_digits(data, cursor, 0, 23)
        && expect_byte(data, cursor, b':')
        && parse_two_digits(data, cursor, 0, 59)
        && expect_byte(data, cursor, b':')
        && parse_two_digits(data, cursor, 0, 60)
        && expect_byte(data, cursor, b' '))
    {
        return false;
    }
    match data.get(*cursor).copied() {
        Some(b'+' | b'-') => *cursor += 1,
        _ => return false,
    }
    parse_two_digits(data, cursor, 0, 23)
        && parse_two_digits(data, cursor, 0, 59)
        && expect_byte(data, cursor, b']')
}

fn classify_method(data: &[u8], start: usize, end: usize) -> usize {
    let method = data.get(start..end);
    if method == Some(b"GET".as_slice()) {
        METHOD_GET
    } else if method == Some(b"HEAD".as_slice()) {
        METHOD_HEAD
    } else if method == Some(b"POST".as_slice()) {
        METHOD_POST
    } else {
        METHOD_OTHER
    }
}

fn parse_request(data: &[u8], cursor: &mut usize, method_slot: &mut usize) -> bool {
    if !expect_byte(data, cursor, b'"') {
        return false;
    }
    let start = *cursor;
    let mut method_end = None;
    let mut nonempty = false;
    while let Some(value) = data.get(*cursor).copied() {
        if value == b'"' {
            if !nonempty {
                return false;
            }
            *method_slot = classify_method(data, start, method_end.unwrap_or(*cursor));
            *cursor += 1;
            return true;
        }
        if value == b'\\' {
            let Some(escaped) = data.get(*cursor + 1).copied() else {
                return false;
            };
            if escaped == b'x' {
                let Some(hex) = data.get(*cursor + 2..*cursor + 4) else {
                    return false;
                };
                if !is_hex(hex.first().copied().unwrap_or(0))
                    || !is_hex(hex.get(1).copied().unwrap_or(0))
                {
                    return false;
                }
                *cursor += 4;
            } else {
                if !matches!(escaped, b'\\' | b'"' | b'b' | b'f' | b'n' | b'r' | b't' | b'v') {
                    return false;
                }
                *cursor += 2;
            }
            nonempty = true;
            continue;
        }
        if !(0x20..=0x7e).contains(&value) {
            return false;
        }
        if value == b' ' && method_end.is_none() {
            method_end = Some(*cursor);
        }
        *cursor += 1;
        nonempty = true;
    }
    false
}

fn parse_status(data: &[u8], cursor: &mut usize, status_slot: &mut usize) -> bool {
    if data.get(*cursor).copied() == Some(b'-') {
        *cursor += 1;
        *status_slot = STATUS_OTHER;
        return true;
    }
    let Some(status) = data.get(*cursor..*cursor + 3) else {
        return false;
    };
    if !status.iter().copied().all(is_digit) {
        return false;
    }
    let first = status.first().copied().unwrap_or(0);
    *status_slot = if (b'1'..=b'5').contains(&first) {
        STATUS_1XX + usize::from(first - b'1')
    } else {
        STATUS_OTHER
    };
    *cursor += 3;
    true
}

fn parse_size(data: &[u8], cursor: &mut usize, size: &mut u64, missing: &mut bool) -> bool {
    if data.get(*cursor).copied() == Some(b'-') {
        *cursor += 1;
        *size = 0;
        *missing = true;
        return true;
    }
    let start = *cursor;
    let mut value = 0_u64;
    while let Some(digit_byte) = data.get(*cursor).copied() {
        if !is_digit(digit_byte) {
            break;
        }
        let digit = u64::from(digit_byte - b'0');
        let Some(next) = value.checked_mul(10).and_then(|item| item.checked_add(digit)) else {
            return false;
        };
        value = next;
        *cursor += 1;
    }
    if *cursor == start {
        return false;
    }
    *size = value;
    *missing = false;
    true
}

fn parse_record(
    data: &[u8],
    cursor: &mut usize,
    method_slot: &mut usize,
    status_slot: &mut usize,
    size: &mut u64,
    missing: &mut bool,
) -> bool {
    parse_token(data, cursor)
        && expect_byte(data, cursor, b' ')
        && parse_token(data, cursor)
        && expect_byte(data, cursor, b' ')
        && parse_token(data, cursor)
        && expect_byte(data, cursor, b' ')
        && parse_timestamp(data, cursor)
        && expect_byte(data, cursor, b' ')
        && parse_request(data, cursor, method_slot)
        && expect_byte(data, cursor, b' ')
        && parse_status(data, cursor, status_slot)
        && expect_byte(data, cursor, b' ')
        && parse_size(data, cursor, size, missing)
}

#[no_mangle]
#[inline(never)]
pub extern "C" fn bench_kernel(data: *const u8, len: u64, out: *mut u64) {
    if len > MAX_BYTES || out.is_null() || (len != 0 && data.is_null()) {
        // SAFETY: C abort terminates immediately and does not return.
        unsafe { abort() };
    }
    let input: &[u8] = if len == 0 {
        &[]
    } else {
        // SAFETY: The benchmark ABI requires a stable, readable span for the call.
        unsafe { core::slice::from_raw_parts(data, len as usize) }
    };

    let mut summary = [0_u64; SUMMARY_SLOTS];
    let mut cursor = 0_usize;
    while cursor < input.len() {
        summary[PHYSICAL] = summary[PHYSICAL].wrapping_add(1);
        let mut method_slot = METHOD_OTHER;
        let mut status_slot = STATUS_OTHER;
        let mut size = 0_u64;
        let mut missing = false;
        let mut record_valid = parse_record(
            input,
            &mut cursor,
            &mut method_slot,
            &mut status_slot,
            &mut size,
            &mut missing,
        );
        if record_valid {
            if cursor == input.len() {
                // A nonempty EOF tail is one final record.
            } else if input.get(cursor).copied() == Some(b'\n') {
                cursor += 1;
            } else if input.get(cursor..cursor + 2) == Some(b"\r\n") {
                cursor += 2;
            } else {
                record_valid = false;
            }
        }
        if !record_valid {
            while input.get(cursor).copied().is_some_and(|value| value != b'\n') {
                cursor += 1;
            }
            if cursor < input.len() {
                cursor += 1;
            }
            summary[MALFORMED] = summary[MALFORMED].wrapping_add(1);
            continue;
        }

        summary[VALID] = summary[VALID].wrapping_add(1);
        if let Some(counter) = summary.get_mut(method_slot) {
            *counter = counter.wrapping_add(1);
        }
        if let Some(counter) = summary.get_mut(status_slot) {
            *counter = counter.wrapping_add(1);
        }
        if missing {
            summary[BYTE_MISSING] = summary[BYTE_MISSING].wrapping_add(1);
        } else {
            let (total, overflow) = summary[BYTE_SUM].overflowing_add(size);
            summary[BYTE_SUM] = total;
            if overflow {
                summary[BYTE_SUM_OVERFLOW] = 1;
            }
        }
    }

    // SAFETY: The ABI requires nonoverlapping storage writable for 16 u64 values.
    unsafe { core::ptr::copy_nonoverlapping(summary.as_ptr(), out, SUMMARY_SLOTS) };
}
