"""Append-only transaction receipts and checked restoration."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping

from . import __version__
from .codec import content_hash, decode, encode
from .model import FbuError, Program


HISTORY_SCHEMA = "femtobun.transaction/0"


def transaction_record(
    before: Program,
    after: Program,
    patch: Mapping[str, Any],
    preview: Mapping[str, Any],
    *,
    output: str | None = None,
) -> Dict[str, Any]:
    """Build a self-contained receipt that can restore the exact base module."""

    before_bytes = encode(before)
    after_bytes = encode(after)
    patch_bytes = json.dumps(
        patch,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    patch_sha256 = hashlib.sha256(patch_bytes).hexdigest()
    identity = secrets.token_hex(12)
    record: Dict[str, Any] = {
        "schema": HISTORY_SCHEMA,
        "transaction_id": identity,
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "femtobun_version": __version__,
        "program_id": before.program_id,
        "base_sha256": content_hash(before),
        "result_sha256": content_hash(after),
        "patch_sha256": patch_sha256,
        "patch": dict(patch),
        "impact": preview["impact"],
        "before_fbu_base64": base64.b64encode(before_bytes).decode("ascii"),
        "after_fbu_base64": base64.b64encode(after_bytes).decode("ascii"),
    }
    if output is not None:
        record["output"] = output
    return record


def append_history(path: Path, record: Mapping[str, Any]) -> None:
    """Append one compact JSON record under an exclusive advisory lock."""

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        line = (
            json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            + "\n"
        ).encode("utf-8")
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            try:
                import fcntl

                fcntl.flock(descriptor, fcntl.LOCK_EX)
            except ImportError:  # pragma: no cover, POSIX is the supported CLI host
                pass
            with os.fdopen(descriptor, "ab", closefd=False) as handle:
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
        finally:
            os.close(descriptor)
    except OSError as error:
        raise FbuError("E_HISTORY_IO", f"cannot append transaction history {path}: {error}") from error


def read_history(path: Path) -> list[Dict[str, Any]]:
    """Read and validate every JSONL transaction receipt."""

    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise FbuError("E_HISTORY_IO", f"cannot read transaction history {path}: {error}") from error

    records = []
    for index, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as error:
            raise FbuError(
                "E_HISTORY_FORMAT",
                f"invalid JSON on history line {index}: {error}",
                details={"line": index},
            ) from error
        if not isinstance(record, dict) or record.get("schema") != HISTORY_SCHEMA:
            raise FbuError(
                "E_HISTORY_FORMAT",
                f"history line {index} is not a {HISTORY_SCHEMA!r} record",
                details={"line": index},
            )
        records.append(record)
    return records


def history_summaries(records: Iterable[Mapping[str, Any]]) -> list[Dict[str, Any]]:
    """Return receipts without embedded modules or full patch bodies."""

    fields = (
        "transaction_id",
        "recorded_at",
        "femtobun_version",
        "program_id",
        "base_sha256",
        "result_sha256",
        "patch_sha256",
        "impact",
        "output",
    )
    return [{field: record[field] for field in fields if field in record} for record in records]


def restore_program(
    current: Program,
    records: Iterable[Mapping[str, Any]],
    transaction_id: str,
) -> Program:
    """Restore a transaction base only when the current module is its exact result."""

    matches = [record for record in records if record.get("transaction_id") == transaction_id]
    if len(matches) != 1:
        raise FbuError(
            "E_HISTORY_ID",
            f"expected one history record for transaction {transaction_id!r}, found {len(matches)}",
            hint="Run fbu history and choose one listed transaction_id.",
        )
    record = matches[0]
    current_hash = content_hash(current)
    if record.get("result_sha256") != current_hash:
        raise FbuError(
            "E_HISTORY_STATE",
            "current module is not the recorded transaction result",
            hint="Revert only the transaction that produced the current module.",
            details={
                "current_sha256": current_hash,
                "required_sha256": record.get("result_sha256"),
            },
        )
    try:
        before_bytes = base64.b64decode(record["before_fbu_base64"], validate=True)
    except (KeyError, TypeError, ValueError, binascii.Error) as error:
        raise FbuError("E_HISTORY_FORMAT", "history record has an invalid base module") from error
    restored = decode(before_bytes)
    if content_hash(restored) != record.get("base_sha256"):
        raise FbuError("E_HISTORY_FORMAT", "history base module hash does not match its receipt")
    return restored
