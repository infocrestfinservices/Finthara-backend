"""#4 (Verma Masala, 9 Dec 2026): the client's own figures must reach the cell-fill AI.

The intake chat kept only a few summary keys, so RM 65% of sales, 20 workers x 15,000,
rent, 10% / 72 months, holding days and "partners" never reached the model that fills
the workbook; it guessed them, and its viability rules then told it to raise margins.
The frontend now sends the chat as purpose_answers["client_brief"]. No AI is called.

Run: venv/Scripts/python.exe -m unittest tests.test_client_brief_prompt
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import services.template_model_service as tms  # noqa: E402

BRIEF = ("Q: What are the projected Year-1 operating expenses?\n"
         "A: Raw spices (65% of sales) 3.12 Cr; Direct wages (20 workers x 15,000 x 12) 36 lakh; "
         "Factory rent (50,000 x 12) 6 lakh")


def project(brief=BRIEF):
    pa = {"loan_amount": 15600000, "Assumptions!C8": 1}
    if brief is not None:
        pa["client_brief"] = brief
    return {"title": "Verma Masala", "industry": "Food Processing", "currency": "INR",
            "purpose_answers": pa}


class ClientBriefPromptTests(unittest.TestCase):
    def test_brief_is_its_own_binding_section(self):
        s = tms._project_summary(project())
        self.assertIn("THE CLIENT'S OWN WORDS", s)
        self.assertIn("Raw spices (65% of sales)", s)
        # shown once, as the brief — not again inside the questionnaire JSON dump
        self.assertEqual(s.count("Raw spices (65% of sales)"), 1)
        self.assertNotIn("Assumptions!C8", s)

    def test_no_brief_keeps_the_old_summary(self):
        s = tms._project_summary(project(brief=None))
        self.assertNotIn("THE CLIENT'S OWN WORDS", s)
        self.assertIn('"loan_amount": 15600000', s)

    def test_fill_prompt_makes_stated_figures_binding(self):
        fields = [("Assumptions!C25", "Raw material cost per unit (Year 1)", "number", 1, "", [])]
        p = tms._prompt(project(), "", fields, "INR")
        self.assertIn("CLIENT-STATED FIGURES ARE BINDING", p)
        self.assertIn("NEVER change a stated figure", p)
        self.assertIn("ONLY to the cells the client did not give a figure for", p)
        self.assertNotIn("INCREASE the volume/price or REDUCE the costs", p)
        self.assertIn("Raw spices (65% of sales)", p)

    def test_instruction_prompt_sees_the_brief_too(self):
        fields = [("Assumptions!C18", "Yr 1", "percent", None, "", [])]
        p = tms._instruction_prompt(project(), fields, {}, "INR", "make Year 1 40%")
        self.assertIn("Raw spices (65% of sales)", p)


if __name__ == "__main__":
    unittest.main()
