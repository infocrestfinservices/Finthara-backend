"""Regeneration instructions must reach the workbook in full (Sugar Sachet, 10 Dec 2026).

The client's instruction set the unit name and zeroed the by-product / job-work rows; the
version recorded the changes, but the deterministic guard chain then rewrote the name from
the project title and re-seeded the streams, so the downloaded workbook did not carry
them. Year 5 was capped at 90% with Year 4 left at 93.3%, so production fell in Year 5.

No AI, no database, no LibreOffice.
Run: venv/Scripts/python.exe -m unittest tests.test_instruction_pins
"""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from routers import generation_router as g  # noqa: E402
from tests.test_capacity_reconcile import verma_answers, A  # noqa: E402

STREAMS = [A + c + r for r in ("66", "67", "68", "69") for c in "CD"]
TEMPLATE = {"id": "bank_loan_cma"}


def project(**over):
    p = dict(industry="Food Processing", sub_industry="", loan_amount=15600000.0,
             own_contribution=4300000.0, project_cost=10900000.0,
             title="Sugar Sachet Packaging Manufacturing Project – Indore",
             project_description="Sugar sachet packaging unit in Indore.")
    p.update(over)
    return SimpleNamespace(**p)


def zero_streams(a):
    for c in STREAMS:
        a[c] = 0
    return a


class ChainKeepsInstructionCellsTests(unittest.TestCase):

    def test_without_pins_the_guards_rewrite_them(self):
        # The behaviour that lost the instruction: name back to the title, streams re-seeded.
        a = zero_streams(verma_answers(**{A + "C5": "Captcha"}))
        out = g._reconcile_all(a, project(), TEMPLATE)
        self.assertNotEqual(out[A + "C5"], "Captcha")
        self.assertTrue(any(out[c] for c in STREAMS))

    def test_pinned_cells_survive_the_whole_chain(self):
        a = zero_streams(verma_answers(**{A + "C5": "Captcha"}))
        a[g._PINNED_KEY] = {A + "C5": "Captcha", **{c: 0 for c in STREAMS}}
        out = g._reconcile_all(a, project(), TEMPLATE)
        self.assertEqual(out[A + "C5"], "Captcha")
        for c in STREAMS:
            self.assertEqual(out[c], 0, c)

    def test_later_guards_work_around_the_pinned_figures(self):
        # The pins are restored after EACH guard, so the cost-of-project tie-out is sized on
        # the client's (zero) streams: the project still ties to loan + equity.
        from services import financing_reconciler as fr
        a = zero_streams(verma_answers())
        a[g._PINNED_KEY] = {c: 0 for c in STREAMS}
        out = g._reconcile_all(a, project(), TEMPLATE)
        fixed = sum(out[A + c] for c in ("C42", "C43", "C45", "C47"))
        self.assertAlmostEqual(fixed + out[A + "C79"] + fr.estimate_wc_margin(out),
                               10900000, delta=2)

    def test_pins_equal_to_the_chain_result_change_nothing(self):
        plain = g._reconcile_all(verma_answers(), project(), TEMPLATE)
        a = verma_answers()
        a[g._PINNED_KEY] = {A + "C8": plain[A + "C8"], A + "C18": plain[A + "C18"]}
        pinned = g._reconcile_all(a, project(), TEMPLATE)
        pinned.pop(g._PINNED_KEY)
        self.assertEqual(pinned, plain)

    def test_no_pins_is_the_old_chain(self):
        a = verma_answers()
        b = dict(a)
        b[g._PINNED_KEY] = {}
        out_b = g._reconcile_all(b, project(), TEMPLATE)
        out_b.pop(g._PINNED_KEY)
        self.assertEqual(g._reconcile_all(a, project(), TEMPLATE), out_b)

    def test_pins_ignore_non_cell_keys(self):
        self.assertEqual(g._pinned_cells({g._PINNED_KEY: {"x": 1, A + "C5": "N"}}),
                         {A + "C5": "N"})
        self.assertEqual(g._pinned_cells({g._PINNED_KEY: "junk"}), {})
        self.assertEqual(g._pinned_cells(None), {})


class UtilisationTests(unittest.TestCase):
    SUGAR = {A + "C18": 0.733333, A + "D18": 0.8, A + "E18": 0.866667,
             A + "F18": 0.933333, A + "G18": 1}

    def test_capping_year_5_caps_year_4(self):
        audit = {"notes": []}
        out = g._no_falling_utilisation(self.SUGAR, {A + "G18": 0.9}, audit)
        self.assertEqual(out[A + "G18"], 0.9)
        self.assertEqual(out[A + "F18"], 0.9)
        for c in ("C18", "D18", "E18"):
            self.assertNotIn(A + c, out)
        self.assertIn("Year 4", audit["notes"][0])

    def test_untouched_utilisation_is_left_alone(self):
        audit = {"notes": []}
        falling = {**self.SUGAR, A + "G18": 0.5}       # the project's own figures
        out = g._no_falling_utilisation(falling, {A + "C25": 68}, audit)
        self.assertEqual(out, {A + "C25": 68})
        self.assertEqual(audit["notes"], [])

    def test_rising_ramp_is_kept(self):
        audit = {"notes": []}
        out = g._no_falling_utilisation(self.SUGAR, {A + "G18": 0.95}, audit)
        self.assertEqual(out, {A + "G18": 0.95})
        self.assertEqual(audit["notes"], [])


class ApplyInstructionTests(unittest.TestCase):

    def run_apply(self, answers, changes, typed=None):
        req = SimpleNamespace(instructions="Name Captcha. Other income 0. Year-5 max 90%.",
                              purpose_answers=typed or {})
        audit = {"notes": [], "changed_cells": {}, "ai_calls": []}
        with mock.patch("services.template_model_service.apply_instructions_to_inputs",
                        return_value=(changes, "", [])):
            out = g._apply_excel_instruction(SimpleNamespace(id=1, title="T"), answers, req,
                                             "bank_loan", TEMPLATE, audit,
                                             lambda n: None, lambda p, s: None)
        return out, audit

    def test_changes_are_pinned_and_audited(self):
        with mock.patch.object(g, "_project_dict", return_value={}):
            out, audit = self.run_apply(dict(UtilisationTests.SUGAR),
                                        {A + "C5": "Captcha", A + "C66": 0,
                                         A + "G18": 0.9})
        pins = out[g._PINNED_KEY]
        self.assertEqual(pins[A + "C5"], "Captcha")
        self.assertEqual(pins[A + "C66"], 0)
        self.assertEqual(pins[A + "F18"], 0.9)          # carried down from Year 5
        self.assertEqual(audit["changed_cells"][A + "F18"]["by"], "instruction")

    def test_earlier_pins_are_kept_and_typed_figures_win(self):
        start = dict(UtilisationTests.SUGAR)
        start[g._PINNED_KEY] = {A + "C5": "Captcha"}
        with mock.patch.object(g, "_project_dict", return_value={}):
            out, audit = self.run_apply(start, {A + "C25": 68, A + "C23": 1},
                                        typed={A + "C23": 160})
        self.assertEqual(out[g._PINNED_KEY], {A + "C5": "Captcha", A + "C25": 68})
        self.assertNotIn(A + "C23", audit["changed_cells"])


    def test_restated_figure_is_pinned_but_not_listed_as_a_change(self):
        # Version 3: "my loan is Rs 40 L" when C8 already was 40 L. It was dropped as "no
        # change", left unpinned, and the financing guard then cut it to Rs 34.75 L.
        start = {**UtilisationTests.SUGAR, A + "C8": 4000000}
        with mock.patch.object(g, "_project_dict", return_value={}):
            out, audit = self.run_apply(start, {A + "C8": 4000000})
        self.assertEqual(out[g._PINNED_KEY][A + "C8"], 4000000)
        self.assertNotIn(A + "C8", audit["changed_cells"])

    def test_pinned_utilisation_is_checked_on_a_later_run(self):
        # Year 5 pinned at 90% by an earlier instruction; this run says nothing about it.
        start = {**UtilisationTests.SUGAR, A + "G18": 0.9}
        start[g._PINNED_KEY] = {A + "G18": 0.9}
        with mock.patch.object(g, "_project_dict", return_value={}):
            out, _ = self.run_apply(start, {A + "C25": 68})
        self.assertEqual(out[A + "F18"], 0.9)
        self.assertEqual(out[g._PINNED_KEY][A + "F18"], 0.9)

    def test_restated_figure_survives_the_financing_guard(self):
        # Loan 40 L + equity 20 L against a project record of 54.75 L: the guard would
        # cut the term loan to 34.75 L; the client's stated 40 L is held.
        a = verma_answers(**{A + "C8": 4000000, A + "C9": 2000000})
        a[g._PINNED_KEY] = {A + "C8": 4000000}
        out = g._reconcile_all(a, project(loan_amount=4000000.0, own_contribution=2000000.0,
                                          project_cost=5475000.0), TEMPLATE)
        self.assertEqual(out[A + "C8"], 4000000)


class WordAskTests(unittest.TestCase):

    def test_detects_a_word_request(self):
        for t in ("The Word report and Excel must show the same numbers",
                  "fix the narrative", "change the PDF cover"):
            self.assertTrue(g._WORD_ASK.search(t), t)

    def test_ignores_plain_excel_requests(self):
        for t in ("raise the price by 10%", "Year-5 utilisation must not exceed 90%",
                  "use these words exactly"):
            self.assertFalse(g._WORD_ASK.search(t), t)


class PromptTests(unittest.TestCase):

    def test_prompt_asks_for_every_point(self):
        from services.template_model_service import _instruction_prompt
        p = _instruction_prompt({"title": "T"}, [], {}, "INR", "do it")
        for rule in ("EVERY point", "all five years", "the volume AND the price",
                     "amount / 12"):
            self.assertIn(rule, p)


if __name__ == "__main__":
    unittest.main()
