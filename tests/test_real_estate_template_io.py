import datetime as dt
import os
import sys
import tempfile
import unittest

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

from openpyxl import load_workbook  # noqa: E402
from services import real_estate_template_io as t  # noqa: E402

HAVE_TEMPLATE = os.path.isfile(t.TEMPLATE_PATH)


def _have_soffice():
    try:
        from services import recalc_service
        return recalc_service.libreoffice_available()
    except Exception:
        return False


HAVE_SOFFICE = _have_soffice()


def sample(**over):
    v = {
        "project_name": "Green Heights", "location": "Pune",
        "start_date": dt.datetime(2026, 12, 1), "land_area_sqft": 43560,
        "unit_mix": [
            {"name": "2 BHK", "units": 60, "size_sqft": 900, "price_per_sqft": 6000},
            {"name": "3 BHK", "units": 40, "size_sqft": 1150, "price_per_sqft": 6200},
        ],
        "price_escalation": 0.07, "other_income_pct": 0.03,
        "launch_month": 4, "sales_period_months": 30, "sales_velocity_per_month": 4,
        "land_cost": 150_000_000, "construction_cost_per_sqft": 2500,
        "approvals_cost": 20_000_000, "design_fees_pct": 0.05, "contingency_pct": 0.05,
        "construction_start_month": 6, "construction_months": 36,
        "marketing_pct": 0.03, "brokerage_pct": 0.02,
        "admin_per_month": 300_000, "salaries_per_month": 500_000,
        "collect_at_booking": 0.10, "collect_during_construction": 0.70,
        "collect_at_possession": 0.20,
        "debt": 100_000_000, "interest_rate": 0.105,
        "loan_drawdown_month": 6, "loan_repayment_month": 48,
        "equity": 200_000_000, "tax_rate": 0.2517, "discount_rate": 0.12,
    }
    v.update(over)
    return v


SEVEN_TYPES = [
    {"name": "1 BHK", "units": 20, "size_sqft": 600, "price_per_sqft": 5800},
    {"name": "2 BHK", "units": 40, "size_sqft": 900, "price_per_sqft": 6000},
    {"name": "3 BHK", "units": 25, "size_sqft": 1150, "price_per_sqft": 6200},
    {"name": "4 BHK", "units": 8, "size_sqft": 1600, "price_per_sqft": 6500},
    {"name": "Penthouse", "units": 2, "size_sqft": 3000, "price_per_sqft": 8000},
    {"name": "Studio", "units": 10, "size_sqft": 400, "price_per_sqft": 5500},
    {"name": "Duplex", "units": 4, "size_sqft": 2200, "price_per_sqft": 7000},
]


def flat(**over):
    """sample() with the unit mix resolved into the three model inputs."""
    v = sample()
    v.update(t.unit_mix_to_inputs(v.pop("unit_mix")))
    v.update(over)
    return v


class UnitMixTests(unittest.TestCase):
    def test_blended_price_is_area_weighted(self):
        r = t.unit_mix_to_inputs(sample()["unit_mix"])
        self.assertEqual(r["total_units"], 100)
        self.assertEqual(r["saleable_area_sqft"], 100_000)
        self.assertAlmostEqual(r["base_price_per_sqft"], 6092.0)

    def test_rejects_too_many_or_bad_rows(self):
        row = {"units": 1, "size_sqft": 500, "price_per_sqft": 5000}
        for bad in ([], [row] * (t.MAX_UNIT_TYPES + 1), [{"units": 2}],
                    [dict(row, units=1.5)], [dict(row, price_per_sqft=0)]):
            with self.assertRaises(ValueError, msg=str(bad)):
                t.unit_mix_to_inputs(bad)

    def test_more_than_four_types_are_accepted(self):
        r = t.unit_mix_to_inputs(SEVEN_TYPES)
        self.assertEqual(r["total_units"], sum(x["units"] for x in SEVEN_TYPES))

    def test_display_folds_extra_types_into_others_keeping_totals(self):
        rows = t.display_unit_mix(SEVEN_TYPES)
        self.assertEqual(len(rows), 4)
        self.assertEqual([x["name"] for x in rows[:3]], ["1 BHK", "2 BHK", "3 BHK"])
        self.assertEqual(rows[3]["name"], "Others (4 types)")
        value = lambda xs: sum(x["units"] * x["size_sqft"] * x["price_per_sqft"] for x in xs)  # noqa: E731
        self.assertAlmostEqual(value(rows), value(SEVEN_TYPES), delta=1)
        self.assertEqual(sum(x["units"] for x in rows), sum(x["units"] for x in SEVEN_TYPES))
        self.assertEqual(t.unit_mix_to_inputs(rows), t.unit_mix_to_inputs(SEVEN_TYPES))

    def test_four_or_fewer_types_are_shown_as_given(self):
        mix = sample()["unit_mix"]
        self.assertEqual(t.display_unit_mix(mix), mix)


class ValidationTests(unittest.TestCase):
    def test_good_sample_passes(self):
        t.validate(flat())
        t.validate(sample(), allow_missing=True)

    def test_rejects_whole_percent_and_bad_types(self):
        for bad in ({"tax_rate": 25}, {"debt": -1}, {"oops": 1}, {"project_name": ""},
                    {"start_date": "2026-12-01"}, {"launch_month": 61},
                    {"construction_months": 2.5}, {"land_cost": "lots"},
                    {"upside_price_change": 5}):
            with self.assertRaises(ValueError, msg=str(bad)):
                t.validate(flat(**bad))

    def test_collection_must_total_100_percent(self):
        with self.assertRaises(ValueError):
            t.validate(flat(collect_at_possession=0.30))

    def test_construction_must_finish_inside_60_months(self):
        with self.assertRaises(ValueError):
            t.validate(flat(construction_start_month=30, construction_months=36))

    def test_loan_repayment_after_drawdown(self):
        with self.assertRaises(ValueError):
            t.validate(flat(loan_drawdown_month=20, loan_repayment_month=10))
        t.validate(flat(debt=0, loan_drawdown_month=0, loan_repayment_month=0))

    def test_missing_inputs_are_reported(self):
        v = flat(); del v["equity"]
        self.assertEqual(t.missing_inputs(v), ["equity"])
        with self.assertRaises(ValueError):
            t.validate(v)


@unittest.skipUnless(HAVE_TEMPLATE, "template not found")
class WorkbookTests(unittest.TestCase):
    def test_every_input_cell_exists_and_is_not_a_formula(self):
        wb = load_workbook(t.TEMPLATE_PATH)
        for key, (sheet, cell, _) in t.INPUTS.items():
            val = wb[sheet][cell].value
            self.assertFalse(isinstance(val, str) and val.startswith("="), key)

    def test_every_output_points_at_a_formula(self):
        wb = load_workbook(t.TEMPLATE_PATH)
        for name, (sheet, where) in t.OUTPUTS.items():
            cell = (f"C{where}" if isinstance(where, int)
                    else where.split(":")[0])
            self.assertTrue(str(wb[sheet][cell].value).startswith("="), name)

    def test_fill_writes_inputs_and_unit_mix_and_keeps_formulas(self):
        with tempfile.TemporaryDirectory() as d:
            out = t.fill_inputs(sample(), os.path.join(d, "x.xlsx"))
            ws = load_workbook(out)["Assumptions"]
            self.assertEqual(ws["C5"].value, "Green Heights")
            self.assertEqual(ws["C13"].value, 100)
            self.assertEqual(ws["C12"].value, 100_000)
            self.assertAlmostEqual(ws["C25"].value, 6092.0)
            self.assertEqual(ws["A18"].value, "2 BHK")
            self.assertEqual(ws["C19"].value, 40)
            self.assertTrue(str(ws["C66"].value).startswith("="))
            sc = load_workbook(out)["Scenario"]
            self.assertEqual(sc["C6"].value, 0.10)          # default scenario applied

    def test_fill_with_seven_types_uses_others_row_and_same_model_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            out = t.fill_inputs(sample(unit_mix=SEVEN_TYPES), os.path.join(d, "x.xlsx"))
            ws = load_workbook(out)["Assumptions"]
            want = t.unit_mix_to_inputs(SEVEN_TYPES)
            self.assertEqual(ws["C13"].value, want["total_units"])
            self.assertAlmostEqual(ws["C12"].value, want["saleable_area_sqft"])
            self.assertAlmostEqual(ws["C25"].value, want["base_price_per_sqft"])
            self.assertEqual(ws["A20"].value, "3 BHK")
            self.assertEqual(ws["A21"].value, "Others (4 types)")
            self.assertEqual(ws["C21"].value, 24)
            self.assertEqual(ws["F21"].value, "=C21*D21*E21")    # formulas untouched
            self.assertEqual(ws["C22"].value, "=SUM(C18:C21)")

    def test_template_itself_is_never_modified(self):
        before = os.path.getmtime(t.TEMPLATE_PATH)
        with tempfile.TemporaryDirectory() as d:
            t.fill_inputs(sample(), os.path.join(d, "x.xlsx"))
        self.assertEqual(os.path.getmtime(t.TEMPLATE_PATH), before)

    @unittest.skipUnless(HAVE_SOFFICE, "needs LibreOffice")
    def test_end_to_end_numbers_reconcile(self):
        with tempfile.TemporaryDirectory() as d:
            p = t.fill_inputs(sample(), os.path.join(d, "a.xlsx"))
            t.recalculate(p)
            o = t.read_outputs(p)
            self.assertEqual(t.sanity_problems(o), [])
            self.assertEqual(o["units_sold"], 100)
            self.assertAlmostEqual(o["total_development_cost"], 445_000_000, delta=1)
            self.assertAlmostEqual(o["total_collections"], o["total_revenue"], delta=1)
            self.assertAlmostEqual(o["closing_debt"], 0, delta=1)
            self.assertEqual(o["possession_month"], 42)
            self.assertEqual(len(o["closing_cash_monthly"]), 60)


if __name__ == "__main__":
    unittest.main()
