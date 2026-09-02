#include <stdint.h>

#define MAX_BYTES UINT64_C(268435456)
#define SUMMARY_SLOTS 16

enum {
    PHYSICAL = 0,
    VALID = 1,
    MALFORMED = 2,
    BYTE_SUM = 3,
    BYTE_SUM_OVERFLOW = 4,
    BYTE_MISSING = 5,
    STATUS_1XX = 6,
    STATUS_OTHER = 11,
    METHOD_GET = 12,
    METHOD_HEAD = 13,
    METHOD_POST = 14,
    METHOD_OTHER = 15,
};

static int is_digit(uint8_t value) {
    return value >= (uint8_t)'0' && value <= (uint8_t)'9';
}

static int is_hex(uint8_t value) {
    return is_digit(value)
        || (value >= (uint8_t)'A' && value <= (uint8_t)'F')
        || (value >= (uint8_t)'a' && value <= (uint8_t)'f');
}

static int expect_byte(const uint8_t *data, uint64_t len, uint64_t *cursor, uint8_t value) {
    if (*cursor >= len || data[*cursor] != value) return 0;
    *cursor += UINT64_C(1);
    return 1;
}

static int parse_token(const uint8_t *data, uint64_t len, uint64_t *cursor) {
    uint64_t start = *cursor;
    while (*cursor < len && data[*cursor] >= UINT8_C(0x21)
           && data[*cursor] <= UINT8_C(0x7e)) {
        *cursor += UINT64_C(1);
    }
    return *cursor != start;
}

static int parse_two_digits(
    const uint8_t *data,
    uint64_t len,
    uint64_t *cursor,
    unsigned minimum,
    unsigned maximum
) {
    if (*cursor > len || len - *cursor < UINT64_C(2)) return 0;
    uint8_t first = data[*cursor];
    uint8_t second = data[*cursor + UINT64_C(1)];
    if (!is_digit(first) || !is_digit(second)) return 0;
    unsigned value = (unsigned)(first - (uint8_t)'0') * 10U
        + (unsigned)(second - (uint8_t)'0');
    if (value < minimum || value > maximum) return 0;
    *cursor += UINT64_C(2);
    return 1;
}

static int parse_month(const uint8_t *data, uint64_t len, uint64_t *cursor) {
    static const uint8_t months[12][3] = {
        {'J', 'a', 'n'}, {'F', 'e', 'b'}, {'M', 'a', 'r'}, {'A', 'p', 'r'},
        {'M', 'a', 'y'}, {'J', 'u', 'n'}, {'J', 'u', 'l'}, {'A', 'u', 'g'},
        {'S', 'e', 'p'}, {'O', 'c', 't'}, {'N', 'o', 'v'}, {'D', 'e', 'c'},
    };
    if (*cursor > len || len - *cursor < UINT64_C(3)) return 0;
    for (unsigned month = 0; month < 12U; ++month) {
        if (data[*cursor] == months[month][0]
            && data[*cursor + UINT64_C(1)] == months[month][1]
            && data[*cursor + UINT64_C(2)] == months[month][2]) {
            *cursor += UINT64_C(3);
            return 1;
        }
    }
    return 0;
}

static int parse_timestamp(const uint8_t *data, uint64_t len, uint64_t *cursor) {
    if (!expect_byte(data, len, cursor, (uint8_t)'[')
        || !parse_two_digits(data, len, cursor, 1U, 31U)
        || !expect_byte(data, len, cursor, (uint8_t)'/')
        || !parse_month(data, len, cursor)
        || !expect_byte(data, len, cursor, (uint8_t)'/')) return 0;
    for (unsigned index = 0; index < 4U; ++index) {
        if (*cursor >= len || !is_digit(data[*cursor])) return 0;
        *cursor += UINT64_C(1);
    }
    if (!expect_byte(data, len, cursor, (uint8_t)':')
        || !parse_two_digits(data, len, cursor, 0U, 23U)
        || !expect_byte(data, len, cursor, (uint8_t)':')
        || !parse_two_digits(data, len, cursor, 0U, 59U)
        || !expect_byte(data, len, cursor, (uint8_t)':')
        || !parse_two_digits(data, len, cursor, 0U, 60U)
        || !expect_byte(data, len, cursor, (uint8_t)' ')) return 0;
    if (*cursor >= len || (data[*cursor] != (uint8_t)'+' && data[*cursor] != (uint8_t)'-')) {
        return 0;
    }
    *cursor += UINT64_C(1);
    return parse_two_digits(data, len, cursor, 0U, 23U)
        && parse_two_digits(data, len, cursor, 0U, 59U)
        && expect_byte(data, len, cursor, (uint8_t)']');
}

static int classify_method(
    const uint8_t *data,
    uint64_t start,
    uint64_t end
) {
    uint64_t length = end - start;
    if (length == UINT64_C(3)
        && data[start] == (uint8_t)'G'
        && data[start + UINT64_C(1)] == (uint8_t)'E'
        && data[start + UINT64_C(2)] == (uint8_t)'T') return METHOD_GET;
    if (length == UINT64_C(4)
        && data[start] == (uint8_t)'H'
        && data[start + UINT64_C(1)] == (uint8_t)'E'
        && data[start + UINT64_C(2)] == (uint8_t)'A'
        && data[start + UINT64_C(3)] == (uint8_t)'D') return METHOD_HEAD;
    if (length == UINT64_C(4)
        && data[start] == (uint8_t)'P'
        && data[start + UINT64_C(1)] == (uint8_t)'O'
        && data[start + UINT64_C(2)] == (uint8_t)'S'
        && data[start + UINT64_C(3)] == (uint8_t)'T') return METHOD_POST;
    return METHOD_OTHER;
}

static int parse_request(
    const uint8_t *data,
    uint64_t len,
    uint64_t *cursor,
    int *method_slot
) {
    if (!expect_byte(data, len, cursor, (uint8_t)'"')) return 0;
    uint64_t start = *cursor;
    uint64_t method_end = UINT64_MAX;
    int nonempty = 0;
    while (*cursor < len) {
        uint8_t value = data[*cursor];
        if (value == (uint8_t)'"') {
            if (!nonempty) return 0;
            uint64_t end = method_end == UINT64_MAX ? *cursor : method_end;
            *method_slot = classify_method(data, start, end);
            *cursor += UINT64_C(1);
            return 1;
        }
        if (value == (uint8_t)'\\') {
            if (len - *cursor < UINT64_C(2)) return 0;
            uint8_t escaped = data[*cursor + UINT64_C(1)];
            if (escaped == (uint8_t)'x') {
                if (len - *cursor < UINT64_C(4)
                    || !is_hex(data[*cursor + UINT64_C(2)])
                    || !is_hex(data[*cursor + UINT64_C(3)])) return 0;
                *cursor += UINT64_C(4);
            } else {
                if (escaped != (uint8_t)'\\' && escaped != (uint8_t)'"'
                    && escaped != (uint8_t)'b' && escaped != (uint8_t)'f'
                    && escaped != (uint8_t)'n' && escaped != (uint8_t)'r'
                    && escaped != (uint8_t)'t' && escaped != (uint8_t)'v') return 0;
                *cursor += UINT64_C(2);
            }
            nonempty = 1;
            continue;
        }
        if (value < UINT8_C(0x20) || value > UINT8_C(0x7e)) return 0;
        if (value == (uint8_t)' ' && method_end == UINT64_MAX) method_end = *cursor;
        *cursor += UINT64_C(1);
        nonempty = 1;
    }
    return 0;
}

static int parse_status(
    const uint8_t *data,
    uint64_t len,
    uint64_t *cursor,
    int *status_slot
) {
    if (*cursor >= len) return 0;
    if (data[*cursor] == (uint8_t)'-') {
        *cursor += UINT64_C(1);
        *status_slot = STATUS_OTHER;
        return 1;
    }
    if (len - *cursor < UINT64_C(3)
        || !is_digit(data[*cursor])
        || !is_digit(data[*cursor + UINT64_C(1)])
        || !is_digit(data[*cursor + UINT64_C(2)])) return 0;
    uint8_t first = data[*cursor];
    *cursor += UINT64_C(3);
    *status_slot = first >= (uint8_t)'1' && first <= (uint8_t)'5'
        ? STATUS_1XX + (int)(first - (uint8_t)'1')
        : STATUS_OTHER;
    return 1;
}

static int parse_size(
    const uint8_t *data,
    uint64_t len,
    uint64_t *cursor,
    uint64_t *size,
    int *missing
) {
    if (*cursor >= len) return 0;
    if (data[*cursor] == (uint8_t)'-') {
        *cursor += UINT64_C(1);
        *missing = 1;
        *size = UINT64_C(0);
        return 1;
    }
    uint64_t value = UINT64_C(0);
    uint64_t start = *cursor;
    while (*cursor < len && is_digit(data[*cursor])) {
        uint64_t digit = (uint64_t)(data[*cursor] - (uint8_t)'0');
        if (value > (UINT64_MAX - digit) / UINT64_C(10)) return 0;
        value = value * UINT64_C(10) + digit;
        *cursor += UINT64_C(1);
    }
    if (*cursor == start) return 0;
    *missing = 0;
    *size = value;
    return 1;
}

static int parse_record(
    const uint8_t *data,
    uint64_t len,
    uint64_t *cursor,
    int *method_slot,
    int *status_slot,
    uint64_t *size,
    int *missing
) {
    return parse_token(data, len, cursor)
        && expect_byte(data, len, cursor, (uint8_t)' ')
        && parse_token(data, len, cursor)
        && expect_byte(data, len, cursor, (uint8_t)' ')
        && parse_token(data, len, cursor)
        && expect_byte(data, len, cursor, (uint8_t)' ')
        && parse_timestamp(data, len, cursor)
        && expect_byte(data, len, cursor, (uint8_t)' ')
        && parse_request(data, len, cursor, method_slot)
        && expect_byte(data, len, cursor, (uint8_t)' ')
        && parse_status(data, len, cursor, status_slot)
        && expect_byte(data, len, cursor, (uint8_t)' ')
        && parse_size(data, len, cursor, size, missing);
}

__attribute__((visibility("default"), noinline))
void bench_kernel(const uint8_t *data, uint64_t len, uint64_t *out) {
    if (len > MAX_BYTES || out == (uint64_t *)0
        || (len != UINT64_C(0) && data == (const uint8_t *)0)) __builtin_trap();

    uint64_t summary[SUMMARY_SLOTS] = {0};
    uint64_t cursor = UINT64_C(0);
    while (cursor < len) {
        summary[PHYSICAL] += UINT64_C(1);
        int method_slot = METHOD_OTHER;
        int status_slot = STATUS_OTHER;
        uint64_t size = UINT64_C(0);
        int missing = 0;
        int valid = parse_record(
            data, len, &cursor, &method_slot, &status_slot, &size, &missing
        );
        if (valid) {
            if (cursor == len) {
                /* A nonempty EOF tail is one final record. */
            } else if (data[cursor] == (uint8_t)'\n') {
                cursor += UINT64_C(1);
            } else if (data[cursor] == (uint8_t)'\r'
                       && len - cursor >= UINT64_C(2)
                       && data[cursor + UINT64_C(1)] == (uint8_t)'\n') {
                cursor += UINT64_C(2);
            } else {
                valid = 0;
            }
        }
        if (!valid) {
            while (cursor < len && data[cursor] != (uint8_t)'\n') cursor += UINT64_C(1);
            if (cursor < len) cursor += UINT64_C(1);
            summary[MALFORMED] += UINT64_C(1);
            continue;
        }
        summary[VALID] += UINT64_C(1);
        summary[method_slot] += UINT64_C(1);
        summary[status_slot] += UINT64_C(1);
        if (missing) {
            summary[BYTE_MISSING] += UINT64_C(1);
        } else {
            uint64_t previous = summary[BYTE_SUM];
            summary[BYTE_SUM] += size;
            if (summary[BYTE_SUM] < previous) summary[BYTE_SUM_OVERFLOW] = UINT64_C(1);
        }
    }
    for (unsigned index = 0; index < SUMMARY_SLOTS; ++index) out[index] = summary[index];
}
