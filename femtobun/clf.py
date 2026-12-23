"""Fixed Apache Common Log Format semantics and C lowering support."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Sequence, Tuple


MASK64 = (1 << 64) - 1

PHYSICAL_LINES = 0
VALID_RECORDS = 1
MALFORMED_RECORDS = 2
RESPONSE_BYTES = 3
RESPONSE_BYTES_OVERFLOW = 4
MISSING_RESPONSE_BYTES = 5
STATUS_1XX = 6
STATUS_2XX = 7
STATUS_3XX = 8
STATUS_4XX = 9
STATUS_5XX = 10
STATUS_OTHER = 11
METHOD_GET = 12
METHOD_HEAD = 13
METHOD_POST = 14
METHOD_OTHER = 15
SUMMARY_SLOT_COUNT = 16
SUMMARY_BYTES = SUMMARY_SLOT_COUNT * 8

SUMMARY_FIELDS = (
    "physical_lines",
    "valid_records",
    "malformed_records",
    "response_bytes",
    "response_bytes_overflow",
    "missing_response_bytes",
    "status_1xx",
    "status_2xx",
    "status_3xx",
    "status_4xx",
    "status_5xx",
    "status_other",
    "method_get",
    "method_head",
    "method_post",
    "method_other",
)

_MONTHS = {
    (ord("J"), ord("a"), ord("n")),
    (ord("F"), ord("e"), ord("b")),
    (ord("M"), ord("a"), ord("r")),
    (ord("A"), ord("p"), ord("r")),
    (ord("M"), ord("a"), ord("y")),
    (ord("J"), ord("u"), ord("n")),
    (ord("J"), ord("u"), ord("l")),
    (ord("A"), ord("u"), ord("g")),
    (ord("S"), ord("e"), ord("p")),
    (ord("O"), ord("c"), ord("t")),
    (ord("N"), ord("o"), ord("v")),
    (ord("D"), ord("e"), ord("c")),
}
_SIMPLE_ESCAPES = {
    ord('"'),
    ord("\\"),
    ord("b"),
    ord("f"),
    ord("n"),
    ord("r"),
    ord("t"),
    ord("v"),
}


@dataclass(frozen=True)
class ClfSummary:
    """The named form of the fixed sixteen-u64 summary ABI."""

    physical_lines: int
    valid_records: int
    malformed_records: int
    response_bytes: int
    response_bytes_overflow: int
    missing_response_bytes: int
    status_1xx: int
    status_2xx: int
    status_3xx: int
    status_4xx: int
    status_5xx: int
    status_other: int
    method_get: int
    method_head: int
    method_post: int
    method_other: int

    @classmethod
    def from_values(cls, values: Sequence[int]) -> "ClfSummary":
        if len(values) != SUMMARY_SLOT_COUNT:
            raise ValueError(f"CLF summary requires {SUMMARY_SLOT_COUNT} values")
        return cls(*(int(value) for value in values))

    def to_values(self) -> Tuple[int, ...]:
        return tuple(getattr(self, field) for field in SUMMARY_FIELDS)

    def to_dict(self) -> Dict[str, int]:
        return {field: getattr(self, field) for field in SUMMARY_FIELDS}


def _is_digit(value: int) -> bool:
    return ord("0") <= value <= ord("9")


def _is_hex(value: int) -> bool:
    return (
        ord("0") <= value <= ord("9")
        or ord("A") <= value <= ord("F")
        or ord("a") <= value <= ord("f")
    )


def _take(data: Sequence[int], length: int, index: int, expected: int) -> Tuple[bool, int]:
    if index >= length or data[index] != expected:
        return False, index
    return True, index + 1


def _two_digits(data: Sequence[int], length: int, index: int) -> Tuple[bool, int, int]:
    if index >= length or not _is_digit(data[index]):
        return False, index, 0
    high = data[index] - ord("0")
    index += 1
    if index >= length or not _is_digit(data[index]):
        return False, index, 0
    return True, index + 1, high * 10 + data[index] - ord("0")


def _token(data: Sequence[int], length: int, index: int) -> Tuple[bool, int]:
    start = index
    while index < length:
        value = data[index]
        if value == ord(" "):
            if index == start:
                return False, index
            return True, index + 1
        if not ord("!") <= value <= ord("~"):
            return False, index
        index += 1
    return False, index


def _timestamp(data: Sequence[int], length: int, index: int) -> Tuple[bool, int]:
    ok, index = _take(data, length, index, ord("["))
    if not ok:
        return False, index
    ok, index, day = _two_digits(data, length, index)
    if not ok or not 1 <= day <= 31:
        return False, index
    ok, index = _take(data, length, index, ord("/"))
    if not ok:
        return False, index
    month_start = index
    for _ in range(3):
        if index >= length or not (
            ord("A") <= data[index] <= ord("Z")
            or ord("a") <= data[index] <= ord("z")
        ):
            return False, index
        index += 1
    if tuple(data[item] for item in range(month_start, index)) not in _MONTHS:
        return False, month_start
    ok, index = _take(data, length, index, ord("/"))
    if not ok:
        return False, index
    for _ in range(4):
        if index >= length or not _is_digit(data[index]):
            return False, index
        index += 1
    ok, index = _take(data, length, index, ord(":"))
    if not ok:
        return False, index
    ok, index, hour = _two_digits(data, length, index)
    if not ok or hour > 23:
        return False, index
    ok, index = _take(data, length, index, ord(":"))
    if not ok:
        return False, index
    ok, index, minute = _two_digits(data, length, index)
    if not ok or minute > 59:
        return False, index
    ok, index = _take(data, length, index, ord(":"))
    if not ok:
        return False, index
    ok, index, second = _two_digits(data, length, index)
    if not ok or second > 60:
        return False, index
    ok, index = _take(data, length, index, ord(" "))
    if not ok:
        return False, index
    if index >= length or data[index] not in (ord("+"), ord("-")):
        return False, index
    index += 1
    ok, index, zone_hour = _two_digits(data, length, index)
    if not ok or zone_hour > 23:
        return False, index
    ok, index, zone_minute = _two_digits(data, length, index)
    if not ok or zone_minute > 59:
        return False, index
    ok, index = _take(data, length, index, ord("]"))
    if not ok:
        return False, index
    return _take(data, length, index, ord(" "))


def _request(data: Sequence[int], length: int, index: int) -> Tuple[bool, int, int]:
    ok, index = _take(data, length, index, ord('"'))
    if not ok:
        return False, index, METHOD_OTHER
    unit_count = 0
    in_method = True
    method_length = 0
    method_code = 0
    method_escaped = False
    while index < length:
        value = data[index]
        if value == ord('"'):
            if unit_count == 0:
                return False, index, METHOD_OTHER
            index += 1
            ok, index = _take(data, length, index, ord(" "))
            if not ok:
                return False, index, METHOD_OTHER
            if not method_escaped and method_length == 3 and method_code == 0x474554:
                method_slot = METHOD_GET
            elif not method_escaped and method_length == 4 and method_code == 0x48454144:
                method_slot = METHOD_HEAD
            elif not method_escaped and method_length == 4 and method_code == 0x504F5354:
                method_slot = METHOD_POST
            else:
                method_slot = METHOD_OTHER
            return True, index, method_slot
        if value == ord("\\"):
            unit_count += 1
            if in_method:
                method_escaped = True
                method_length += 1
            index += 1
            if index >= length:
                return False, index, METHOD_OTHER
            escape = data[index]
            if escape in _SIMPLE_ESCAPES:
                index += 1
                continue
            if escape == ord("x"):
                if (
                    index + 2 >= length
                    or not _is_hex(data[index + 1])
                    or not _is_hex(data[index + 2])
                ):
                    return False, index, METHOD_OTHER
                index += 3
                continue
            return False, index, METHOD_OTHER
        if not ord(" ") <= value <= ord("~") or value == ord("\\"):
            return False, index, METHOD_OTHER
        unit_count += 1
        if in_method and value == ord(" "):
            in_method = False
        elif in_method:
            if method_length < 4:
                method_code = (method_code << 8) | value
            method_length += 1
        index += 1
    return False, index, METHOD_OTHER


def _status(data: Sequence[int], length: int, index: int) -> Tuple[bool, int, int]:
    if index < length and data[index] == ord("-"):
        ok, index = _take(data, length, index + 1, ord(" "))
        return ok, index, STATUS_OTHER
    if index + 3 > length or any(not _is_digit(data[index + item]) for item in range(3)):
        return False, index, STATUS_OTHER
    first = data[index] - ord("0")
    index += 3
    ok, index = _take(data, length, index, ord(" "))
    if not ok:
        return False, index, STATUS_OTHER
    status_slot = STATUS_1XX + first - 1 if 1 <= first <= 5 else STATUS_OTHER
    return True, index, status_slot


def _line_end(data: Sequence[int], length: int, index: int) -> Tuple[bool, int]:
    if index == length:
        return True, index
    if data[index] == ord("\n"):
        return True, index + 1
    if data[index] == ord("\r") and index + 1 < length and data[index + 1] == ord("\n"):
        return True, index + 2
    return False, index


def _size(
    data: Sequence[int], length: int, index: int
) -> Tuple[bool, int, bool, int]:
    if index < length and data[index] == ord("-"):
        ok, index = _line_end(data, length, index + 1)
        return ok, index, True, 0
    start = index
    value = 0
    while index < length and data[index] not in (ord("\r"), ord("\n")):
        digit = data[index]
        if not _is_digit(digit):
            return False, index, False, 0
        digit -= ord("0")
        if value > (MASK64 - digit) // 10:
            return False, index, False, 0
        value = value * 10 + digit
        index += 1
    if index == start:
        return False, index, False, 0
    ok, index = _line_end(data, length, index)
    return ok, index, False, value


def _parse_line(
    data: Sequence[int], length: int, index: int
) -> Tuple[bool, int, int, int, bool, int]:
    for _ in range(3):
        ok, index = _token(data, length, index)
        if not ok:
            return False, index, METHOD_OTHER, STATUS_OTHER, False, 0
    ok, index = _timestamp(data, length, index)
    if not ok:
        return False, index, METHOD_OTHER, STATUS_OTHER, False, 0
    ok, index, method_slot = _request(data, length, index)
    if not ok:
        return False, index, METHOD_OTHER, STATUS_OTHER, False, 0
    ok, index, status_slot = _status(data, length, index)
    if not ok:
        return False, index, METHOD_OTHER, STATUS_OTHER, False, 0
    ok, index, missing, response_bytes = _size(data, length, index)
    return ok, index, method_slot, status_slot, missing, response_bytes


def summarize_clf(data: Sequence[int]) -> ClfSummary:
    """Parse raw CLF bytes and return the fixed summary value."""

    length = len(data)
    values = [0] * SUMMARY_SLOT_COUNT
    index = 0
    while index < length:
        values[PHYSICAL_LINES] += 1
        ok, index, method_slot, status_slot, missing, response_bytes = _parse_line(
            data, length, index
        )
        if not ok:
            values[MALFORMED_RECORDS] += 1
            while index < length and data[index] != ord("\n"):
                index += 1
            if index < length:
                index += 1
            continue
        values[VALID_RECORDS] += 1
        values[method_slot] += 1
        values[status_slot] += 1
        if missing:
            values[MISSING_RESPONSE_BYTES] += 1
        else:
            previous = values[RESPONSE_BYTES]
            values[RESPONSE_BYTES] = (previous + response_bytes) & MASK64
            if values[RESPONSE_BYTES] < previous:
                values[RESPONSE_BYTES_OVERFLOW] = 1
    return ClfSummary.from_values(values)


_C_TEMPLATE = r'''/* Generated by Femtobun 0.3.0. Module sha256: @MODULE_HASH@ */
#include <stdint.h>

/*
 * Apple Silicon has mandatory 128-bit NEON.  Keep the SIMD implementation
 * compile-time selected so the generated C remains ordinary C11 on x86 and
 * on ARM targets without NEON.  FBU_CLF_FORCE_SCALAR is useful for parity
 * testing and for conservative downstream builds.
 */
#if defined(__aarch64__) && defined(__ARM_NEON) && !defined(FBU_CLF_FORCE_SCALAR)
#include <arm_neon.h>
#define FBU_CLF_HAVE_NEON 1
#else
#define FBU_CLF_HAVE_NEON 0
#endif

enum {
    FBU_PHYSICAL_LINES = 0,
    FBU_VALID_RECORDS = 1,
    FBU_MALFORMED_RECORDS = 2,
    FBU_RESPONSE_BYTES = 3,
    FBU_RESPONSE_BYTES_OVERFLOW = 4,
    FBU_MISSING_RESPONSE_BYTES = 5,
    FBU_STATUS_1XX = 6,
    FBU_STATUS_OTHER = 11,
    FBU_METHOD_GET = 12,
    FBU_METHOD_HEAD = 13,
    FBU_METHOD_POST = 14,
    FBU_METHOD_OTHER = 15,
    FBU_SUMMARY_SLOTS = 16
};

static inline int fbu_clf_digit(uint8_t value) {
    return value >= (uint8_t)'0' && value <= (uint8_t)'9';
}

static inline int fbu_clf_hex(uint8_t value) {
    return fbu_clf_digit(value)
        || (value >= (uint8_t)'A' && value <= (uint8_t)'F')
        || (value >= (uint8_t)'a' && value <= (uint8_t)'f');
}

/* Return the first LF at or after index, or len.  This is used only after a
 * malformed record, where avoiding byte-at-a-time recovery is significant on
 * corrupted or adversarial input.  Vector loads are guarded by len - index.
 */
static inline uint64_t fbu_clf_next_lf(
    const uint8_t *data, uint64_t len, uint64_t index
) {
#if FBU_CLF_HAVE_NEON
    const uint8x16_t lf = vdupq_n_u8((uint8_t)'\n');
    while (len - index >= UINT64_C(16)) {
        uint8x16_t matches = vceqq_u8(vld1q_u8(data + index), lf);
        uint64x2_t words = vreinterpretq_u64_u8(matches);
        if (vgetq_lane_u64(words, 0) != UINT64_C(0)
            || vgetq_lane_u64(words, 1) != UINT64_C(0)) break;
        index += UINT64_C(16);
    }
#endif
    while (index < len && data[index] != (uint8_t)'\n') ++index;
    return index;
}

static inline int fbu_clf_take(
    const uint8_t *data, uint64_t len, uint64_t *cursor, uint8_t expected
) {
    uint64_t index = *cursor;
    if (index >= len || data[index] != expected) return 0;
    *cursor = index + UINT64_C(1);
    return 1;
}

static inline int fbu_clf_pair(
    const uint8_t *data, uint64_t len, uint64_t *cursor, uint32_t *value
) {
    uint64_t index = *cursor;
    if (index >= len || !fbu_clf_digit(data[index])) return 0;
    uint32_t high = (uint32_t)(data[index] - (uint8_t)'0');
    ++index;
    *cursor = index;
    if (index >= len || !fbu_clf_digit(data[index])) return 0;
    *value = high * UINT32_C(10) + (uint32_t)(data[index] - (uint8_t)'0');
    *cursor = index + UINT64_C(1);
    return 1;
}

static inline int fbu_clf_token(
    const uint8_t *data, uint64_t len, uint64_t *cursor
) {
    uint64_t index = *cursor;
    uint64_t start = index;
    while (index < len) {
        uint8_t value = data[index];
        if (value == (uint8_t)' ') {
            if (index == start) return 0;
            *cursor = index + UINT64_C(1);
            return 1;
        }
        if (value < (uint8_t)'!' || value > (uint8_t)'~') {
            *cursor = index;
            return 0;
        }
        ++index;
    }
    *cursor = index;
    return 0;
}

static inline int fbu_clf_month(uint8_t a, uint8_t b, uint8_t c) {
    return (a == 'J' && b == 'a' && c == 'n')
        || (a == 'F' && b == 'e' && c == 'b')
        || (a == 'M' && b == 'a' && c == 'r')
        || (a == 'A' && b == 'p' && c == 'r')
        || (a == 'M' && b == 'a' && c == 'y')
        || (a == 'J' && b == 'u' && c == 'n')
        || (a == 'J' && b == 'u' && c == 'l')
        || (a == 'A' && b == 'u' && c == 'g')
        || (a == 'S' && b == 'e' && c == 'p')
        || (a == 'O' && b == 'c' && c == 't')
        || (a == 'N' && b == 'o' && c == 'v')
        || (a == 'D' && b == 'e' && c == 'c');
}

static inline int fbu_clf_timestamp(
    const uint8_t *data, uint64_t len, uint64_t *cursor
) {
    uint32_t value = 0;
    if (!fbu_clf_take(data, len, cursor, (uint8_t)'[')) return 0;
    if (!fbu_clf_pair(data, len, cursor, &value) || value < 1 || value > 31) return 0;
    if (!fbu_clf_take(data, len, cursor, (uint8_t)'/')) return 0;
    uint8_t month[3];
    for (uint32_t item = 0; item < UINT32_C(3); ++item) {
        uint64_t index = *cursor;
        if (index >= len) return 0;
        uint8_t character = data[index];
        if (!((character >= (uint8_t)'A' && character <= (uint8_t)'Z')
            || (character >= (uint8_t)'a' && character <= (uint8_t)'z'))) return 0;
        month[item] = character;
        *cursor = index + UINT64_C(1);
    }
    if (!fbu_clf_month(month[0], month[1], month[2])) return 0;
    if (!fbu_clf_take(data, len, cursor, (uint8_t)'/')) return 0;
    for (uint32_t item = 0; item < UINT32_C(4); ++item) {
        uint64_t index = *cursor;
        if (index >= len || !fbu_clf_digit(data[index])) return 0;
        *cursor = index + UINT64_C(1);
    }
    if (!fbu_clf_take(data, len, cursor, (uint8_t)':')) return 0;
    if (!fbu_clf_pair(data, len, cursor, &value) || value > 23) return 0;
    if (!fbu_clf_take(data, len, cursor, (uint8_t)':')) return 0;
    if (!fbu_clf_pair(data, len, cursor, &value) || value > 59) return 0;
    if (!fbu_clf_take(data, len, cursor, (uint8_t)':')) return 0;
    if (!fbu_clf_pair(data, len, cursor, &value) || value > 60) return 0;
    if (!fbu_clf_take(data, len, cursor, (uint8_t)' ')) return 0;
    uint64_t index = *cursor;
    if (index >= len || (data[index] != (uint8_t)'+' && data[index] != (uint8_t)'-')) return 0;
    *cursor = index + UINT64_C(1);
    if (!fbu_clf_pair(data, len, cursor, &value) || value > 23) return 0;
    if (!fbu_clf_pair(data, len, cursor, &value) || value > 59) return 0;
    if (!fbu_clf_take(data, len, cursor, (uint8_t)']')) return 0;
    return fbu_clf_take(data, len, cursor, (uint8_t)' ');
}

static inline uint32_t fbu_clf_method(
    const uint8_t *data, uint64_t start, uint64_t end
) {
    uint64_t length = end - start;
    if (length == UINT64_C(3)
        && data[start] == (uint8_t)'G'
        && data[start + UINT64_C(1)] == (uint8_t)'E'
        && data[start + UINT64_C(2)] == (uint8_t)'T') return FBU_METHOD_GET;
    if (length == UINT64_C(4)
        && data[start] == (uint8_t)'H'
        && data[start + UINT64_C(1)] == (uint8_t)'E'
        && data[start + UINT64_C(2)] == (uint8_t)'A'
        && data[start + UINT64_C(3)] == (uint8_t)'D') return FBU_METHOD_HEAD;
    if (length == UINT64_C(4)
        && data[start] == (uint8_t)'P'
        && data[start + UINT64_C(1)] == (uint8_t)'O'
        && data[start + UINT64_C(2)] == (uint8_t)'S'
        && data[start + UINT64_C(3)] == (uint8_t)'T') return FBU_METHOD_POST;
    return FBU_METHOD_OTHER;
}

static inline int fbu_clf_request(
    const uint8_t *data, uint64_t len, uint64_t *cursor, uint32_t *method_slot
) {
    if (!fbu_clf_take(data, len, cursor, (uint8_t)'"')) return 0;
    uint64_t request_start = *cursor;
    uint64_t method_end = UINT64_MAX;
    while (*cursor < len) {
        uint64_t index = *cursor;
#if FBU_CLF_HAVE_NEON
        /* The end of the method is already known.  In the URI/version tail,
         * spaces are ordinary request bytes, so a whole block is safe when it
         * has no quote, escape, or non-printable byte. */
        if (method_end != UINT64_MAX && len - index >= UINT64_C(16)) {
            uint8x16_t characters = vld1q_u8(data + index);
            uint8x16_t stops = vceqq_u8(characters, vdupq_n_u8((uint8_t)'"'));
            stops = vorrq_u8(stops, vceqq_u8(characters, vdupq_n_u8((uint8_t)'\\')));
            stops = vorrq_u8(stops, vcltq_u8(characters, vdupq_n_u8((uint8_t)' ')));
            stops = vorrq_u8(stops, vcgtq_u8(characters, vdupq_n_u8((uint8_t)'~')));
#if defined(__AARCH64EL__)
            /* Each comparison lane is 00 or ff. Shrinking adjacent pairs
               to one byte preserves four marker bits for each input byte. */
            uint64_t mask = vget_lane_u64(
                vreinterpret_u64_u8(vshrn_n_u16(vreinterpretq_u16_u8(stops), 4)), 0);
            if (mask == 0) {
                *cursor = index + UINT64_C(16);
                continue;
            }
            index += (uint64_t)__builtin_ctzll(mask) / UINT64_C(4);
            *cursor = index;
#else
            uint64x2_t words = vreinterpretq_u64_u8(stops);
            if (vgetq_lane_u64(words, 0) == UINT64_C(0)
                && vgetq_lane_u64(words, 1) == UINT64_C(0)) {
                *cursor = index + UINT64_C(16);
                continue;
            }
#endif
        }
#endif
        uint8_t value = data[index];
        if (value == (uint8_t)'"') {
            if (index == request_start) return 0;
            *cursor = index + UINT64_C(1);
            if (!fbu_clf_take(data, len, cursor, (uint8_t)' ')) return 0;
            uint64_t end = method_end == UINT64_MAX ? index : method_end;
            *method_slot = fbu_clf_method(data, request_start, end);
            return 1;
        }
        if (value == (uint8_t)'\\') {
            if (len - index < UINT64_C(2)) return 0;
            uint8_t escape = data[index + UINT64_C(1)];
            if (escape == (uint8_t)'x') {
                if (len - index < UINT64_C(4)
                    || !fbu_clf_hex(data[index + UINT64_C(2)])
                    || !fbu_clf_hex(data[index + UINT64_C(3)])) return 0;
                *cursor = index + UINT64_C(4);
                continue;
            }
            if (escape != (uint8_t)'"' && escape != (uint8_t)'\\'
                && escape != (uint8_t)'b' && escape != (uint8_t)'f'
                && escape != (uint8_t)'n' && escape != (uint8_t)'r'
                && escape != (uint8_t)'t' && escape != (uint8_t)'v') return 0;
            *cursor = index + UINT64_C(2);
            continue;
        }
        if (value < (uint8_t)' ' || value > (uint8_t)'~') return 0;
        if (value == (uint8_t)' ' && method_end == UINT64_MAX) method_end = index;
        *cursor = index + UINT64_C(1);
    }
    return 0;
}

static inline int fbu_clf_status(
    const uint8_t *data, uint64_t len, uint64_t *cursor, uint32_t *status_slot
) {
    uint64_t index = *cursor;
    *status_slot = FBU_STATUS_OTHER;
    if (index < len && data[index] == (uint8_t)'-') {
        *cursor = index + UINT64_C(1);
        return fbu_clf_take(data, len, cursor, (uint8_t)' ');
    }
    uint32_t first = 0;
    for (uint32_t item = 0; item < UINT32_C(3); ++item) {
        index = *cursor;
        if (index >= len || !fbu_clf_digit(data[index])) return 0;
        if (item == 0) first = (uint32_t)(data[index] - (uint8_t)'0');
        *cursor = index + UINT64_C(1);
    }
    if (!fbu_clf_take(data, len, cursor, (uint8_t)' ')) return 0;
    if (first >= 1 && first <= 5) *status_slot = FBU_STATUS_1XX + first - 1;
    return 1;
}

static inline int fbu_clf_line_end(
    const uint8_t *data, uint64_t len, uint64_t *cursor
) {
    uint64_t index = *cursor;
    if (index == len) return 1;
    if (data[index] == (uint8_t)'\n') {
        *cursor = index + UINT64_C(1);
        return 1;
    }
    if (data[index] == (uint8_t)'\r'
        && index + UINT64_C(1) < len
        && data[index + UINT64_C(1)] == (uint8_t)'\n') {
        *cursor = index + UINT64_C(2);
        return 1;
    }
    return 0;
}

static inline int fbu_clf_size(
    const uint8_t *data,
    uint64_t len,
    uint64_t *cursor,
    int *missing,
    uint64_t *response_bytes
) {
    uint64_t index = *cursor;
    *missing = 0;
    *response_bytes = UINT64_C(0);
    if (index < len && data[index] == (uint8_t)'-') {
        *missing = 1;
        *cursor = index + UINT64_C(1);
        return fbu_clf_line_end(data, len, cursor);
    }
    uint64_t start = index;
    uint64_t value = UINT64_C(0);
    while (index < len && data[index] != (uint8_t)'\r' && data[index] != (uint8_t)'\n') {
        uint8_t character = data[index];
        if (!fbu_clf_digit(character)) {
            *cursor = index;
            return 0;
        }
        uint64_t digit = (uint64_t)(character - (uint8_t)'0');
        if (value > (UINT64_MAX - digit) / UINT64_C(10)) {
            *cursor = index;
            return 0;
        }
        value = value * UINT64_C(10) + digit;
        ++index;
    }
    *cursor = index;
    if (index == start || !fbu_clf_line_end(data, len, cursor)) return 0;
    *response_bytes = value;
    return 1;
}

static inline int fbu_clf_line(
    const uint8_t *data,
    uint64_t len,
    uint64_t *cursor,
    uint32_t *method_slot,
    uint32_t *status_slot,
    int *missing,
    uint64_t *response_bytes
) {
    for (uint32_t item = 0; item < UINT32_C(3); ++item) {
        if (!fbu_clf_token(data, len, cursor)) return 0;
    }
    if (!fbu_clf_timestamp(data, len, cursor)) return 0;
    if (!fbu_clf_request(data, len, cursor, method_slot)) return 0;
    if (!fbu_clf_status(data, len, cursor, status_slot)) return 0;
    return fbu_clf_size(data, len, cursor, missing, response_bytes);
}

__attribute__((visibility("default"), noinline))
void @SYMBOL@(const uint8_t *data, uint64_t len, uint64_t *out) {
    if (len > UINT64_C(@MAX_BYTES@)) __builtin_trap();
    if (out == (uint64_t *)0) __builtin_trap();
    if (len != UINT64_C(0) && data == (const uint8_t *)0) __builtin_trap();

    uint64_t summary[FBU_SUMMARY_SLOTS] = {0};
    uint64_t index = UINT64_C(0);
    while (index < len) {
        ++summary[FBU_PHYSICAL_LINES];
        uint64_t cursor = index;
        uint32_t method_slot = FBU_METHOD_OTHER;
        uint32_t status_slot = FBU_STATUS_OTHER;
        int missing = 0;
        uint64_t response_bytes = UINT64_C(0);
        if (!fbu_clf_line(
            data, len, &cursor, &method_slot, &status_slot, &missing, &response_bytes
        )) {
            ++summary[FBU_MALFORMED_RECORDS];
            index = fbu_clf_next_lf(data, len, cursor);
            if (index < len) ++index;
            continue;
        }
        index = cursor;
        ++summary[FBU_VALID_RECORDS];
        ++summary[method_slot];
        ++summary[status_slot];
        if (missing) {
            ++summary[FBU_MISSING_RESPONSE_BYTES];
        } else {
            uint64_t previous = summary[FBU_RESPONSE_BYTES];
            summary[FBU_RESPONSE_BYTES] += response_bytes;
            if (summary[FBU_RESPONSE_BYTES] < previous) {
                summary[FBU_RESPONSE_BYTES_OVERFLOW] = UINT64_C(1);
            }
        }
    }
    for (uint32_t slot = 0; slot < FBU_SUMMARY_SLOTS; ++slot) out[slot] = summary[slot];
}
'''


def emit_clf_c(*, symbol: str, maximum_bytes: int, module_hash: str) -> str:
    """Render the fixed parser/reducer as standalone C11-mode source."""

    return (
        _C_TEMPLATE.replace("@SYMBOL@", symbol)
        .replace("@MAX_BYTES@", str(maximum_bytes))
        .replace("@MODULE_HASH@", module_hash)
    )
