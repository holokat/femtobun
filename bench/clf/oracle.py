#!/usr/bin/env python3
"""Independent Python oracle for the CLF summary benchmark."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import BinaryIO


MASK64 = (1 << 64) - 1
SUMMARY_SLOTS = 16

PHYSICAL = 0
VALID = 1
MALFORMED = 2
BYTE_SUM = 3
BYTE_SUM_OVERFLOW = 4
BYTE_MISSING = 5
STATUS_1XX = 6
STATUS_OTHER = 11
METHOD_GET = 12
METHOD_HEAD = 13
METHOD_POST = 14
METHOD_OTHER = 15

_RECORD = re.compile(
    rb"(?P<host>[\x21-\x7e]+) "
    rb"(?P<ident>[\x21-\x7e]+) "
    rb"(?P<user>[\x21-\x7e]+) "
    rb"\[(?P<day>[0-9]{2})/"
    rb"(?P<month>Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)/"
    rb"(?P<year>[0-9]{4}):"
    rb"(?P<hour>[0-9]{2}):(?P<minute>[0-9]{2}):(?P<second>[0-9]{2}) "
    rb"(?P<zone_sign>[+-])(?P<zone_hour>[0-9]{2})(?P<zone_minute>[0-9]{2})\] "
    rb"\x22(?P<request>(?:[\x20-\x21\x23-\x5b\x5d-\x7e]|"
    rb"\\(?:[\\\"bfnrtv]|x[0-9A-Fa-f]{2}))+)\x22 "
    rb"(?P<status>-|[0-9]{3}) (?P<size>-|[0-9]+)"
)


def _physical_lines(data: bytes) -> Iterator[bytes]:
    """Yield benchmark lines without their LF or one immediately preceding CR."""

    start = 0
    while start < len(data):
        newline = data.find(b"\n", start)
        if newline < 0:
            line = data[start:]
            start = len(data)
        else:
            line = data[start:newline]
            start = newline + 1
            if line.endswith(b"\r"):
                line = line[:-1]
        yield line


def _stream_lines(handle: BinaryIO) -> Iterator[tuple[bytes, bytes]]:
    """Yield (original bytes, logical line) without creating a phantom EOF line."""

    for original in handle:
        line = original
        if line.endswith(b"\n"):
            line = line[:-1]
            if line.endswith(b"\r"):
                line = line[:-1]
        yield original, line


def _parse_record(line: bytes) -> tuple[int, int, int | None] | None:
    """Return method slot, status slot, and optional byte count for one record."""

    match = _RECORD.fullmatch(line)
    if match is None:
        return None

    day = int(match["day"])
    hour = int(match["hour"])
    minute = int(match["minute"])
    second = int(match["second"])
    zone_hour = int(match["zone_hour"])
    zone_minute = int(match["zone_minute"])
    if not (
        1 <= day <= 31
        and 0 <= hour <= 23
        and 0 <= minute <= 59
        and 0 <= second <= 60
        and 0 <= zone_hour <= 23
        and 0 <= zone_minute <= 59
    ):
        return None

    request = match["request"]
    method = request.split(b" ", 1)[0]
    method_slot = {
        b"GET": METHOD_GET,
        b"HEAD": METHOD_HEAD,
        b"POST": METHOD_POST,
    }.get(method, METHOD_OTHER)

    status = match["status"]
    if status != b"-" and b"1" <= status[:1] <= b"5":
        status_slot = STATUS_1XX + status[0] - ord("1")
    else:
        status_slot = STATUS_OTHER

    size_text = match["size"]
    if size_text == b"-":
        size = None
    else:
        size = int(size_text)
        if size > MASK64:
            return None
    return method_slot, status_slot, size


def _summarize(lines: Iterable[bytes]) -> list[int]:
    summary = [0] * SUMMARY_SLOTS
    for line in lines:
        summary[PHYSICAL] += 1
        parsed = _parse_record(line)
        if parsed is None:
            summary[MALFORMED] += 1
            continue
        method_slot, status_slot, size = parsed
        summary[VALID] += 1
        summary[method_slot] += 1
        summary[status_slot] += 1
        if size is None:
            summary[BYTE_MISSING] += 1
        else:
            total = summary[BYTE_SUM] + size
            if total > MASK64:
                summary[BYTE_SUM_OVERFLOW] = 1
            summary[BYTE_SUM] = total & MASK64
    validate_summary(summary)
    return summary


def summarize_bytes(data: bytes) -> list[int]:
    """Summarize an in-memory byte string using the benchmark profile."""

    return _summarize(_physical_lines(data))


def summarize_path(path: Path) -> dict[str, object]:
    """Hash and summarize a file in one streaming pass."""

    digest = hashlib.sha256()
    length = 0

    def logical_lines() -> Iterator[bytes]:
        nonlocal length
        with path.open("rb") as handle:
            for original, line in _stream_lines(handle):
                digest.update(original)
                length += len(original)
                yield line

    summary = _summarize(logical_lines())
    return {"bytes": length, "sha256": digest.hexdigest(), "summary": summary}


def validate_summary(summary: list[int]) -> None:
    if len(summary) != SUMMARY_SLOTS:
        raise ValueError("CLF summary must contain exactly 16 u64 values")
    if any(isinstance(value, bool) or not 0 <= value <= MASK64 for value in summary):
        raise ValueError("CLF summary values must be u64 integers")
    if summary[PHYSICAL] != summary[VALID] + summary[MALFORMED]:
        raise ValueError("physical line count does not equal valid plus malformed")
    if sum(summary[STATUS_1XX : STATUS_OTHER + 1]) != summary[VALID]:
        raise ValueError("status buckets do not sum to valid records")
    if sum(summary[METHOD_GET : METHOD_OTHER + 1]) != summary[VALID]:
        raise ValueError("method buckets do not sum to valid records")
    if summary[BYTE_SUM_OVERFLOW] not in (0, 1):
        raise ValueError("byte-sum overflow flag is not sticky boolean data")
    if summary[BYTE_MISSING] > summary[VALID]:
        raise ValueError("missing-byte count exceeds valid records")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    print(json.dumps(summarize_path(args.path), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
