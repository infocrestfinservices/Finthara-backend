"""Part B of the Real Estate Word report (services/real_estate_ai.py): the data-only guard
and the write-once rule. Pure tests -- no model call, no workbook, no database."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import real_estate_ai as ai  # noqa: E402

FACTS = """PROJECT
- Name of the project: Green Heights
- Location: Pune
- What is being built: 100 flats (2 BHK × 60, 3 BHK × 40)
- Flat type 2 BHK: 60 units, 900 sq ft each, price ₹6,000 per sq ft
- Construction period: 36 months
COST AND FUNDING (₹)
- Total cost of the project: ₹43.25 crore (₹432,500,000)
FIGURES FROM THE RECALCULATED MODEL
- Net profit margin: 16.4%
- Repayment cover: 4.12x
BANK VERDICT (from the model's own lending tests): STRONG"""


class GuardTests(unittest.TestCase):
    def test_figures_from_the_fact_sheet_are_kept(self):
        t = ("Green Heights in Pune has 100 flats priced at ₹6,000 per sq ft. "
             "It costs ₹43.25 crore and earns a margin of 16.4%, with repayment cover 4.12x.")
        self.assertEqual(ai.guard(t, FACTS), t)

    def test_an_invented_number_drops_its_sentence(self):
        t = ("Green Heights has 100 flats in Pune. The project is built over 36 months. "
             "The verdict is STRONG. Prices nearby are ₹7,500 per sq ft.")
        out = ai.guard(t, FACTS)
        self.assertNotIn("7,500", out)
        self.assertIn("100 flats", out)

    def test_an_invented_name_drops_its_sentence(self):
        t = ("Green Heights has 100 flats in Pune. The project is built over 36 months. "
             "The verdict is STRONG. It competes with Sunrise Towers nearby.")
        out = ai.guard(t, FACTS)
        self.assertNotIn("Sunrise", out)
        self.assertIn("Green Heights", out)

    def test_an_outside_source_drops_its_sentence(self):
        t = ("Green Heights has 100 flats in Pune. The project is built over 36 months. "
             "The verdict is STRONG. According to industry experts demand is high.")
        self.assertNotIn("According", ai.guard(t, FACTS))

    def test_a_mostly_invented_answer_is_left_out(self):
        t = "Demand grew 18% last year. Sunrise Towers sells at ₹7,500. Green Heights is in Pune."
        self.assertEqual(ai.guard(t, FACTS), "")

    def test_points_to_verify_and_headings_survive(self):
        t = ("## Legal and approvals\n- Land title (to be verified)\n- RERA registration "
             "(to be verified)\n## Overall view\nThe verdict is STRONG.")
        out = ai.guard(t, FACTS)
        self.assertIn("## Legal and approvals", out)
        self.assertIn("- RERA registration (to be verified)", out)

    def test_a_heading_left_empty_is_removed(self):
        t = ("## Market\nDemand grew 18% in the city per year.\n## Overall view\n"
             "Green Heights in Pune has 100 flats and the verdict is STRONG, with repayment "
             "cover 4.12x and a margin of 16.4% on the model's own figures.")
        out = ai.guard(t, FACTS)
        self.assertNotIn("## Market", out)
        self.assertIn("## Overall view", out)

    def test_the_section_title_the_model_repeats_is_removed(self):
        self.assertEqual(ai.guard("# Executive Summary\nGreen Heights is in Pune.", FACTS),
                         "Green Heights is in Pune.")


class SwotTests(unittest.TestCase):
    def pts(self):
        return ["The verdict is STRONG.", "Approvals are pending (to be verified)."]

    def test_clean_json_is_kept_and_invented_points_dropped(self):
        raw = "Here it is:\n" + json.dumps({
            "strengths": self.pts(), "weaknesses": self.pts() + ["Kumar Builders is cheaper."],
            "opportunities": self.pts(), "threats": self.pts() + ["Demand fell 12% last year."]})
        out = ai.guard_swot(raw, FACTS)
        self.assertEqual(set(out), set(ai.SWOT_KEYS))
        self.assertEqual(out["weaknesses"], self.pts())
        self.assertEqual(out["threats"], self.pts())

    def test_an_empty_quadrant_or_bad_json_gives_nothing(self):
        self.assertEqual(ai.guard_swot("not json", FACTS), {})
        raw = json.dumps({"strengths": ["Sunrise Towers is near."], "weaknesses": self.pts(),
                          "opportunities": self.pts(), "threats": self.pts()})
        self.assertEqual(ai.guard_swot(raw, FACTS), {})


class WriteOnceTests(unittest.TestCase):
    def setUp(self):
        self.saved = (ai._ask, ai.fact_sheet)
        ai.fact_sheet = lambda model, project: FACTS
        self.calls = []

    def tearDown(self):
        ai._ask, ai.fact_sheet = self.saved

    def answer(self, prompt):
        self.calls.append(prompt)
        if "SWOT ANALYSIS" in prompt:
            p = ["The verdict is STRONG."]
            return json.dumps({k: p for k in ai.SWOT_KEYS})
        return "Green Heights in Pune has 100 flats and the verdict is STRONG."

    def test_five_calls_once_then_none(self):
        ai._ask = self.answer
        model = {}
        self.assertTrue(ai.fill(model, {}))
        self.assertEqual(len(self.calls), 5)
        self.assertEqual(set(model["re_ai"]), set(ai.SECTIONS))
        self.assertIn("Green Heights", model["narrative"]["Executive Summary"])
        self.assertIn("Green Heights", model["narrative"]["Business Model"])
        self.assertFalse(ai.fill(model, {}))
        self.assertEqual(len(self.calls), 5)

    def test_a_failed_call_is_retried_alone_and_an_empty_answer_is_not(self):
        def flaky(prompt):
            self.calls.append(prompt)
            if "MARKET AND DEMAND" in prompt:
                raise RuntimeError("network")
            if "FEASIBILITY ASSESSMENT" in prompt:
                return "Demand grew 18% last year."         # guarded to nothing
            return self.answer(prompt)
        ai._ask = flaky
        model = {}
        ai.fill(model, {})
        self.assertNotIn("market", model["re_ai"])
        self.assertEqual(model["re_ai"]["feasibility"], "")
        self.assertEqual(ai.needed(model), ["market"])
        ai._ask = self.answer
        self.calls.clear()
        ai.fill(model, {})
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(model["re_ai"]["market"])

    def test_every_prompt_carries_the_rules_and_the_facts(self):
        for kind in ai.SECTIONS:
            p = ai.prompt(kind, FACTS)
            self.assertIn("Green Heights", p)
            self.assertIn("(to be verified)", p)
            self.assertIn("Do not write any number", p)
        self.assertIn("No table", ai.prompt("market", FACTS))


if __name__ == "__main__":
    unittest.main()
