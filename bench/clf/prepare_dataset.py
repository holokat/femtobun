#!/usr/bin/env python3
"""Fetch, verify, and expand the pinned NASA CLF benchmark trace."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import tempfile
import urllib.request
from pathlib import Path
from typing import BinaryIO


ROOT = Path(__file__).resolve().parents[2]
SOURCE_URL = "https://ita.ee.lbl.gov/traces/NASA_access_log_Jul95.gz"
DEFAULT_COMPRESSED = ROOT / ".sandbox-work" / "datasets" / "NASA_access_log_Jul95.gz"
DEFAULT_RAW = ROOT / ".sandbox-work" / "nasa-log" / "NASA_access_log_Jul95"

COMPRESSED_BYTES = 20_676_672
COMPRESSED_SHA256 = "199109ed0f273e095da6ccd5fc9dc4cd8bb58daa06d62135e62090fea9d27488"
RAW_BYTES = 205_242_368
RAW_SHA256 = "96551161b5bdcaacbc3c17fa108191c478fb35dfe87895c16e34a8f6552bf29a"


class DatasetError(RuntimeError):
    """A preparation failure that leaves any existing dataset untouched."""


def digest_stream(source: BinaryIO, destination: BinaryIO | None = None) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    while True:
        block = source.read(1024 * 1024)
        if not block:
            break
        digest.update(block)
        size += len(block)
        if destination is not None:
            destination.write(block)
    return size, digest.hexdigest()


def inspect(path: Path) -> tuple[int, str]:
    with path.open("rb") as handle:
        return digest_stream(handle)


def require_expected(path: Path, expected_bytes: int, expected_hash: str) -> None:
    size, digest = inspect(path)
    if size != expected_bytes or digest != expected_hash:
        raise DatasetError(
            f"refusing unexpected existing file {path}: "
            f"expected {expected_bytes} bytes and {expected_hash}, found {size} bytes and {digest}"
        )


def temporary_path(parent: Path, prefix: str) -> tuple[int, Path]:
    descriptor, name = tempfile.mkstemp(prefix=prefix, dir=parent)
    return descriptor, Path(name)


def fetch(compressed: Path) -> bool:
    if compressed.exists():
        require_expected(compressed, COMPRESSED_BYTES, COMPRESSED_SHA256)
        return False

    compressed.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = temporary_path(compressed.parent, ".nasa-jul95-download-")
    try:
        request = urllib.request.Request(
            SOURCE_URL,
            headers={"User-Agent": "Femtobun/0.3 dataset preparation"},
        )
        with os.fdopen(descriptor, "wb") as output:
            with urllib.request.urlopen(request, timeout=60) as response:
                size, digest = digest_stream(response, output)
            output.flush()
            os.fsync(output.fileno())
        if size != COMPRESSED_BYTES or digest != COMPRESSED_SHA256:
            raise DatasetError(
                "downloaded trace failed verification: "
                f"expected {COMPRESSED_BYTES} bytes and {COMPRESSED_SHA256}, "
                f"found {size} bytes and {digest}"
            )
        if compressed.exists():
            require_expected(compressed, COMPRESSED_BYTES, COMPRESSED_SHA256)
            temporary.unlink()
            return False
        os.replace(temporary, compressed)
        return True
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def expand(compressed: Path, raw: Path) -> bool:
    if raw.exists():
        require_expected(raw, RAW_BYTES, RAW_SHA256)
        return False

    raw.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = temporary_path(raw.parent, ".nasa-jul95-raw-")
    try:
        with gzip.open(compressed, "rb") as source, os.fdopen(descriptor, "wb") as output:
            size, digest = digest_stream(source, output)
            output.flush()
            os.fsync(output.fileno())
        if size != RAW_BYTES or digest != RAW_SHA256:
            raise DatasetError(
                "expanded trace failed verification: "
                f"expected {RAW_BYTES} bytes and {RAW_SHA256}, found {size} bytes and {digest}"
            )
        if raw.exists():
            require_expected(raw, RAW_BYTES, RAW_SHA256)
            temporary.unlink()
            return False
        os.replace(temporary, raw)
        return True
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compressed", type=Path, default=DEFAULT_COMPRESSED)
    parser.add_argument("--raw", type=Path, default=DEFAULT_RAW)
    args = parser.parse_args()

    compressed = args.compressed.expanduser().resolve()
    raw = args.raw.expanduser().resolve()
    downloaded = fetch(compressed)
    expanded = expand(compressed, raw)
    print(
        json.dumps(
            {
                "ok": True,
                "source": SOURCE_URL,
                "downloaded": downloaded,
                "expanded": expanded,
                "compressed": {
                    "path": str(compressed),
                    "bytes": COMPRESSED_BYTES,
                    "sha256": COMPRESSED_SHA256,
                },
                "raw": {
                    "path": str(raw),
                    "bytes": RAW_BYTES,
                    "sha256": RAW_SHA256,
                },
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (DatasetError, OSError) as error:
        raise SystemExit(f"prepare_dataset: {error}") from error
