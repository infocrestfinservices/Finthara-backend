"""#6 (Verma Masala, 9 Dec 2026): constitution and income-tax rate.

The client is a partnership firm ("the firm and both partners", "partners'
contribution"); the AI labelled it a Proprietorship and taxed it at 25%, a company's
rate. reconcile_tax takes the constitution from the client's words and the rate from
the law (FY 2025-26, cess included).

Pure arithmetic over the answers; no AI, no database, no LibreOffice.
Run: venv/Scripts/python.exe -m unittest tests.test_tax_reconcile
"""
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import financing_reconciler as fr  # noqa: E402
from tests.test_capacity_reconcile import verma_answers, project, A  # noqa: E402

C6, C14 = A + "C6", A + "C14"

VERMA_BRIEF = (
    "Q: Is the unit a proprietorship, a partnership firm or a company?\nA: Partnership.\n\n"
    "Q: Any existing loans?\nA: None. The firm and both partners have no existing "
    "borrowings.\n\n"
    "Q: Means of finance?\nA: Term loan Rs 66 L, Partners' contribution Rs 43 L.")


def with_brief(brief, **over):
    a = verma_answers(**over)
    a[C6] = "Proprietorship"          # what the AI filled
    a["client_brief"] = brief
    return a


class DetectionTests(unittest.TestCase):

    def stated(self, text, desc=""):
        p = SimpleNamespace(title="Unit", project_description=desc)
        return fr.stated_constitution({"client_brief": text}, p)

    def test_verma_is_a_partnership(self):
        self.assertEqual(self.stated(VERMA_BRIEF), "partnership")

    def test_our_questions_are_ignored(self):
        # The question names all three; the client never answered it.
        self.assertIsNone(self.stated(
            "Q: Is it a proprietorship, partnership or Pvt Ltd company?\nA: It makes spices."))

    def test_each_constitution(self):
        self.assertEqual(self.stated("A: I am the sole proprietor."), "proprietorship")
        self.assertEqual(self.stated("A: We are an LLP with two designated partners."), "llp")
        self.assertEqual(self.stated("A: Limited liability partnership."), "llp")
        self.assertEqual(self.stated("A: We are a private limited company."), "company")
        self.assertEqual(self.stated("A: It is a partnership firm of two partners."),
                         "partnership")

    def test_reply_to_our_constitution_question(self):
        q = "Q: What is the constitution - proprietorship, partnership, LLP or Pvt Ltd?\n"
        self.assertEqual(self.stated(q + "A: Partnership."), "partnership")
        self.assertEqual(self.stated(q + "A: Pvt Ltd"), "company")
        self.assertEqual(self.stated(q + "A: Proprietor"), "proprietorship")
        self.assertEqual(self.stated(q + "A: LLP"), "llp")
        self.assertEqual(self.stated("Q: Is it a partnership firm?\nA: Yes, two of us."),
                         "partnership")
        self.assertIsNone(self.stated(q + "A: Yes"))          # names four: undecided

    def test_the_direct_reply_beats_other_text(self):
        brief = ("Q: Is the business a proprietorship or partnership?\nA: Proprietorship.\n\n"
                 "Q: Who funds it?\nA: My two partners in the family lend, but I own it.")
        self.assertEqual(self.stated(brief), "proprietorship")

    def test_negation(self):
        self.assertEqual(self.stated("A: Not a proprietorship, it is a partnership firm."),
                         "partnership")
        self.assertEqual(self.stated("A: It is not a proprietorship but a partnership firm."),
                         "partnership")

    def test_title_counts(self):
        self.assertEqual(fr.stated_constitution(
            {}, SimpleNamespace(title="Shree Agro Pvt Ltd", project_description="")), "company")

    def test_business_partners_are_not_a_firm(self):
        self.assertIsNone(self.stated("A: We sell through channel partners and delivery partners."))
        self.assertIsNone(self.stated("A: We have a distribution partnership with D-Mart."))

    def test_customer_names_are_not_our_constitution(self):
        self.assertIsNone(self.stated("A: We supply ITC Ltd and Reliance Retail Pvt Ltd."))
        self.assertEqual(self.stated(
            "A: I am the proprietor. Buyers: Tata Consumer Products Limited, "
            "Big Basket Pvt Ltd, ITC Ltd."), "proprietorship")

    def test_silence_is_none(self):
        self.assertIsNone(self.stated("A: 600 MT a year."))


class TaxLawTests(unittest.TestCase):

    def test_individual_slabs(self):
        self.assertEqual(fr.individual_tax(1_200_000), 0.0)              # s.87A rebate
        self.assertAlmostEqual(fr.individual_tax(1_210_000), 10_000 * 1.04)  # marginal relief
        # Rs 30 lakh: 3,00,000 up to 24 L + 30% of 6 L = 4,80,000, + 4% cess
        self.assertAlmostEqual(fr.individual_tax(3_000_000), 480_000 * 1.04)
        # Rs 60 lakh: 3 L + 30% of 36 L = 13.8 L, + 10% surcharge, + cess
        self.assertAlmostEqual(fr.individual_tax(6_000_000), 1_380_000 * 1.10 * 1.04)

    def test_firm(self):
        self.assertAlmostEqual(fr.firm_tax(5_000_000), 5_000_000 * 0.312)
        self.assertAlmostEqual(fr.firm_tax(20_000_000), 20_000_000 * 0.30 * 1.12 * 1.04)

    def test_company_rate(self):
        self.assertEqual(fr._COMPANY_RATE, 0.2517)


class ReconcileTaxTests(unittest.TestCase):

    def run_tax(self, answers, estimate=True, desc=""):
        p = project()
        p.project_description = desc or p.project_description
        return fr.reconcile_tax(answers, p, estimate_profit=estimate)

    def test_verma_partnership(self):
        out = self.run_tax(with_brief(VERMA_BRIEF))
        self.assertEqual(out[C6], "Partnership Firm")
        # 30% + cess, with the 12% surcharge only in the years above Rs 1 crore
        self.assertGreaterEqual(out[C14], 0.312)
        self.assertLessEqual(out[C14], round(0.30 * 1.12 * 1.04, 4))
        self.assertNotEqual(out[C14], 0.25)

    def test_firm_rate_without_a_profit_estimate(self):
        out = self.run_tax(with_brief(VERMA_BRIEF), estimate=False)
        self.assertEqual(out[C14], 0.312)

    def test_company(self):
        out = self.run_tax(with_brief("A: We are a private limited company."))
        self.assertEqual(out[C6], "Private Limited Company")
        self.assertEqual(out[C14], 0.2517)

    def test_proprietor_gets_the_effective_slab_rate(self):
        a = with_brief("A: I am the sole proprietor.")
        out = self.run_tax(a)
        self.assertEqual(out[C6], "Proprietorship")
        profits = fr.estimate_annual_pbt(out)
        expected = (sum(fr.individual_tax(p) for p in profits if p > 0)
                    / sum(p for p in profits if p > 0))
        self.assertAlmostEqual(out[C14], round(expected, 4))
        self.assertLess(out[C14], 0.40)

    def test_small_proprietor_pays_little(self):
        # Rs 12 lakh profit or less is tax-free for an individual (s.87A)
        tiny = {A + "C16": 20, A + "C18": 0.4, A + "D18": 0.5, A + "E18": 0.5,
                A + "F18": 0.5, A + "G18": 0.5, A + "C23": 200000, A + "C25": 150000,
                A + "C40": 0.0, A + "C14": 0.25, C6: "Proprietorship"}
        out = self.run_tax(tiny)
        self.assertEqual(out[C14], 0.0)

    def test_ai_label_is_kept_when_the_client_is_silent(self):
        a = verma_answers()
        a[C6] = "Pvt Ltd"
        out = self.run_tax(a)
        self.assertEqual(out[C6], "Pvt Ltd")
        self.assertEqual(out[C14], 0.2517)

    def test_unknown_constitution_only_clamps(self):
        a = verma_answers(**{C14: 25})
        out = self.run_tax(a, estimate=False)
        self.assertEqual(out[C14], 0.25)
        a = verma_answers(**{C14: 0.9})
        self.assertEqual(self.run_tax(a, estimate=False)[C14], 0.40)

    def test_proprietor_on_an_industry_template_keeps_the_ai_rate(self):
        a = with_brief("A: Sole proprietor.", **{C14: 0.22})
        out = self.run_tax(a, estimate=False)
        self.assertEqual(out[C14], 0.22)

    def test_idempotent(self):
        once = self.run_tax(with_brief(VERMA_BRIEF))
        self.assertEqual(self.run_tax(dict(once)), once)


class ChainTests(unittest.TestCase):

    def test_verma_through_the_chain(self):
        from routers.generation_router import _reconcile_all
        out = _reconcile_all(with_brief(VERMA_BRIEF), project(), {"id": "bank_loan_cma"})
        self.assertEqual(out[C6], "Partnership Firm")
        self.assertGreaterEqual(out[C14], 0.312)

    def test_industry_template_gets_the_firm_rate(self):
        from unittest import mock
        from routers.generation_router import _reconcile_all
        a = with_brief(VERMA_BRIEF)
        with mock.patch("routers.generation_router._has_cma_layout", return_value=True):
            out = _reconcile_all(a, project(industry="Retail"), {"id": "cma_retail"})
        self.assertEqual(out[C6], "Partnership Firm")
        self.assertEqual(out[C14], 0.312)


if __name__ == "__main__":
    unittest.main()
