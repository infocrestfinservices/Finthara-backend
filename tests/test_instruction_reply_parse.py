"""The Excel side of a regeneration instruction must survive a broken AI reply.

A request full of quoted phrases ("revenue rises from ...") was echoed into the reply's
note with the quotes unescaped; the reply stopped being valid JSON and the cell changes
were lost with it ("the instruction could not be applied to the workbook"). No AI is
called here: the replies are written out by hand.

Run: venv/Scripts/python.exe -m unittest tests.test_instruction_reply_parse
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import services.template_model_service as tms  # noqa: E402

UTIL1 = "Assumptions!C18"     # capacity utilisation, Year 1 (percent)
UTIL2 = "Assumptions!D18"
TAX = "Assumptions!C14"
KEYS = [UTIL1, UTIL2, TAX]


class ParseReplyTests(unittest.TestCase):
    def test_valid_json(self):
        ch, note = tms._parse_instruction_reply(
            '{"changes": {"Assumptions!C18": 0.6}, "not_applied": "title is text"}', KEYS)
        self.assertEqual(ch, {UTIL1: 0.6})
        self.assertEqual(note, "title is text")

    def test_unescaped_quotes_in_note_keep_the_changes(self):
        raw = ('{"changes": {"Assumptions!C18": 0.6, "Assumptions!D18": 0.65}, '
               '"not_applied": "Wording like "revenue rises" and "needs reconciliation" '
               'is report text."}')
        ch, note = tms._parse_instruction_reply(raw, KEYS)
        self.assertEqual(ch, {UTIL1: 0.6, UTIL2: 0.65})
        self.assertIn("revenue rises", note)

    def test_fenced_reply_with_broken_note(self):
        raw = ('Here you go:\n```json\n{"changes": {"Assumptions!C14": 0.3}, '
               '"not_applied": "the "title" is text"}\n```')
        ch, _ = tms._parse_instruction_reply(raw, KEYS)
        self.assertEqual(ch, {TAX: 0.3})

    def test_note_first_then_changes(self):
        raw = ('{"not_applied": "the "title" is text", '
               '"changes": {"Assumptions!C18": 0.6}}')
        ch, note = tms._parse_instruction_reply(raw, KEYS)
        self.assertEqual(ch, {UTIL1: 0.6})
        self.assertNotIn('"changes"', note)

    def test_broken_changes_object_is_read_cell_by_cell(self):
        raw = '{"changes": {"Assumptions!C18": 0.6, "Assumptions!C14": 0.3,, }, "not_applied": ""'
        ch, _ = tms._parse_instruction_reply(raw, KEYS)
        self.assertEqual(ch, {UTIL1: 0.6, TAX: 0.3})

    def test_nothing_to_change(self):
        ch, note = tms._parse_instruction_reply(
            '{"changes": {}, "not_applied": "only wording"}', KEYS)
        self.assertEqual(ch, {})
        self.assertEqual(note, "only wording")

    def test_unusable_reply_raises(self):
        for raw in ("", "   ", "Sorry, I cannot help with that."):
            with self.assertRaises(ValueError):
                tms._parse_instruction_reply(raw, KEYS)


class ApplyInstructionsTests(unittest.TestCase):
    """End to end through apply_instructions_to_inputs, with the real Bank Loan schema."""

    def run_with(self, reply, answers):
        with mock.patch.object(tms, "invoke_llm", lambda *a, **k: reply):
            return tms.apply_instructions_to_inputs(
                {"title": "T", "currency": "INR"}, "bank_loan", "bank_loan_cma",
                answers, 'Year 1 "utilisation" is 100%, make it 60%')

    def test_broken_reply_still_changes_the_workbook(self):
        reply = ('{"changes": {"Assumptions!C18": 0.6}, '
                 '"not_applied": "the "title" is report text"}')
        changes, note = self.run_with(reply, {UTIL1: 1.0})
        self.assertEqual(changes, {UTIL1: 0.6})
        self.assertIn("title", note)

    def test_percent_written_as_whole_number_is_read_as_percent(self):
        changes, _ = self.run_with('{"changes": {"Assumptions!C18": 60, '
                                   '"Assumptions!D18": "65%"}, "not_applied": ""}',
                                   {UTIL1: 1.0, UTIL2: 0.55})
        self.assertAlmostEqual(changes[UTIL1], 0.6)
        self.assertAlmostEqual(changes[UTIL2], 0.65)

    def test_unchanged_value_is_not_a_change(self):
        changes, _ = self.run_with('{"changes": {"Assumptions!C18": 1.0}}', {UTIL1: 1.0})
        self.assertEqual(changes, {})


if __name__ == "__main__":
    unittest.main()
