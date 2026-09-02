from __future__ import annotations

import unittest

from bench.buffer.oracle import reference_payload


MASK64 = (1 << 64) - 1
GOLDEN_GAMMA = 0x9E3779B97F4A7C15


def direct_reference(length: int, reps: int, seed: int):
    values = []
    state = seed
    digest = 0x243F6A8885A308D3
    for _ in range(length + 15):
        state = (state + GOLDEN_GAMMA) & MASK64
        value = state
        value = ((value ^ (value >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        value = ((value ^ (value >> 27)) * 0x94D049BB133111EB) & MASK64
        value = (value ^ (value >> 31)) & MASK64
        values.append(value)
        digest = (
            (((digest ^ value) << 17) | ((digest ^ value) >> 47))
            + GOLDEN_GAMMA
        ) & MASK64

    view_results = []
    for offset in range(16):
        total = 0
        for value in values[offset : offset + length]:
            if value & 1 == 0:
                total = (total + value * value) & MASK64
        view_results.append(total)

    checksum = 0x6A09E667F3BCC909 ^ view_results[0]
    for rep in range(reps):
        mixed = checksum ^ view_results[rep & 15]
        checksum = (((mixed << 17) | (mixed >> 47)) + GOLDEN_GAMMA) & MASK64

    return {
        "len": length,
        "reps": reps,
        "seed": seed,
        "input_digest": digest,
        "even_count": sum(value & 1 == 0 for value in values[:length]),
        "kernel_result": view_results[0],
        "checksum": checksum,
    }


class BufferBenchmarkOracleTests(unittest.TestCase):
    def test_streaming_oracle_matches_direct_definition(self):
        for length in (0, 1, 2, 15, 16, 17, 33):
            for seed in (0, 0xF00DBA5E, MASK64):
                with self.subTest(length=length, seed=seed):
                    self.assertEqual(
                        direct_reference(length, 37, seed),
                        reference_payload(length, 37, seed),
                    )

    def test_oracle_rejects_invalid_arguments(self):
        for arguments in ((-1, 1, 0), (0, 0, 0), (0, 1, -1), (0, 1, MASK64 + 1)):
            with self.subTest(arguments=arguments):
                with self.assertRaises(ValueError):
                    reference_payload(*arguments)


if __name__ == "__main__":
    unittest.main()
