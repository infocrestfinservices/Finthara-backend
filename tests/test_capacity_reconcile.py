"""Capacity (manufacturing / Bank Loan) guards found broken on Verma Masala, 9 Dec 2026.

  #1 Year-1 utilisation: the client's 40% was reset to 100% (row 18 read as a growth
     index), so revenue fell from Year 1 to Year 2.
  #2 Term loan: the total bank finance (term loan + cash credit) went into the term-loan
     cell, a term loan bigger than the project.
  #3 Cost of project: fixed assets were sized to the WHOLE project cost and the workbook
     added the margin money on top, so the cost did not tie to the means of finance.

Pure arithmetic over the answers; no AI, no database, no LibreOffice.
Run: venv/Scripts/python.exe -m unittest tests.test_capacity_reconcile
"""
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import financing_reconciler as fr  # noqa: E402

A = "Assumptions!"


def verma_answers(**over):
    """Verma Masala's workbook inputs as the AI filled them (Bank Loan template)."""
    a = {
        A + "C8": 15600000, A + "C9": 4300000, A + "C10": 0.11, A + "C11": 84, A + "C12": 6,
        A + "C13": 0.12, A + "C14": 0.25, A + "C16": 600,
        A + "C18": 0.40, A + "D18": 0.55, A + "E18": 0.65, A + "F18": 0.70, A + "G18": 0.75,
        A + "C23": 200000, A + "C24": 0.025, A + "C25": 105000, A + "C26": 0.05,
        A + "C27": 4000, A + "C28": 0.05, A + "C29": 8000, A + "C30": 0.05,
        A + "C32": 360000, A + "D32": 18, A + "E32": 20000,
        A + "C34": 150000, A + "C36": 50000, A + "C38": 100000, A + "C40": 0.05,
        A + "C42": 1500000, A + "C43": 3000000, A + "C44": 0.10, A + "C45": 5500000,
        A + "C46": 0.15, A + "C47": 900000, A + "C48": 0.15,
        A + "C50": 80, A + "C51": 50, A + "C52": 30, A + "C53": 20, A + "C54": 200000,
        A + "C55": 0.25, A + "C79": 300000,
        A + "C66": 15000, A + "D66": 10,
    }
    a.update(over)
    return a


def project(industry="Food Processing", loan=15600000.0, equity=4300000.0, cost=10900000.0):
    return SimpleNamespace(industry=industry, sub_industry="", loan_amount=loan,
                           own_contribution=equity, project_cost=cost, title="T",
                           project_description="No job work, no trading of bought-out goods.")


class UtilisationTests(unittest.TestCase):
    """#1 — the client's ramp survives on the capacity family."""

    def wc(self, **over):
        return fr.reconcile_working_capital(verma_answers(**over), project())

    def test_year1_ramp_is_kept(self):
        out = self.wc()
        self.assertEqual(out[A + "C18"], 0.40)
        self.assertEqual([out[A + c + "18"] for c in "DEFG"], [0.55, 0.65, 0.70, 0.75])

    def test_low_year1_ramp_is_kept(self):
        self.assertEqual(self.wc(**{A + "C18": 0.2})[A + "C18"], 0.2)

    def test_whole_number_percent_becomes_fraction(self):
        out = self.wc(**{A + "C18": 40, A + "D18": 55})
        self.assertAlmostEqual(out[A + "C18"], 0.40)
        self.assertAlmostEqual(out[A + "D18"], 0.55)

    def test_over_100_percent_is_capped(self):
        self.assertEqual(self.wc(**{A + "E18": 1.2})[A + "E18"], 1.0)

    def test_zero_or_negative_takes_the_year_before(self):
        out = self.wc(**{A + "E18": 0, A + "F18": -1})
        self.assertEqual(out[A + "E18"], 0.55)
        self.assertEqual(out[A + "F18"], 0.55)

    def test_volume_price_family_still_reads_a_growth_index(self):
        # unchanged behaviour: an industry template's row 18 is a growth index
        out = fr.reconcile_working_capital(
            {A + "C18": 0.3, A + "D18": 0.1}, project(industry="Retail"))
        self.assertEqual(out[A + "C18"], 1.0)
        self.assertAlmostEqual(out[A + "D18"], 1.1)

    def test_steady_utilisation(self):
        self.assertEqual(fr.steady_utilisation(verma_answers()), 0.75)
        self.assertEqual(fr.steady_utilisation({A + "C18": 0.6}), 0.6)

    def test_scale_is_not_driven_by_the_ramp_year(self):
        # The invariant verify_templates guards: a year-1 ramp must not change the
        # volume. A loss-making setup forces reconcile_scale to size the plant.
        thin = {A + "C23": 170000, A + "C34": 1500000}
        ramp = fr.reconcile_scale(verma_answers(**thin, **{A + "C18": 0.25}), project())
        full = fr.reconcile_scale(verma_answers(**thin, **{A + "C18": 1.0}), project())
        self.assertGreater(full[A + "C16"], 600)          # the guard really did size it
        self.assertEqual(ramp[A + "C16"], full[A + "C16"])

    def test_viable_plant_on_a_ramp_is_not_resized(self):
        out = fr.reconcile_scale(verma_answers(), project())
        self.assertEqual(out[A + "C16"], 600)


class TermLoanTests(unittest.TestCase):
    """#2 — cash credit never lands in the term-loan cell."""

    def test_cc_excess_is_taken_out_of_the_term_loan(self):
        out = fr.reconcile_financing(verma_answers(), project())
        self.assertEqual(out[A + "C8"], 6600000)
        self.assertEqual(out[A + "C9"], 4300000)

    def test_loan_that_ties_to_the_cost_is_untouched(self):
        out = fr.reconcile_financing(verma_answers(), project(loan=6600000.0))
        self.assertEqual(out[A + "C8"], 6600000)

    def test_small_rounding_difference_is_untouched(self):
        out = fr.reconcile_financing(verma_answers(), project(loan=6700000.0))
        self.assertEqual(out[A + "C8"], 6700000)

    def test_without_a_stated_cost_the_loan_is_used_as_given(self):
        out = fr.reconcile_financing(verma_answers(), project(cost=None))
        self.assertEqual(out[A + "C8"], 15600000)


class CostOfProjectTests(unittest.TestCase):
    """#3 — fixed assets + pre-operative + margin money = term loan + promoter capital."""

    def run_tieout(self, **over):
        a = fr.reconcile_financing(verma_answers(**over), project())
        a = fr.reconcile_working_capital(a, project())
        return fr.reconcile_cost_of_project(a, project())

    def test_margin_estimate_matches_the_workbook(self):
        # Verma v3 as shipped (100% in Year 1): the recalculated workbook showed
        # C80 = 8,648,287.67 for these inputs.
        a = verma_answers(**{A + "C18": 1.0, A + "C66": 15000, A + "D66": 10})
        self.assertAlmostEqual(fr.estimate_wc_margin(a), 8648287.67, places=0)

    def test_cost_of_project_ties_to_means_of_finance(self):
        out = self.run_tieout()
        fixed = sum(out[A + c] for c in ("C42", "C43", "C45", "C47"))
        total = fixed + out[A + "C79"] + fr.estimate_wc_margin(out)
        self.assertAlmostEqual(total, out[A + "C8"] + out[A + "C9"], delta=2)
        self.assertLess(fixed, 7500000)           # not the whole ₹1.09 Cr any more

    def test_the_ai_split_between_assets_is_kept(self):
        out = self.run_tieout()
        self.assertAlmostEqual(out[A + "C45"] / out[A + "C43"], 5500000 / 3000000, places=3)

    def test_unfunded_margin_leaves_assets_alone(self):
        # Loan + equity of ₹40 L cannot fund a ₹36 L margin and still buy a plant:
        # leave the assets as filled; the check cell shows the gap.
        a = verma_answers(**{A + "C8": 2000000, A + "C9": 2000000})
        out = fr.reconcile_cost_of_project(a, project(loan=None, equity=None, cost=None))
        self.assertEqual(out[A + "C45"], 5500000)

    def test_volume_price_family_is_not_touched(self):
        a = verma_answers()
        self.assertEqual(fr.reconcile_cost_of_project(a, project(industry="Retail")), a)


class ChainTests(unittest.TestCase):
    """The whole guard chain on the Bank Loan workbook, as generation runs it."""

    def test_verma_masala_through_the_chain(self):
        from routers.generation_router import _reconcile_all
        out = _reconcile_all(verma_answers(), project(), {"id": "bank_loan_cma"})
        self.assertEqual(out[A + "C18"], 0.40)
        self.assertEqual(out[A + "C8"], 6600000)
        self.assertEqual(out[A + "C16"], 600)
        fixed = sum(out[A + c] for c in ("C42", "C43", "C45", "C47"))
        self.assertAlmostEqual(fixed + out[A + "C79"] + fr.estimate_wc_margin(out),
                               10900000, delta=2)

    def test_industry_template_skips_the_tieout(self):
        from unittest import mock
        from routers.generation_router import _reconcile_all
        with mock.patch.object(fr, "reconcile_cost_of_project",
                               side_effect=AssertionError("must not run")):
            _reconcile_all(verma_answers(), project(industry="Retail"), {"id": "cma_retail"})


if __name__ == "__main__":
    unittest.main()
