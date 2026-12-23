"""Interpreter, analysis, and native C bootstrap backend."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Dict

from .checked_sum import CheckedSum, RESULT_BYTES, emit_checked_sum_c
from .clf import ClfSummary, SUMMARY_BYTES, emit_clf_c, summarize_clf
from .codec import content_hash
from .model import (
    BufferInput,
    ByteBufferInput,
    FbuError,
    Program,
    SCHEMA_V0,
    SCHEMA_V1,
    SCHEMA_V2,
    SCHEMA_V3,
    ScalarInput,
)
from .widths import ArithmeticWidth, checked_sum_width, range_square_sum_width


MASK64 = (1 << 64) - 1
MAX_U64 = MASK64


@dataclass(frozen=True)
class ReductionShape:
    parity: int
    input_id: int
    source_id: int
    input_kind: str


@dataclass(frozen=True)
class ClfSummaryShape:
    input_id: int
    parse_id: int


@dataclass(frozen=True)
class CheckedSumShape:
    input_id: int
    elements_id: int


def match_even_or_odd_square_sum(program: Program) -> ReductionShape | None:
    if not isinstance(program.input, (ScalarInput, BufferInput)):
        return None
    if isinstance(program.input, ScalarInput) and program.schema != SCHEMA_V0:
        return None
    if isinstance(program.input, BufferInput) and program.schema != SCHEMA_V1:
        return None
    nodes = program.node_map
    total = nodes.get(program.output)
    if total is None or total.op != "sum" or len(total.args) != 1:
        return None
    filtered = nodes.get(total.args[0])
    if filtered is None or filtered.op != "filter" or len(filtered.args) != 2:
        return None
    squared = nodes.get(filtered.args[0])
    parity = nodes.get(filtered.args[1])
    if squared is None or squared.op != "square" or len(squared.args) != 1:
        return None
    if parity is None or parity.op != "parity" or len(parity.args) != 1:
        return None
    source_a = nodes.get(squared.args[0])
    source_b = nodes.get(parity.args[0])
    expected_source = "range" if isinstance(program.input, ScalarInput) else "elements"
    if (
        source_a is None
        or source_a.op != expected_source
        or source_a.id != getattr(source_b, "id", None)
    ):
        return None
    if source_a.args != (program.input.id,):
        return None
    input_kind = "scalar" if isinstance(program.input, ScalarInput) else "buffer"
    return ReductionShape(int(parity.attrs["value"]), program.input.id, source_a.id, input_kind)


def match_clf_summary(program: Program) -> ClfSummaryShape | None:
    if program.schema != SCHEMA_V2 or not isinstance(program.input, ByteBufferInput):
        return None
    nodes = program.node_map
    reduced = nodes.get(program.output)
    if reduced is None or reduced.op != "clf_reduce" or len(reduced.args) != 1:
        return None
    parsed = nodes.get(reduced.args[0])
    if parsed is None or parsed.op != "clf_parse" or parsed.args != (program.input.id,):
        return None
    return ClfSummaryShape(program.input.id, parsed.id)


def match_checked_sum(program: Program) -> CheckedSumShape | None:
    if program.schema != SCHEMA_V3 or not isinstance(program.input, BufferInput):
        return None
    nodes = program.node_map
    reduced = nodes.get(program.output)
    if reduced is None or reduced.op != "checked_sum" or len(reduced.args) != 1:
        return None
    elements = nodes.get(reduced.args[0])
    if elements is None or elements.op != "elements" or elements.args != (program.input.id,):
        return None
    return CheckedSumShape(program.input.id, elements.id)


def interpret(program: Program, input_value: Any) -> int | ClfSummary | CheckedSum:
    """Execute verified semantics directly as a correctness oracle."""

    if isinstance(program.input, ByteBufferInput):
        if match_clf_summary(program) is None:
            raise FbuError("E_INTERPRETER", "interpreter only accepts a verified CLF summary pipeline")
        if not isinstance(input_value, (bytes, bytearray)):
            raise FbuError("E_TYPE", "byte buffer input must be bytes or bytearray")
        if len(input_value) > program.input.maximum_bytes:
            raise FbuError("E_PRECONDITION", "byte buffer length is outside the declared bound")
        return summarize_clf(input_value)

    checked_sum_shape = match_checked_sum(program)
    if checked_sum_shape is not None:
        if (
            isinstance(input_value, (str, bytes, bytearray))
            or not isinstance(input_value, Sequence)
        ):
            raise FbuError("E_TYPE", "buffer input must be a sequence of u64 integers")
        item_count = len(input_value)
        if item_count > program.input.maximum_items:
            raise FbuError("E_PRECONDITION", "buffer length is outside the declared bound")
        total = 0
        overflow = 0
        for index in range(item_count):
            value = input_value[index]
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_U64:
                raise FbuError("E_TYPE", f"buffer item {index} must be a u64 integer")
            next_total = (total + value) & MASK64
            if next_total < total:
                overflow = 1
            total = next_total
        return CheckedSum(total, overflow)

    shape = match_even_or_odd_square_sum(program)
    if shape is None:
        raise FbuError("E_INTERPRETER", "interpreter only accepts a verified square-sum pipeline")
    if isinstance(program.input, ScalarInput):
        if isinstance(input_value, bool) or not isinstance(input_value, int):
            raise FbuError("E_TYPE", "input must be an integer")
        if not program.input.minimum <= input_value <= program.input.maximum:
            raise FbuError("E_PRECONDITION", "input is outside the declared bounds")
        values = range(input_value)
    else:
        if (
            isinstance(input_value, (str, bytes, bytearray))
            or not isinstance(input_value, Sequence)
        ):
            raise FbuError("E_TYPE", "buffer input must be a sequence of u64 integers")
        item_count = len(input_value)
        if item_count > program.input.maximum_items:
            raise FbuError("E_PRECONDITION", "buffer length is outside the declared bound")
        checked_values = []
        for index in range(item_count):
            value = input_value[index]
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_U64:
                raise FbuError("E_TYPE", f"buffer item {index} must be a u64 integer")
            checked_values.append(value)
        values = checked_values
    acc = 0
    for value in values:
        if value & 1 == shape.parity:
            acc = (acc + value * value) & MASK64
    return acc


def closed_form(input_value: int, parity: int) -> int:
    """Reference algebraic lowering for the recognized reduction."""

    if parity == 0:
        if input_value == 0:
            return 0
        q = (input_value - 1) // 2
        return (4 * q * (q + 1) * (2 * q + 1) // 6) & MASK64
    count = input_value // 2
    return (count * (4 * count * count - 1) // 3) & MASK64


def analyze(program: Program, *, specialize: bool = True) -> Dict[str, Any]:
    shape = match_even_or_odd_square_sum(program)
    checked_sum_shape = match_checked_sum(program)
    rule = None
    passes = 1
    complexity = "O(n)"
    if specialize and shape is not None and isinstance(program.input, ScalarInput):
        rule = "range.parity.square.sum.closed_form.v0"
        passes = 0
        complexity = "O(1)"
    elif checked_sum_shape is not None:
        rule = "elements.checked_sum.fused.v0"
    arithmetic_width = _arithmetic_width(program, shape, checked_sum_shape, specialize)
    if isinstance(program.input, ScalarInput):
        input_contract = {
            "kind": "scalar_u64",
            "min": program.input.minimum,
            "max": program.input.maximum,
        }
        abi = "u64(u64)"
    elif isinstance(program.input, BufferInput):
        input_contract = {"kind": "buffer_u64", "max_items": program.input.maximum_items}
        abi = (
            "void(const u64 *, u64, u64 *)"
            if checked_sum_shape is not None
            else "u64(const u64 *, u64)"
        )
    else:
        input_contract = {"kind": "buffer_u8", "max_bytes": program.input.maximum_bytes}
        abi = "void(const u8 *, u64, u64 *)"
    contract = {
        "deterministic": True,
        "effects": [],
        "overflow": "wrap_u64",
        "input": input_contract,
    }
    if isinstance(program.input, ScalarInput):
        contract["input_max"] = program.input.maximum
    elif isinstance(program.input, BufferInput):
        contract["input_max_items"] = program.input.maximum_items
        if checked_sum_shape is not None:
            contract["output"] = "checked_sum_v0"
            contract["output_buffer"] = {
                "alignment_bytes": 8,
                "caller_owned": True,
                "writable_bytes": RESULT_BYTES,
            }
            contract["sum_overflow"] = "sticky_carry"
    else:
        contract["input_max_bytes"] = program.input.maximum_bytes
        contract["output"] = "clf_summary_v0"
        contract["output_buffer"] = {
            "alignment_bytes": 8,
            "caller_owned": True,
            "writable_bytes": SUMMARY_BYTES,
        }
        contract["response_bytes_overflow"] = "sticky_carry"
    static = {
        "heap_bytes": 0,
        "dynamic_allocations": 0,
        "input_passes": passes,
        "time_complexity": complexity,
    }
    if isinstance(program.input, BufferInput):
        static["input_elements_max"] = program.input.maximum_items
        static["external_input_bytes_max"] = program.input.maximum_items * 8
        if checked_sum_shape is not None:
            static["abi_result_write_bytes"] = RESULT_BYTES
            static["output_bytes"] = RESULT_BYTES
    elif isinstance(program.input, ByteBufferInput):
        static["external_input_bytes_max"] = program.input.maximum_bytes
        static["abi_result_write_bytes"] = SUMMARY_BYTES
        static["output_bytes"] = SUMMARY_BYTES
    return {
        "ok": True,
        "program_id": program.program_id,
        "sha256": content_hash(program),
        "node_count": len(program.nodes),
        "static": static,
        "lowering": {
            "backend": "c11-clang-bootstrap",
            "specialization_enabled": specialize,
            "rule": rule,
            "abi": abi,
            "arithmetic_width_bits": arithmetic_width.bits,
            "arithmetic_width_type": arithmetic_width.name,
            "arithmetic_maximum": arithmetic_width.maximum,
        },
        "contract": contract,
    }


def _arithmetic_width(
    program: Program,
    shape: ReductionShape | None,
    checked_sum_shape: CheckedSumShape | None,
    specialize: bool,
) -> ArithmeticWidth:
    """Return the widest exact temporary required by the selected backend."""

    if checked_sum_shape is not None:
        return checked_sum_width(program.input.maximum_items)
    if specialize and shape is not None and isinstance(program.input, ScalarInput):
        return range_square_sum_width(program.input.maximum, shape.parity)
    # Loop lowerings intentionally execute each semantic operation modulo 2^64.
    return ArithmeticWidth(64, MASK64)


def emit_c(program: Program, *, specialize: bool = True, symbol: str = "fbu_kernel") -> str:
    """Lower a verified module to standalone C for Clang or GCC."""

    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", symbol) is None:
        raise FbuError("E_SYMBOL", "symbol must be a C identifier")
    if isinstance(program.input, ByteBufferInput):
        if match_clf_summary(program) is None:
            raise FbuError("E_LOWERING", "backend only accepts the CLF summary shape")
        return emit_clf_c(
            symbol=symbol,
            maximum_bytes=program.input.maximum_bytes,
            module_hash=content_hash(program),
        )
    checked_sum_shape = match_checked_sum(program)
    if checked_sum_shape is not None:
        arithmetic_width = checked_sum_width(program.input.maximum_items)
        return emit_checked_sum_c(
            symbol=symbol,
            maximum_items=program.input.maximum_items,
            module_hash=content_hash(program),
            accumulator_bits=arithmetic_width.bits,
        )
    shape = match_even_or_odd_square_sum(program)
    if shape is None:
        raise FbuError("E_LOWERING", "backend only accepts the square-sum reduction shape")

    if isinstance(program.input, BufferInput):
        return f"""/* Generated by Femtobun 0.3.0. Module sha256: {content_hash(program)} */
#include <stdint.h>

__attribute__((visibility("default"), noinline))
uint64_t {symbol}(const uint64_t *data, uint64_t len) {{
    if (len > UINT64_C({program.input.maximum_items})) __builtin_trap();
    if (len != UINT64_C(0) && data == (const uint64_t *)0) __builtin_trap();
    uint64_t acc = UINT64_C(0);
    for (uint64_t index = UINT64_C(0); index < len; ++index) {{
        uint64_t value = data[index];
        if ((value & UINT64_C(1)) == UINT64_C({shape.parity})) {{
            acc += value * value;
        }}
    }}
    return acc;
}}
"""

    if not isinstance(program.input, ScalarInput):  # pragma: no cover
        raise FbuError("E_INPUT_TYPE", "unsupported program input")
    arithmetic_width = range_square_sum_width(program.input.maximum, shape.parity)
    header = f"""/* Generated by Femtobun 0.3.0. Module sha256: {content_hash(program)} */
#include <stdint.h>

__attribute__((visibility(\"default\"), noinline))
uint64_t {symbol}(uint64_t n) {{
    if (n > UINT64_C({program.input.maximum})) __builtin_trap();
"""
    if specialize and shape.parity == 0:
        body = f"""    if (n == 0) return UINT64_C(0);
    {arithmetic_width.c_type} q = (n - UINT64_C(1)) >> 1;
    {arithmetic_width.c_type} total = UINT64_C(4) * q * (q + 1) * (2 * q + 1) / 6;
    return (uint64_t)total;
}}
"""
    elif specialize and shape.parity == 1:
        body = f"""    {arithmetic_width.c_type} count = n >> 1;
    if (count == 0) return UINT64_C(0);
    {arithmetic_width.c_type} total = count * (4 * count * count - 1) / 3;
    return (uint64_t)total;
}}
"""
    else:
        body = f"""    uint64_t acc = UINT64_C(0);
    for (uint64_t value = 0; value < n; ++value) {{
        if ((value & UINT64_C(1)) == UINT64_C({shape.parity})) {{
            acc += value * value;
        }}
    }}
    return acc;
}}
"""
    return header + body
