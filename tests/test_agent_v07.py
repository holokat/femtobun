from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from femtobun.cli import main as cli_main
from femtobun.codec import decode, encode
from femtobun.intent import compile_intent, intent_for_program, parse_intent
from femtobun.lower import analyze, interpret
from femtobun.model import FbuError


ROOT = Path(__file__).resolve().parents[1]


class AgentV07Tests(unittest.TestCase):
    def test_checked_sum_intent_is_the_existing_canonical_program(self):
        source = (ROOT / "examples" / "checked_sum.fbi").read_text(encoding="ascii")
        generated = encode(compile_intent(source))
        self.assertEqual((ROOT / "examples" / "checked_sum.fbu").read_bytes(), generated)
        result = interpret(decode(generated), [2**64 - 1, 2])
        self.assertEqual({"wrapping_sum": 1, "overflow": 1}, result.to_dict())

    def test_clf_intent_is_the_existing_canonical_program(self):
        source = (ROOT / "examples" / "clf_summary.fbi").read_text(encoding="ascii")
        generated = encode(compile_intent(source))
        self.assertEqual((ROOT / "examples" / "clf_summary.fbu").read_bytes(), generated)

    def test_range_pipeline_intent_is_the_existing_canonical_program(self):
        source = (ROOT / "examples" / "sum_even_squares.fbi").read_text(encoding="ascii")
        generated = encode(compile_intent(source))
        self.assertEqual((ROOT / "examples" / "sum_even_squares.fbu").read_bytes(), generated)
        self.assertEqual(120, interpret(decode(generated), 10))

    def test_buffer_pipeline_intent_is_the_existing_canonical_program(self):
        source = (ROOT / "examples" / "sum_even_buffer_squares.fbi").read_text(
            encoding="ascii"
        )
        generated = encode(compile_intent(source))
        self.assertEqual(
            (ROOT / "examples" / "sum_even_buffer_squares.fbu").read_bytes(),
            generated,
        )
        self.assertEqual(20, interpret(decode(generated), [1, 2, 3, 4]))

    def test_odd_pipeline_is_inferred_and_fully_checked(self):
        program = compile_intent("sum_squares range odd 1000")
        self.assertEqual(165, interpret(program, 10))
        self.assertEqual("range.parity.square.sum.closed_form.v0", analyze(program)["lowering"]["rule"])
        self.assertEqual("sum_squares range odd 1000", intent_for_program(program).render())

    def test_intent_source_is_small_but_expands_to_a_complete_graph(self):
        source = "checked_sum 1048576"
        program = compile_intent(source)
        self.assertEqual(19, len(source.encode("ascii")))
        self.assertEqual(2, len(program.nodes))
        self.assertEqual([], program.to_dict()["contract"]["effects"])
        self.assertEqual(0, analyze(program)["static"]["heap_bytes"])

    def test_one_conventional_terminator_normalizes_to_canonical_source(self):
        intent = parse_intent("checked_sum 1048576;")
        self.assertEqual("checked_sum 1048576", intent.render())
        self.assertEqual(compile_intent("checked_sum 1048576"), compile_intent("checked_sum 1048576;"))

    def test_intent_has_no_implicit_semantic_defaults(self):
        invalid = (
            "checked_sum",
            "sum_squares odd 1000",
            "sum_squares range 1000",
            "sum_squares range odd",
        )
        for source in invalid:
            with self.subTest(source=source), self.assertRaises(FbuError) as captured:
                parse_intent(source)
            self.assertEqual("E_INTENT_SYNTAX", captured.exception.code)

    def test_intent_rejects_noncanonical_or_out_of_domain_values(self):
        cases = (
            ("checked_sum 01", "E_INTENT_SYNTAX"),
            ("checked_sum +1", "E_INTENT_SYNTAX"),
            ("checked_sum 16777217", "E_INTENT_BOUND"),
            ("clf_summary 536870913", "E_INTENT_BOUND"),
            ("sum_squares range both 10", "E_INTENT_PARITY"),
            ("sum_squares stream odd 10", "E_INTENT_SOURCE"),
            ("unknown 10", "E_INTENT_PRIMITIVE"),
            ("checked_sum 1\nchecked_sum 2", "E_INTENT_SYNTAX"),
            ("checked_sum 1;;", "E_INTENT_SYNTAX"),
        )
        for source, code in cases:
            with self.subTest(source=source), self.assertRaises(FbuError) as captured:
                parse_intent(source)
            self.assertEqual(code, captured.exception.code)

    def test_only_exact_compiler_expansions_render_as_intent(self):
        original = decode((ROOT / "examples" / "checked_sum.fbu").read_bytes())
        altered = original.__class__(
            "custom_name",
            original.input,
            original.nodes,
            original.output,
            original.schema,
        )
        altered.verify()
        with self.assertRaises(FbuError) as captured:
            intent_for_program(altered)
        self.assertEqual("E_INTENT_NOT_REPRESENTABLE", captured.exception.code)

    def test_cli_build_and_source_round_trip(self):
        with tempfile.TemporaryDirectory(prefix="fbu-v07-intent-") as temporary:
            module = Path(temporary) / "program.fbu"
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                status = cli_main(
                    [
                        "build",
                        str(ROOT / "examples" / "checked_sum.fbi"),
                        str(module),
                    ]
                )
            self.assertEqual(0, status)
            result = json.loads(stdout.getvalue())
            self.assertEqual(20, result["source_bytes"])
            self.assertEqual((ROOT / "examples" / "checked_sum.fbu").read_bytes(), module.read_bytes())

            rendered = io.StringIO()
            with contextlib.redirect_stdout(rendered):
                status = cli_main(["source", str(module)])
            self.assertEqual(0, status)
            self.assertEqual("checked_sum 4194304\n", rendered.getvalue())


if __name__ == "__main__":
    unittest.main()
