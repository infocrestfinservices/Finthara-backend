"""#5 (Verma Masala, 10 Dec 2026): the cash-credit limit the client asks for.

The workbook drew the full Tandon MPBF as working-capital borrowing (₹95 L, ₹1.33 Cr,
₹1.62 Cr) against a ₹90 L cash credit applied for. migrate_cc_limit.py gave all eleven
CMA workbooks an input, Assumptions!C56, and capped Form_V_MPBF row 11 at it; a blank
limit is the old formula. reconcile_financing fills it from the client's figures.

No AI, no database, no LibreOffice.
Run: venv/Scripts/python.exe -m unittest tests.test_cc_limit
"""
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import openpyxl  # noqa: E402

import migrate_cc_limit as mig  # noqa: E402
from services import financing_reconciler as fr  # noqa: E402
from tests.test_capacity_reconcile import verma_answers, project, A  # noqa: E402

C56 = A + "C56"


class SplitTests(unittest.TestCase):

    def test_verma(self):
        self.assertEqual(fr.split_working_capital(10900000, 4300000, 15600000),
                         (6600000, 9000000))

    def test_no_split(self):
        self.assertEqual(fr.split_working_capital(10900000, 4300000, 6600000), (6600000, 0.0))
        self.assertEqual(fr.split_working_capital(10900000, 4300000, 6700000), (6700000, 0.0))
        self.assertEqual(fr.split_working_capital(None, 4300000, 15600000), (15600000, 0.0))
        self.assertEqual(fr.split_working_capital(10900000, None, 15600000), (15600000, 0.0))
        self.assertEqual(fr.split_working_capital(4000000, 5000000, 9000000), (9000000, 0.0))


class ReconcileTests(unittest.TestCase):

    def test_cash_credit_goes_to_the_limit_cell(self):
        out = fr.reconcile_financing(verma_answers(), project())
        self.assertEqual(out[A + "C8"], 6600000)
        self.assertEqual(out[C56], 9000000)

    def test_no_cash_credit_no_limit(self):
        a = verma_answers(**{C56: 123})               # a stale value is cleared
        out = fr.reconcile_financing(a, project(loan=6600000.0))
        self.assertNotIn(C56, out)

    def test_router_uses_the_same_rule(self):
        from types import SimpleNamespace
        from routers.generation_router import _working_capital_facility, _headline_finance
        p = SimpleNamespace(loan_amount=15600000.0, own_contribution=4300000.0,
                            project_cost=10900000.0)
        self.assertEqual(_working_capital_facility(p, {}), 9000000)
        self.assertEqual(_headline_finance(p, {})[2], 6600000)


class TemplateTests(unittest.TestCase):

    def test_every_template_carries_the_limit(self):
        for path in mig.templates():
            wb = openpyxl.load_workbook(path)
            a, v = wb["Assumptions"], wb["Form_V_MPBF"]
            self.assertEqual(a["B56"].value, mig.LABEL, path)
            self.assertIsNone(a["C56"].value, path)
            self.assertEqual(a["C56"].style_id, a["C54"].style_id, path)   # styled like row 54
            for col in "CDEFG":
                self.assertEqual(
                    v[f"{col}11"].value,
                    f"=IF(Assumptions!$C$56>0,MIN(Assumptions!$C$56,MAX(0,{col}10-{col}13)),"
                    f"MAX(0,{col}10-{col}13))", path)

    def test_migration_is_idempotent(self):
        for path in mig.templates():
            self.assertEqual(mig.migrate(path, None, dry_run=True), "already migrated")

    def test_migration_refuses_an_unexpected_layout(self):
        with self.assertRaises(ValueError):
            mig.migrate_form_v('<row r="11"><c r="C11"><f>C10*2</f></c></row>')
        with self.assertRaises(ValueError):
            mig.migrate_assumptions('<row r="56"><c r="B56"/></row>')

    def test_fill_writes_the_limit(self):
        from services.template_fill_service import fill_template
        data = fill_template("bank_loan", "bank_loan_cma", {C56: 9000000})
        a = openpyxl.load_workbook(io.BytesIO(data))["Assumptions"]
        self.assertEqual(a["C56"].value, 9000000)
        self.assertEqual(a["B56"].value, mig.LABEL)

    def test_key_assumptions_show_the_limit(self):
        from services import financial_summary_service as fs
        from tests.test_word_report_fixes import verma_workbook
        w = openpyxl.load_workbook(io.BytesIO(verma_workbook()))
        w["Assumptions"]["C56"] = 9000000
        buf = io.BytesIO()
        w.save(buf)
        rows = dict(fs.extract_key_assumptions(buf.getvalue()))
        self.assertEqual(rows[mig.LABEL], "9,000,000")


if __name__ == "__main__":
    unittest.main()
