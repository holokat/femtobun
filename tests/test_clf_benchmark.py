from __future__ import annotations

import json
import random
import unittest
from pathlib import Path

from bench.clf.oracle import summarize_bytes
from bench.clf.run import fixture_cases, replace_private_paths
from femtobun.lower import interpret
from femtobun.model import program_from_dict


ROOT = Path(__file__).resolve().parents[1]


def clf_program():
    return program_from_dict(
        json.loads((ROOT / "examples" / "clf_summary.json").read_text(encoding="utf-8"))
    )


class ClfBenchmarkTests(unittest.TestCase):
    def test_all_benchmark_fixtures_match_the_language_interpreter(self):
        program = clf_program()
        for name, payload in fixture_cases().items():
            with self.subTest(name=name):
                self.assertEqual(
                    summarize_bytes(payload),
                    list(interpret(program, payload).to_values()),
                )

    def test_deterministic_byte_fuzz_matches_independent_oracle(self):
        program = clf_program()
        generator = random.Random(0xC1F2026)
        for case in range(1000):
            payload = generator.randbytes(generator.randrange(0, 257))
            with self.subTest(case=case, length=len(payload)):
                self.assertEqual(
                    summarize_bytes(payload),
                    list(interpret(program, payload).to_values()),
                )

    def test_custom_dataset_paths_are_replaced_recursively(self):
        value = {
            "raw": "/Volumes/private/logs/NASA.raw",
            "command": ["tool", "/Volumes/private/logs/NASA.raw"],
        }
        self.assertEqual(
            {"raw": "$RAW_DATA", "command": ["tool", "$RAW_DATA"]},
            replace_private_paths(
                value,
                (("/Volumes/private/logs/NASA.raw", "$RAW_DATA"),),
            ),
        )


if __name__ == "__main__":
    unittest.main()
