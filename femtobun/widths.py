"""Bound-derived arithmetic widths for native lowerings.

The IR's observable arithmetic remains wrapping ``u64``.  These helpers only
choose a wide-enough *temporary* type when a lowering needs an exact
intermediate before its final wrapping conversion.
"""

from __future__ import annotations

from dataclasses import dataclass


MAX_U64 = (1 << 64) - 1
MAX_U128 = (1 << 128) - 1


@dataclass(frozen=True)
class ArithmeticWidth:
    """A native unsigned temporary selected from a proven upper bound."""

    bits: int
    maximum: int

    @property
    def c_type(self) -> str:
        return "uint64_t" if self.bits == 64 else "__uint128_t"

    @property
    def name(self) -> str:
        return f"u{self.bits}"


def select_unsigned_width(maximum: int) -> ArithmeticWidth:
    """Select the smallest supported unsigned C type that contains maximum."""

    if isinstance(maximum, bool) or not isinstance(maximum, int) or maximum < 0:
        raise ValueError("arithmetic maximum must be a non-negative integer")
    if maximum <= MAX_U64:
        return ArithmeticWidth(64, maximum)
    if maximum <= MAX_U128:
        return ArithmeticWidth(128, maximum)
    raise ValueError("arithmetic maximum exceeds the supported u128 backend")


def checked_sum_width(maximum_items: int) -> ArithmeticWidth:
    """Exact upper bound for summing at most maximum_items u64 values."""

    if isinstance(maximum_items, bool) or not isinstance(maximum_items, int) or maximum_items < 0:
        raise ValueError("maximum_items must be a non-negative integer")
    return select_unsigned_width(maximum_items * MAX_U64)


def range_square_sum_width(maximum: int, parity: int) -> ArithmeticWidth:
    """Width for the numerator in the recognized closed-form square sum.

    ``maximum`` is the exclusive upper input bound.  Dividing after this
    numerator is exact, so selecting from the numerator also protects every
    multiplication emitted by the closed-form lowering.
    """

    if isinstance(maximum, bool) or not isinstance(maximum, int) or maximum < 0:
        raise ValueError("maximum must be a non-negative integer")
    if parity not in (0, 1):
        raise ValueError("parity must be 0 or 1")
    if parity == 0:
        q = (maximum - 1) // 2 if maximum else 0
        numerator = 4 * q * (q + 1) * (2 * q + 1)
    else:
        count = maximum // 2
        numerator = count * (4 * count * count - 1) if count else 0
    return select_unsigned_width(numerator)
