"""Independent Python oracle for the runtime-buffer benchmark driver."""

from __future__ import annotations

from typing import Dict


MASK64 = (1 << 64) - 1
VIEW_COUNT = 16
GOLDEN_GAMMA = 0x9E3779B97F4A7C15


def _rotate_left_17(value: int) -> int:
    return ((value << 17) | (value >> 47)) & MASK64


def _splitmix64(state: int) -> tuple[int, int]:
    state = (state + GOLDEN_GAMMA) & MASK64
    value = state
    value = ((value ^ (value >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
    value = ((value ^ (value >> 27)) * 0x94D049BB133111EB) & MASK64
    return state, (value ^ (value >> 31)) & MASK64


def _contribution(value: int) -> int:
    return value * value & MASK64 if value & 1 == 0 else 0


def reference_payload(length: int, reps: int, seed: int) -> Dict[str, int]:
    """Reproduce every non-timing field emitted by the shared C driver.

    The implementation follows the workload specification independently. It
    stores only the contributions needed to derive the 16 overlapping views,
    rather than materializing the full benchmark buffer in Python.
    """

    if length < 0 or reps <= 0 or not 0 <= seed <= MASK64:
        raise ValueError("length and seed must be nonnegative u64 values; reps must be positive")

    state = seed
    digest = 0x243F6A8885A308D3
    result = 0
    even_count = 0
    edge_contributions: Dict[int, int] = {}
    for index in range(length + VIEW_COUNT - 1):
        state, value = _splitmix64(state)
        digest = (_rotate_left_17(digest ^ value) + GOLDEN_GAMMA) & MASK64
        contribution = _contribution(value)
        if index < length:
            result = (result + contribution) & MASK64
            even_count += int(value & 1 == 0)
        if index < VIEW_COUNT - 1 or index >= length:
            edge_contributions[index] = contribution

    expected = [result]
    for view in range(1, VIEW_COUNT):
        expected.append(
            (
                expected[-1]
                - edge_contributions[view - 1]
                + edge_contributions[length + view - 1]
            )
            & MASK64
        )

    checksum = 0x6A09E667F3BCC909 ^ expected[0]
    for rep in range(reps):
        checksum = (
            _rotate_left_17(checksum ^ expected[rep & (VIEW_COUNT - 1)])
            + GOLDEN_GAMMA
        ) & MASK64

    return {
        "len": length,
        "reps": reps,
        "seed": seed,
        "input_digest": digest,
        "even_count": even_count,
        "kernel_result": expected[0],
        "checksum": checksum,
    }
