from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from bench.agent.cloudflare import _json_content
from bench.agent.evaluate import apply_edits, evaluate
from bench.agent.tasks import TASKS, prompt_for
from femtobun.codec import content_hash, decode


ROOT = Path(__file__).resolve().parents[1]


class AgentBenchmarkTests(unittest.TestCase):
    def test_every_language_prompt_is_bounded_and_self_contained(self):
        for task in TASKS.values():
            for language in ("femtobun", "femtobun-capsule", "c", "rust"):
                system, user = prompt_for(task, language)
                self.assertLess(len(system) + len(user), 12_000)
                if language == "femtobun-capsule":
                    self.assertLess(len(system) + len(user), 160)
                    self.assertIn(task.capsule_request, user)
                else:
                    self.assertIn(task.task_id, user)
                    self.assertIn(language, user)

    def test_exact_edits_reject_ambiguous_old_text(self):
        with self.assertRaises(ValueError):
            apply_edits("same same", {"edits": [{"old": "same", "new": "new"}]})

    def test_gateway_json_parser_accepts_objects_and_fenced_json(self):
        expected = {"ready": True}
        self.assertEqual(expected, _json_content(expected))
        self.assertEqual(expected, _json_content('```json\n{"ready":true}\n```'))

    def test_reference_text_edits_pass_hidden_checks(self):
        cases = {
            ("odd-squares", "c"): {"edits": [{"old": "== UINT64_C(0)", "new": "== UINT64_C(1)"}]},
            ("odd-squares", "rust"): {"edits": [{"old": "value & 1 == 0", "new": "value & 1 == 1"}]},
            ("lower-batch-limit", "c"): {"edits": [{"old": "UINT64_C(4194304)", "new": "UINT64_C(1048576)"}]},
            ("lower-batch-limit", "rust"): {"edits": [{"old": "4_194_304", "new": "1_048_576"}]},
        }
        with tempfile.TemporaryDirectory(prefix="fbu-agent-benchmark-") as temporary:
            for (task_id, language), response in cases.items():
                with self.subTest(task=task_id, language=language):
                    result = evaluate(task_id, language, response, Path(temporary) / task_id / language)
                    self.assertTrue(result["success"])

    def test_reference_femtobun_patches_pass_hidden_checks(self):
        programs = {
            task_id: decode((ROOT / task.module).read_bytes())
            for task_id, task in TASKS.items()
        }
        cases = {
            "odd-squares": {
                "schema": "femtobun.patch/1",
                "base_sha256": content_hash(programs["odd-squares"]),
                "ops": [
                    {"op": "set_attr", "node": 20, "key": "value", "expect": 0, "value": 1}
                ],
                "envelope": {"interface_unchanged": True, "touch_nodes": [20]},
                "assert": {"changed_nodes": [20], "interface_changed": False},
            },
            "lower-batch-limit": {
                "schema": "femtobun.patch/1",
                "base_sha256": content_hash(programs["lower-batch-limit"]),
                "ops": [
                    {
                        "op": "set_input_bound",
                        "field": "max_items",
                        "expect": 4_194_304,
                        "value": 1_048_576,
                    }
                ],
                "envelope": {"interface_unchanged": False, "touch_nodes": [1]},
                "assert": {"changed_nodes": [1], "interface_changed": True},
            },
        }
        with tempfile.TemporaryDirectory(prefix="fbu-agent-benchmark-") as temporary:
            for task_id, patch in cases.items():
                with self.subTest(task=task_id):
                    result = evaluate(
                        task_id,
                        "femtobun",
                        {"patch": patch},
                        Path(temporary) / task_id,
                    )
                    self.assertTrue(result["success"])

    def test_reference_capsule_responses_pass_hidden_checks(self):
        cases = {"odd-squares": {"v": 1}, "lower-batch-limit": {"v": 1_048_576}}
        with tempfile.TemporaryDirectory(prefix="fbu-agent-capsule-") as temporary:
            for task_id, response in cases.items():
                with self.subTest(task=task_id):
                    result = evaluate(
                        task_id,
                        "femtobun-capsule",
                        response,
                        Path(temporary) / task_id,
                    )
                    self.assertTrue(result["success"])
                    self.assertLessEqual(result["response_bytes"], 13)
                    self.assertGreater(result["expanded_patch_bytes"], 400)


if __name__ == "__main__":
    unittest.main()
