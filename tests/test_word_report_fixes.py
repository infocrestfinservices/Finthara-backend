"""Word-report errors found on Verma Masala (9-10 Dec 2026).

  - chart read-out said "Revenue rises from ₹12.02 Cr to ₹9.95 Cr" and "margins improve"
    while net margin fell;
  - utilisation printed "1.00%, 0.55%" (fractions under a "(%)" label);
  - the segment read-out named "By-product / scrap sales — units" the lead segment, and
    counted 4 segments for 3 (fixed row offsets on a sheet that had grown rows);
  - Key Assumptions showed Year-1 utilisation only and no segment shares, with the
    template's own guidance text in the capacity label and no unit;
  - the unit's name was the document title ("Detailed Project Report for ...");
  - "loan higher than the project cost ... needs reconciliation": the cash credit was
    counted in the loan;
  - references read "Annual Report 2024-25" three times over;
  - the conclusion called a declining-revenue proposal "financially viable";
  - a regenerated report narrated the user's instructions ("the earlier draft ...").

No AI, no database, no LibreOffice.
Run: venv/Scripts/python.exe -m unittest tests.test_word_report_fixes
"""
import io
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import openpyxl  # noqa: E402

from services import financing_reconciler as fr  # noqa: E402
from services import financial_summary_service as fs  # noqa: E402
from services import word_builder as wb  # noqa: E402
from services.report_text import unit_name, capacity_unit  # noqa: E402

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE = os.path.join(BACKEND, "templates", "bank_loan", "CMA_Dashboard_Premium.xlsx")
A = "Assumptions!"


def verma_workbook(unit="MT p.a."):
    """The real Bank Loan template with Verma's inputs written in as VALUES, so a
    data_only read sees them without a recalculation. Labels that are formulas in the
    template (VLOOKUP on the industry) are written as their text."""
    w = openpyxl.load_workbook(TEMPLATE)
    a = w["Assumptions"]
    a["B16"] = ("Installed Capacity (state your own unit -- tonnes/kg/pieces/sq.ft p.a. -- "
                "matching what you specified)")
    a["B25"] = "Raw material cost per unit (Year 1)"
    a["B27"] = "Power & fuel cost per unit (Year 1)"
    a["B32"] = "Direct wages & salaries / month (Year 1)"
    for cell, v in {"C5": "Verma Masala Spice Processing Unit", "C6": "Partnership Firm",
                    "C8": 6600000, "C9": 4300000, "C11": 72, "C16": 600,
                    "C18": 0.40, "D18": 0.55, "E18": 0.65, "F18": 0.70, "G18": 0.75,
                    "C23": 200000, "C45": 3513087, "C58": "Wholesalers / distributors", "D58": 0.60,
                    "C59": "Kirana retailers", "D59": 0.25,
                    "C60": "HoReCa and institutional buyers", "D60": 0.15,
                    "C66": 15000, "D66": 10, "E66": 0.05, "F66": 0.10,
                    "C67": 0, "D67": 0, "E67": 0, "F67": 0, "H16": unit}.items():
        a[cell] = v
    for r in (61, 62):                              # no 4th / 5th segment
        a[f"C{r}"], a[f"D{r}"] = None, None
    s = w["Sales"]
    # the ancillary rows ABOVE the segment block, then the segment block itself
    s["A10"], s["N10"] = "By-product / scrap sales — units", 6000
    s["A11"], s["N11"] = "By-product / scrap sales — ₹ / unit", 10
    s["A12"], s["N12"] = "By-product / scrap sales", 60000
    for i, (name, y1, y5) in enumerate((("Wholesalers / distributors", 28836000, 59726020),
                                        ("Kirana retailers", 12015000, 24885841),
                                        ("HoReCa and institutional buyers", 7209000, 14931505),
                                        (None, 0, 0), (None, 0, 0))):
        s.cell(row=29 + i, column=1, value=name)
        s.cell(row=29 + i, column=14, value=y1)
        s.cell(row=29 + i, column=66, value=y5)
    buf = io.BytesIO()
    w.save(buf)
    return buf.getvalue()


class NameAndUnitTests(unittest.TestCase):

    def test_unit_name(self):
        self.assertEqual(unit_name("Detailed Project Report for Verma Masala Spice Processing Unit"),
                         "Verma Masala Spice Processing Unit")
        self.assertEqual(unit_name("DPR for Shree Agro Foods"), "Shree Agro Foods")
        self.assertEqual(unit_name("CMA Data Report of M/s. Gupta Traders"), "Gupta Traders")
        self.assertEqual(unit_name("Project Report - Sai Dairy"), "Sai Dairy")
        self.assertEqual(unit_name("Verma Masala"), "Verma Masala")
        self.assertEqual(unit_name("Project Reporting Solutions Pvt Ltd"),
                         "Project Reporting Solutions Pvt Ltd")
        self.assertEqual(unit_name("Detailed Project Report"), "Detailed Project Report")
        self.assertEqual(unit_name(None), "")

    def test_capacity_unit_needs_the_same_figure(self):
        self.assertEqual(capacity_unit("Installed capacity 600 MT per annum", 600), "MT")
        self.assertEqual(capacity_unit("2,000 kg/day x 300 days = 6,00,000 kg a year", 600000),
                         "kg")
        self.assertEqual(capacity_unit("capacity: 600 tonnes p.a.", 600), "MT")
        # a price "per kg" or a daily figure is not the annual capacity
        self.assertIsNone(capacity_unit("₹200 per kg; 2,000 kg per day", 600))
        self.assertIsNone(capacity_unit("600 MT per annum", 450))
        self.assertIsNone(capacity_unit("nothing here", 600))

    def test_capacity_unit_guard_writes_only_the_labels(self):
        p = SimpleNamespace(project_description="")
        a = {A + "C16": 600, A + "C23": 200000,
             "client_brief": "A: 2,000 kg/day, 300 days, 600 MT p.a."}
        out = fr.reconcile_capacity_unit(a, p)
        self.assertEqual(out[A + "H16"], "MT p.a.")
        self.assertEqual(out[A + "H23"], "₹/MT")
        self.assertEqual({k: v for k, v in out.items() if k not in (A + "H16", A + "H23")}, a)
        # silent client: nothing written
        self.assertEqual(fr.reconcile_capacity_unit({A + "C16": 600}, p), {A + "C16": 600})

    def test_identity_writes_the_unit_name(self):
        p = SimpleNamespace(title="Detailed Project Report for Verma Masala",
                            sub_industry="Spice processing", industry="Food Processing",
                            project_description="")
        out = fr.reconcile_identity({}, p)
        self.assertEqual(out[A + "C5"], "Verma Masala")


class ExtractorTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.book = verma_workbook()

    def test_segments_are_the_three_markets(self):
        segs = fs.extract_market_segments(self.book)
        self.assertEqual([s["name"] for s in segs],
                         ["Wholesalers / distributors", "Kirana retailers",
                          "HoReCa and institutional buyers"])
        self.assertEqual([s["share"] for s in segs], [0.60, 0.25, 0.15])
        self.assertEqual(segs[0]["y1"], 28836000)
        self.assertEqual(segs[0]["y5"], 59726020)

    def test_segments_on_every_cma_template_layout(self):
        # every template has the block and its year-total columns where they are found
        import glob
        for path in glob.glob(os.path.join(BACKEND, "templates", "*_cma", "*.xlsx")):
            w = openpyxl.load_workbook(path)
            s = w["Revenue Build-Up"]
            s["A29"], s["N29"], s["BN29"] = "Segment X", 100, 500
            w["Assumptions"]["D58"] = 1.0
            buf = io.BytesIO()
            w.save(buf)
            segs = fs.extract_market_segments(buf.getvalue())
            self.assertEqual(segs[0], {"name": "Segment X", "share": 1.0, "y1": 100, "y5": 500},
                             path)

    def test_key_assumptions(self):
        rows = dict((l, v) for l, v in fs.extract_key_assumptions(self.book) if v is not None)
        self.assertEqual(rows["Capacity utilisation"],
                         "Yr 1: 40%, Yr 2: 55%, Yr 3: 65%, Yr 4: 70%, Yr 5: 75%")
        self.assertEqual(rows["Installed Capacity"], "600 MT p.a.")
        self.assertIn("Selling price per MT (Year 1)", rows)
        self.assertEqual(rows["Segment 1"], "Wholesalers / distributors — 60%")
        self.assertEqual(rows["Segment 3"], "HoReCa and institutional buyers — 15%")
        self.assertEqual(rows["Constitution"], "Partnership Firm")
        self.assertEqual(rows["Term Loan tenure"], "72 months")
        self.assertIn("15,000", rows["By-product / scrap sales"])
        self.assertEqual(rows["Job work / contract manufacturing"], "Nil")
        # no template guidance and no monthly phasing weights in the report
        self.assertFalse(any("state your own unit" in l for l in rows))
        self.assertFalse(any("weight" in l.lower() for l in rows))

    def test_capex_rows_keep_their_shape_for_the_short_report(self):
        rows = dict(fs.extract_key_assumptions(self.book))
        self.assertIn("Plant & Machinery — cost", rows)

    def test_without_a_unit_the_capacity_is_bare(self):
        rows = dict(fs.extract_key_assumptions(verma_workbook(unit="units p.a.")))
        self.assertEqual(rows["Installed Capacity"], "600")


class WordTextTests(unittest.TestCase):

    def test_utilisation_row_is_a_percentage(self):
        vals = [0.40, 0.55, 0.65, 0.70, 0.75]
        frac = wb._fraction_row("Capacity utilisation (%)", vals)
        self.assertTrue(frac)
        self.assertEqual([wb._fmt_statement_value("Capacity utilisation (%)", v, frac)
                          for v in vals], ["40.0%", "55.0%", "65.0%", "70.0%", "75.0%"])
        self.assertTrue(wb._fraction_row("Break-even (% of sales)", [0.31, 0.48]))
        # a row already in percent points is left alone
        self.assertFalse(wb._fraction_row("Growth (%)", [12.5, 9.0]))
        self.assertEqual(wb._fmt_statement_value("Growth (%)", 12.5, False), "12.50%")
        self.assertFalse(wb._fraction_row("Net Sales", [0.5, 0.6]))

    def test_revenue_sentence_follows_the_numbers(self):
        down = wb._revenue_sentence([120200000, 67700000, 80000000, 90000000, 99500000])
        self.assertIn("falls", down)
        self.assertNotIn("rises", down)
        up = wb._revenue_sentence([48100000, 67700000, 82000000, 90600000, 99500000],
                                  [4500000, 8000000, 10500000, 11800000, 12500000])
        self.assertTrue(up.startswith("Revenue rises"))
        self.assertIn("profit after tax grows", up)
        dip = wb._revenue_sentence([50, 40, 60, 70, 80])
        self.assertIn("dip in Year 2", dip)
        flat = wb._revenue_sentence([100, 101, 100, 100, 100.5])
        self.assertIn("broadly flat", flat)

    def test_margin_sentence_follows_the_numbers(self):
        self.assertIn("narrows", wb._margin_sentence(0.19, 0.139))
        self.assertIn("improves", wb._margin_sentence(0.09, 0.126))
        self.assertIn("steady", wb._margin_sentence(0.12, 0.122))

    def test_generic_reference_leads_with_its_publisher(self):
        title, keys = wb._reference_title({"title": "Annual Report 2024-25",
                                           "publisher": "Spices Board India", "year": 2025})
        self.assertEqual(title, "Spices Board India — Annual Report 2024-25")
        self.assertNotIn("publisher", keys)
        title, keys = wb._reference_title({"title": "India Spices Market Report",
                                           "publisher": "Mordor Intelligence"})
        self.assertEqual(title, "India Spices Market Report")
        self.assertIn("publisher", keys)

    def test_means_of_finance_separates_the_cash_credit(self):
        p = {"project_cost": 10900000, "own_contribution": 4300000, "loan_amount": 6600000,
             "working_capital_facility": 9000000}
        rows = wb._means_of_finance(p)
        labels = [r[0] for r in rows]
        self.assertIn("Term loan sought", labels)
        self.assertTrue(any("outside the project cost" in l for l in labels))
        self.assertEqual(rows[2][2], "60.6%")             # 66 L of 1.09 Cr
        s = wb._proposal_sentence({**p, "title": "Verma Masala"})
        self.assertIn("term loan sought", s)
        self.assertIn("outside the project cost", s)


class ConclusionTests(unittest.TestCase):

    def test_declining_revenue_is_not_called_viable(self):
        from services.report_annex_service import _conclusion_text
        p = SimpleNamespace(title="Detailed Project Report for Verma Masala",
                            industry="Food Processing")
        text = _conclusion_text(p, {"revenue_y1": 120200000, "revenue_y5": 99500000,
                                    "pat_y5": 1e7, "avg_dscr": 5.1, "min_dscr": 3.1,
                                    "scale_flag": False})
        self.assertNotIn("financially viable", text)
        self.assertIn("cannot be confirmed", text)
        self.assertTrue(text.startswith("Verma Masala has been appraised"))

    def test_rising_revenue_with_strong_cover_is_viable(self):
        from services.report_annex_service import _conclusion_text
        p = SimpleNamespace(title="Verma Masala", industry="Food Processing")
        text = _conclusion_text(p, {"revenue_y1": 48100000, "revenue_y5": 99500000,
                                    "pat_y5": 1e7, "avg_dscr": 2.1, "min_dscr": 1.6,
                                    "scale_flag": False})
        self.assertIn("financially viable", text)


class HeadlineFinanceTests(unittest.TestCase):

    def project(self, **kw):
        base = dict(id=1, title="Detailed Project Report for Verma Masala",
                    industry="Food Processing", sub_industry="Spices", country="India",
                    currency="INR", location="Jabalpur", promoter_name="Neha Verma",
                    promoter_experience="", project_description="", target_market="",
                    target_customers="", project_cost=10900000.0, own_contribution=4300000.0,
                    loan_amount=15600000.0, purpose="bank_loan", financial_format=None,
                    created_at=None)
        base.update(kw)
        return SimpleNamespace(**base)

    def test_cash_credit_is_split_out_of_the_loan(self):
        from routers.generation_router import _project_dict, _headline_finance
        p = self.project()
        self.assertEqual(_headline_finance(p, {}), (10900000.0, 4300000.0, 6600000.0))
        d = _project_dict(p, {})
        self.assertEqual(d["loan_amount"], 6600000.0)
        self.assertEqual(d["working_capital_facility"], 9000000.0)

    def test_a_loan_that_ties_is_untouched(self):
        from routers.generation_router import _project_dict
        d = _project_dict(self.project(loan_amount=6600000.0), {})
        self.assertEqual(d["loan_amount"], 6600000.0)
        self.assertNotIn("working_capital_facility", d)
        d = _project_dict(self.project(project_cost=None), {})
        self.assertEqual(d["loan_amount"], 15600000.0)    # no stated cost: as given

    def test_narrative_prompt(self):
        from routers.generation_router import _project_dict
        from services.financial_model_service import build_prompt
        d = _project_dict(self.project(), {})
        text = build_prompt(d, "bank_loan", "", user_instructions="Fix the title.")
        self.assertIn("BUSINESS: Verma Masala\n", text)
        self.assertIn("working_capital_facility=", text)
        self.assertIn("NOT part of the project cost", text)
        self.assertIn("APPLY THEM SILENTLY", text)
        self.assertIn("need reconciliation", text)        # the rule forbidding it
        plain = build_prompt(d, "bank_loan", "")
        self.assertNotIn("APPLY THEM SILENTLY", plain)


class SectionWriterPromptTests(unittest.TestCase):

    def test_business_model_and_exec_summary_prompts(self):
        from unittest import mock
        import agents.business_model_agent as bm
        seen = []
        with mock.patch.object(bm, "invoke_llm",
                               side_effect=lambda t, *a, **k: seen.append(t) or "word " * 600):
            p = {"title": "Detailed Project Report for Verma Masala", "loan_amount": 6600000,
                 "working_capital_facility": 9000000, "project_cost": 10900000,
                 "own_contribution": 4300000}
            bm.business_model_agent(p, {})
            bm.exec_summary_agent(p, {})
        self.assertEqual(len(seen), 2)
        for text in seen:
            self.assertIn("Business: Verma Masala\n", text)
            self.assertIn("outside the project cost", text)
            self.assertIn("a fall is a fall", text)
            self.assertIn("never mention an earlier draft", text)
            self.assertNotIn("{", text.split("FIGURES")[0][-200:])   # every slot filled

    def test_no_cash_credit_no_line(self):
        from unittest import mock
        import agents.business_model_agent as bm
        seen = []
        with mock.patch.object(bm, "invoke_llm", side_effect=lambda t, *a, **k: seen.append(t) or ""):
            bm.business_model_agent({"title": "Sai Dairy", "loan_amount": 5000000}, {})
        self.assertNotIn("cash credit) limit", seen[0].split("Explain")[0])


if __name__ == "__main__":
    unittest.main()
