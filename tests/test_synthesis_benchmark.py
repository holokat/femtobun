from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from bench.synthesis.evaluate import evaluate
from bench.synthesis.run import _sanitize
from bench.synthesis.tasks import SOURCE_RESPONSE_SCHEMA, TASKS, prompt_for


GOOD_C = r"""#include <stdint.h>
#define MAX_ITEMS UINT64_C(1048576)
uint64_t candidate_max_items(void) { return MAX_ITEMS; }
int candidate_checked_sum(const uint64_t *data, uint64_t len, uint64_t *out) {
    if (len > MAX_ITEMS) return -1;
    if (out == 0 || (len != 0 && data == 0)) return -2;
    uint64_t sum = 0, overflow = 0;
    for (uint64_t i = 0; i < len; ++i) {
        uint64_t next = sum + data[i];
        overflow |= next < sum;
        sum = next;
    }
    out[0] = sum;
    out[1] = overflow;
    return 0;
}
"""

GOOD_RUST = r"""pub const MAX_ITEMS: usize = 1_048_576;
pub fn candidate_checked_sum(values: &[u64]) -> Option<(u64, bool)> {
    if values.len() > MAX_ITEMS { return None; }
    let mut sum = 0u64;
    let mut overflow = false;
    for &value in values {
        let (next, carried) = sum.overflowing_add(value);
        sum = next;
        overflow |= carried;
    }
    Some((sum, overflow))
}
"""


class SynthesisBenchmarkTests(unittest.TestCase):
    def test_public_evidence_sanitizes_nested_private_paths(self):
        value = {"error": "/private/project/work/file.c", "nested": ["/private/project"]}
        self.assertEqual(
            {"error": "$PROJECT/work/file.c", "nested": ["$PROJECT"]},
            _sanitize(value, {"/private/project": "$PROJECT"}),
        )

    def test_response_schema_is_exact_source_text(self):
        self.assertEqual(["source"], SOURCE_RESPONSE_SCHEMA["required"])
        self.assertFalse(SOURCE_RESPONSE_SCHEMA["additionalProperties"])

    def test_prompts_start_from_requirements_not_existing_source(self):
        for language in ("femtobun", "c", "rust"):
            system, user = prompt_for(TASKS["folder-total"], language)
            self.assertIn("complete program", system)
            self.assertIn("1,048,576", user)
            self.assertNotIn("candidate.c", user)
            self.assertNotIn("before", user)
        _, c_prompt = prompt_for(TASKS["folder-total"], "c")
        self.assertIn("Check the limit first", c_prompt)

    def test_known_good_programs_pass_hidden_native_checks(self):
        cases = {
            "femtobun": "checked_sum 1048576",
            "c": GOOD_C,
            "rust": GOOD_RUST,
        }
        with tempfile.TemporaryDirectory(prefix="fbu-synthesis-") as temporary:
            for language, source in cases.items():
                with self.subTest(language=language):
                    result = evaluate(
                        "folder-total",
                        language,
                        {"source": source},
                        Path(temporary) / language,
                    )
                    self.assertTrue(result["success"])

    def test_femtobun_source_expands_without_agent_written_boilerplate(self):
        with tempfile.TemporaryDirectory(prefix="fbu-synthesis-fbu-") as temporary:
            result = evaluate(
                "folder-total",
                "femtobun",
                {"source": "checked_sum 1048576"},
                Path(temporary),
            )
        self.assertEqual(19, result["source_bytes"])
        self.assertGreater(result["expanded_graph_bytes"], 300)
        self.assertGreater(result["generated_c_bytes"], 1000)
        self.assertEqual(0, result["heap_bytes"])


if __name__ == "__main__":
    unittest.main()
