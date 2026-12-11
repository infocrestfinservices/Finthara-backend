"""Sugar Sachet follow-up (11 Dec 2026): point-by-point instruction list, promoter / bank /
city, and "to be confirmed" costs (which hold back the verdict). The bank-exposure cap and
the Year-1 PAT / DSCR 1.30 verdict rule wait for sir's OK (local branch sugar-followup-full).

No AI, no database. The template checks read the migrated workbooks (migrate_promoter_tbc).
Run: venv/Scripts/python.exe -m unittest tests.test_sugar_followup
"""
import json
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from routers import generation_router as g  # noqa: E402
from services import financing_reconciler as fr  # noqa: E402
from services import report_annex_service as ras  # noqa: E402
from services import template_model_service as tms  # noqa: E402
from tests.test_capacity_reconcile import verma_answers, A  # noqa: E402

TEMPLATE = {"id": "bank_loan_cma"}


def project(**over):
    p = dict(industry="Food Processing", sub_industry="", loan_amount=15600000.0,
             own_contribution=4300000.0, project_cost=10900000.0, title="Verma Masala",
             project_description="Spice processing unit.")
    p.update(over)
    return SimpleNamespace(**p)


class ToBeConfirmedTests(unittest.TestCase):

    def test_tbc_cost_is_zero_and_nothing_fills_the_gap(self):
        a = verma_answers(**{A + "C95": "To be confirmed"})
        out = g._reconcile_all(a, project(), TEMPLATE)
        self.assertEqual(out[A + "C45"], 0)
        # the other assets stay where they were — not scaled up to make the project tie
        for c in ("C42", "C43", "C47"):
            self.assertEqual(out[A + c], verma_answers()[A + c], c)

    def test_tbc_beats_an_earlier_pinned_cost(self):
        a = verma_answers(**{A + "C96": "to be confirmed"})
        a[g._PINNED_KEY] = {A + "C47": 900000}
        out = g._reconcile_all(a, project(), TEMPLATE)
        self.assertEqual(out[A + "C47"], 0)

    def test_quoted_or_blank_is_the_old_chain(self):
        plain = g._reconcile_all(verma_answers(), project(), TEMPLATE)
        quoted = g._reconcile_all(verma_answers(**{A + "C95": "Quoted"}), project(), TEMPLATE)
        quoted.pop(A + "C95")
        self.assertEqual(plain, quoted)

    def test_helpers(self):
        self.assertEqual(fr.tbc_costs({A + "C95": "To be confirmed"}), [A + "C45"])
        self.assertEqual(fr.tbc_costs({A + "C95": "Quoted"}), [])
        self.assertEqual(fr.tbc_pins({}), {})


class VerdictTests(unittest.TestCase):
    STRONG = {"avg_dscr": 2.0, "min_dscr": 1.5, "scale_flag": False, "tbc": False}

    def test_strong_stays_strong(self):
        self.assertEqual(ras.verdict_tier(self.STRONG)[0], "STRONG")

    def test_thresholds_are_unchanged_without_tbc(self):
        # The Year-1 PAT / DSCR 1.30 rule is NOT in this version: STRONG stays STRONG.
        self.assertEqual(ras.verdict_tier({**self.STRONG, "min_dscr": 1.27})[0], "STRONG")
        self.assertEqual(ras.verdict_tier({**self.STRONG, "avg_dscr": 1.3, "min_dscr": 1.1})[0],
                         "BANKABLE")

    def test_tbc_holds_back_bankable_too(self):
        k = {**self.STRONG, "avg_dscr": 1.3, "min_dscr": 1.1, "tbc": True}
        self.assertEqual(ras.verdict_tier(k)[0], ras.SUBJECT)

    def test_feasibility_kpis_keep_the_old_tiers(self):
        k = {"avg_dscr": 2.0, "min_dscr": 1.27, "scale_flag": False}
        self.assertEqual(ras.verdict_tier(k)[0], "STRONG")

    def test_review_required_still_wins(self):
        self.assertEqual(ras.verdict_tier({**self.STRONG, "scale_flag": True, "tbc": True})[0],
                         "REVIEW REQUIRED")

    def test_conclusion_uses_the_workbook_name_and_identity(self):
        k = {**self.STRONG, "unit_name": "Captcha", "promoter": "Srashti", "city": "Indore",
             "bank": "Punjab National Bank", "revenue_y1": 5.5e6, "revenue_y5": 7.9e6,
             "pat_y5": 6e5, "tbc": True}
        t = ras._conclusion_text(SimpleNamespace(title="Sugar Sachet Project", industry="X"), k)
        self.assertTrue(t.startswith("Captcha has been appraised"))
        self.assertIn("promoted by Srashti, located in Indore and proposed to Punjab National "
                      "Bank", t)
        self.assertIn("subject to confirmation of inputs", t)
        self.assertNotIn("financially viable", t)

    def test_conclusion_without_identity_is_unchanged(self):
        k = {**self.STRONG, "revenue_y1": 5.5e6, "revenue_y5": 7.9e6, "pat_y5": 6e5}
        t = ras._conclusion_text(SimpleNamespace(title="Verma Masala", industry="X"), k)
        self.assertTrue(t.startswith("Verma Masala has been appraised"))
        self.assertNotIn("The unit is", t)


class PointsTests(unittest.TestCase):
    KEYS = [A + "C8", A + "C90"]

    def test_points_parsed_from_the_reply(self):
        raw = json.dumps({"changes": {A + "C8": 4000000}, "points": [
            {"point": "Loan 40 L", "status": "done", "cells": [A + "C8", "Bogus!Z1"]},
            {"point": "Ask me first", "status": "not done", "reason": "cannot ask"},
            {"status": "done"}], "not_applied": ""})
        pts = tms._parse_points(raw, self.KEYS)
        self.assertEqual([p["point"] for p in pts], ["Loan 40 L", "Ask me first"])
        self.assertEqual(pts[0]["cells"], [A + "C8"])
        self.assertEqual(pts[1]["status"], "not done")

    def test_points_survive_a_broken_note(self):
        raw = ('{"changes": {"Assumptions!C8": 4000000}, "points": [{"point": "Loan", '
               '"status": "done", "cells": ["Assumptions!C8"], "reason": ""}], '
               '"not_applied": "the "word" report"}')
        self.assertEqual(tms._parse_points(raw, self.KEYS)[0]["point"], "Loan")

    def test_claims_are_checked_against_what_was_applied(self):
        pts = [{"point": "Loan", "status": "done", "cells": [A + "C8"], "reason": ""},
               {"point": "Run a script", "status": "done", "cells": [], "reason": ""},
               {"point": "Two cells", "status": "done", "cells": [A + "C8", A + "C90"],
                "reason": ""},
               {"point": "Price", "status": "done", "cells": [A + "C23"], "reason": ""}]
        out = g._checked_points(pts, {A + "C8": 4000000}, {A + "C23"})
        self.assertEqual([p["status"] for p in out], ["done", "not done", "partly", "not done"])
        self.assertIn("typed this figure yourself", out[3]["reason"])

    def test_prompt_asks_for_every_point(self):
        p = tms._instruction_prompt({"title": "T"}, [], {}, "INR", "x")
        self.assertIn('"points" lists EVERY point', p)


class SchemaTests(unittest.TestCase):

    def test_new_inputs_never_trigger_a_backfill_call(self):
        from services.template_introspect import load_schema
        from migrate_cc_limit import templates  # noqa: F401  (same eleven workbooks)
        s = load_schema("bank_loan", "bank_loan_cma")
        flags = {f["cell"]: f.get("backfill") for f in s["groups"][0]["fields"]}
        for c in ("C90", "C91", "C92", "C95", "C96"):
            self.assertIs(flags.get(c), False, c)
        self.assertNotIn("C56", flags)          # the CC limit stays out until sir's OK

    def test_form_v_is_untouched(self):
        import openpyxl
        from migrate_cc_limit import templates
        for path in templates():
            v = openpyxl.load_workbook(path)["Form_V_MPBF"]
            self.assertTrue(str(v["C11"].value).startswith("=IF(Assumptions!$C$56>0,"), path)


if __name__ == "__main__":
    unittest.main()
