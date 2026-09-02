"""Exact aggregate protocol shared by Bunlog's sandbox and local server."""

from __future__ import annotations


MAX_INPUT_BYTES = 1 << 28
U64_MAX = (1 << 64) - 1
COMPARE_TARGET_BYTES = 64 << 20
MAX_COMPARE_PASSES = 1_000_000
SUMMARY_KEYS = (
    "physical_lines",
    "valid_records",
    "malformed_records",
    "known_response_bytes",
    "byte_sum_overflow",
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


def checked_summary(summary: object) -> list[int]:
    if not isinstance(summary, list) or len(summary) != len(SUMMARY_KEYS):
        raise RuntimeError("unexpected kernel summary")
    if any(
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 0 <= value <= U64_MAX
        for value in summary
    ):
        raise RuntimeError("invalid kernel summary")
    values = list(summary)
    if values[0] != values[1] + values[2]:
        raise RuntimeError("invalid line totals")
    if sum(values[6:12]) != values[1] or sum(values[12:16]) != values[1]:
        raise RuntimeError("invalid aggregate totals")
    if values[4] > 1 or values[5] > values[1]:
        raise RuntimeError("invalid data-quality totals")
    return values


def named_summary(values: list[int]) -> dict[str, object]:
    checked = checked_summary(values)
    result: dict[str, object] = {
        key: str(value) for key, value in zip(SUMMARY_KEYS, checked)
    }
    result["byte_sum_overflow"] = bool(checked[4])
    return result


def comparison_passes(mode: str, input_bytes: int) -> int:
    if mode != "compare":
        return 1
    if input_bytes == 0:
        return MAX_COMPARE_PASSES
    return min(
        MAX_COMPARE_PASSES,
        max(1, (COMPARE_TARGET_BYTES + input_bytes - 1) // input_bytes),
    )


def _summary_values(summary: object) -> list[int]:
    if not isinstance(summary, dict) or set(summary) != set(SUMMARY_KEYS):
        raise RuntimeError("invalid summary schema")
    values: list[int] = []
    for key in SUMMARY_KEYS:
        value = summary[key]
        if key == "byte_sum_overflow":
            if not isinstance(value, bool):
                raise RuntimeError("invalid overflow flag")
            values.append(int(value))
            continue
        if (
            not isinstance(value, str)
            or not value.isascii()
            or not value.isdecimal()
            or len(value) > 20
            or (len(value) > 1 and value.startswith("0"))
        ):
            raise RuntimeError("invalid decimal aggregate")
        integer = int(value)
        if integer > U64_MAX:
            raise RuntimeError("aggregate exceeds u64")
        values.append(integer)
    return checked_summary(values)


def validated_response(
    payload: object, *, expected_mode: str, expected_input_bytes: int
) -> dict[str, object]:
    if not isinstance(payload, dict) or set(payload) != {
        "ok",
        "mode",
        "input_bytes",
        "passes",
        "summary",
        "engines",
    }:
        raise RuntimeError("invalid response schema")
    if payload["ok"] is not True or payload["mode"] != expected_mode:
        raise RuntimeError("invalid response identity")
    if (
        isinstance(payload["input_bytes"], bool)
        or not isinstance(payload["input_bytes"], int)
        or payload["input_bytes"] != expected_input_bytes
    ):
        raise RuntimeError("invalid response input length")
    expected_passes = comparison_passes(expected_mode, expected_input_bytes)
    if (
        isinstance(payload["passes"], bool)
        or not isinstance(payload["passes"], int)
        or payload["passes"] != expected_passes
    ):
        raise RuntimeError("invalid response pass count")
    values = _summary_values(payload["summary"])
    expected_engines = (
        ("femtobun", "c", "rust") if expected_mode == "compare" else ("femtobun",)
    )
    engines = payload["engines"]
    if not isinstance(engines, list) or len(engines) != len(expected_engines):
        raise RuntimeError("invalid engine list")
    clean_engines: list[dict[str, object]] = []
    for item, expected_name in zip(engines, expected_engines):
        if not isinstance(item, dict) or set(item) != {"engine", "elapsed_ns_total"}:
            raise RuntimeError("invalid engine result")
        elapsed = item["elapsed_ns_total"]
        if (
            item["engine"] != expected_name
            or isinstance(elapsed, bool)
            or not isinstance(elapsed, int)
            or not 0 < elapsed <= U64_MAX
        ):
            raise RuntimeError("invalid engine measurement")
        clean_engines.append({"engine": expected_name, "elapsed_ns_total": elapsed})
    return {
        "ok": True,
        "mode": expected_mode,
        "input_bytes": expected_input_bytes,
        "passes": expected_passes,
        "summary": named_summary(values),
        "engines": clean_engines,
    }
