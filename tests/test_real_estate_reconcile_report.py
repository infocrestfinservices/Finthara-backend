import datetime as dt
import os
import sys
import unittest

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

from services import real_estate_reconcile as rr  # noqa: E402
from services import real_estate_report as rep  # noqa: E402

# A recalculated sample (Green Heights) can be pointed at with RE_RECALC_SAMPLE to run
# the report-reader tests; without it they are skipped (no LibreOffice on dev machines).
RECALC = os.environ.get("RE_RECALC_SAMPLE", "")


def chat_answers(**over):
    """What the Real Estate chat sends: loose, human-typed values."""
    a = {
        "project_name": "Green Heights", "location": "Pune",
        "unit_mix": [
            {"name": "2 BHK", "units": 60, "size_sqft": "900", "price_per_sqft": "₹6,000"},
            {"name": "3 BHK", "units": "40", "size_sqft": 1150, "price_per_sqft": 6200},
        ],
        "land_area_sqft": "43,560", "land_cost": "15 crore",
        "construction_cost_per_sqft": 2500, "construction_months": "36 months",
        "construction_start_month": 6, "own_contribution": "20 cr",
        "loan_amount": "10 crore", "interest_rate": "10.5%",
        "admin_per_month": "3 lakh", "salaries_per_month": "5 lakh",
    }
    a.update(over)
    return a


class ReaderTests(unittest.TestCase):
    def test_money(self):
        for raw, want in (("15 crore", 15e7), ("2.5cr", 2.5e7), ("50 lakh", 5e6),
                          ("₹ 45,000", 45000), ("3 lakh a month", 3e5), (1200, 1200),
                          ("45k", 45000), ("Rs. 6,000/-", 6000)):
            self.assertAlmostEqual(rr.money(raw), want, msg=raw)
        self.assertIsNone(rr.money("not sure"))
        self.assertIsNone(rr.money(True))

    def test_fraction(self):
        for raw, want in (("10.5%", 0.105), (25, 0.25), (0.07, 0.07), ("7", 0.07),
                          ("0.5%", 0.005)):
            self.assertAlmostEqual(rr.fraction(raw), want, msg=raw)

    def test_whole_and_dates(self):
        self.assertEqual(rr.whole("36 months"), 36)
        self.assertEqual(rr.whole("3 years"), 36)
        self.assertEqual(rr.start_date("Jan 2027"), dt.datetime(2027, 1, 1))
        self.assertEqual(rr.start_date("2027-03-15"), dt.datetime(2027, 3, 1))


class ReconcileTests(unittest.TestCase):
    def test_full_answers_reconcile_cleanly(self):
        r = rr.reconcile(chat_answers(), today=dt.date(2026, 11, 16))
        self.assertEqual(r["missing"], [])
        self.assertEqual(r["errors"], [])
        v = r["values"]
        self.assertEqual(v["land_cost"], 150_000_000)
        self.assertEqual(v["equity"], 200_000_000)
        self.assertEqual(v["debt"], 100_000_000)
        self.assertAlmostEqual(v["interest_rate"], 0.105)
        self.assertEqual(v["construction_months"], 36)
        self.assertEqual(v["start_date"], dt.datetime(2026, 12, 1))
        self.assertEqual(v["unit_mix"][0]["price_per_sqft"], 6000)

    def test_defaults_are_recorded_as_assumed(self):
        r = rr.reconcile(chat_answers(), today=dt.date(2026, 11, 16))
        labels = {lbl: src for lbl, _, src in r["assumed"]}
        self.assertIn("Selling-price escalation a year", labels)
        self.assertIn("Assumption Sheet", labels["Corporate tax rate"])
        self.assertIn("Collected at booking", labels)
        self.assertIn("Approvals & permits (₹)", labels)
        # derived timing
        v = r["values"]
        self.assertEqual(v["launch_month"], 6)
        self.assertEqual(v["loan_drawdown_month"], 6)
        self.assertEqual(v["loan_repayment_month"], 48)      # possession 42 + 6
        self.assertEqual(v["sales_period_months"], 48)       # 36 + 12
        self.assertEqual(v["sales_velocity_per_month"], 3)   # ceil(100 / 48)
        self.assertEqual(v["approvals_cost"], 7_500_000)     # 3% of 1 lakh sq ft x 2500

    def test_collection_plan_given_as_percent_is_used(self):
        r = rr.reconcile(chat_answers(collect_at_booking=20, collect_during_construction=60,
                                      collect_at_possession=20))
        self.assertAlmostEqual(r["values"]["collect_at_booking"], 0.20)
        self.assertNotIn("Collected at booking", [x[0] for x in r["assumed"]])

    def test_collection_plan_not_adding_to_100_falls_back_to_default(self):
        r = rr.reconcile(chat_answers(collect_at_booking=20, collect_during_construction=50,
                                      collect_at_possession=20))
        self.assertAlmostEqual(r["values"]["collect_at_booking"], 0.10)
        self.assertEqual(r["errors"], [])

    def test_totals_instead_of_unit_mix(self):
        a = chat_answers(total_units=100, saleable_area_sqft=100000, price_per_sqft=6100)
        del a["unit_mix"]
        r = rr.reconcile(a)
        self.assertEqual(r["missing"], [])
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["values"]["base_price_per_sqft"], 6100)

    def test_no_loan_means_no_loan_months(self):
        r = rr.reconcile(chat_answers(loan_amount=0))
        v = r["values"]
        self.assertEqual((v["debt"], v["loan_drawdown_month"], v["loan_repayment_month"]),
                         (0.0, 0, 0))
        self.assertEqual(r["errors"], [])

    def test_missing_required_answers_are_listed(self):
        a = chat_answers()
        for k in ("land_cost", "own_contribution", "unit_mix"):
            del a[k]
        r = rr.reconcile(a)
        self.assertIn("land_cost", r["missing"])
        self.assertIn("own_contribution", r["missing"])
        self.assertTrue(any(m.startswith("unit_mix") for m in r["missing"]))

    def test_equity_from_project_column(self):
        class P:
            title, location, own_contribution, loan_amount = "X", "Pune", 200_000_000, 0
        a = chat_answers()
        del a["own_contribution"], a["loan_amount"]
        r = rr.reconcile(a, P())
        self.assertEqual(r["values"]["equity"], 200_000_000)
        self.assertEqual(r["values"]["debt"], 0.0)

    def test_seven_unit_types_reconcile_cleanly(self):
        mix = [{"name": f"Type {i}", "units": 10, "size_sqft": 800 + 100 * i,
                "price_per_sqft": "₹6,000"} for i in range(7)]
        r = rr.reconcile(chat_answers(unit_mix=mix))
        self.assertEqual((r["missing"], r["errors"]), ([], []))
        self.assertEqual(len(r["values"]["unit_mix"]), 7)

    def test_construction_past_60_months_is_an_error(self):
        r = rr.reconcile(chat_answers(construction_start_month=30, construction_months=40))
        self.assertTrue(r["errors"])


class ContractorTests(unittest.TestCase):
    def test_developer_passes_and_contractor_is_stopped(self):
        for bm in ("developer", "Developer - build and sell", "", None):
            r = rr.reconcile(chat_answers(business_model=bm))
            self.assertEqual(r["errors"], [], bm)
        for bm in ("contractor", "Theke pe construction", "EPC contract"):
            r = rr.reconcile(chat_answers(business_model=bm))
            self.assertIn(rr.CONTRACTOR_MESSAGE, r["errors"], bm)


class BankVerdictTests(unittest.TestCase):
    k = {"total_revenue": 683e6, "total_development_cost": 445e6,
                "net_profit": 78e6, "profit_margin": 0.114, "project_irr": 0.198,
                            "lowest_cash_balance": 2.5e7, "lowest_cash_month": 5}
    c = {"loan_amount": 1e8, "repayment_month": 48, "repayment_cover": 4.0,
         "interest_cover": 4.7, "loan_to_cost": 0.23}

    def tier(self, k=None, **cover):
        return rep.bank_verdict({**self.k, **(k or {})}, {**self.c, **cover})[0]

    def test_tiers(self):
        self.assertEqual(self.tier(), "STRONG")
        self.assertEqual(self.tier(repayment_cover=1.3), "ACCEPTABLE")
        self.assertEqual(self.tier(loan_to_cost=0.65), "ACCEPTABLE")
        self.assertEqual(self.tier(repayment_cover=1.1), "WEAK")
        self.assertEqual(self.tier(interest_cover=1.5), "WEAK")
        self.assertEqual(self.tier(repayment_cover=0.9), "NOT BANKABLE")
        self.assertEqual(self.tier({"net_profit": -1}), "NOT BANKABLE")
        self.assertEqual(self.tier({"lowest_cash_balance": -1e6}), "NOT BANKABLE")
        self.assertEqual(self.tier({"profit_margin": 0.7}), "REVIEW REQUIRED")
        self.assertEqual(self.tier(loan_amount=0), "NO LOAN")
        self.assertIsNone(rep.bank_verdict({}, {}))


class VerdictTests(unittest.TestCase):
    base = {"total_revenue": 683e6, "total_development_cost": 445e6, "net_profit": 78e6,
            "profit_margin": 0.114, "project_irr": 0.198, "lowest_cash_balance": 2.5e7,
            "lowest_cash_month": 5}

    def tier(self, **over):
        return rep.verdict({**self.base, **over})[0]

    def test_tiers(self):
        self.assertEqual(self.tier(), "VIABLE")
        self.assertEqual(self.tier(profit_margin=0.2), "STRONG")
        self.assertEqual(self.tier(project_irr=0.08), "MARGINAL")
        self.assertEqual(self.tier(net_profit=-1), "NOT VIABLE")
        self.assertEqual(self.tier(lowest_cash_balance=-5e6), "FUNDING GAP")
        self.assertEqual(self.tier(profit_margin=0.7), "REVIEW REQUIRED")
        self.assertIsNone(rep.verdict({}))


class LimitationsTests(unittest.TestCase):
    def test_five_notes_without_a_workbook(self):
        notes = rep.limitations()
        self.assertEqual(len(notes), 5)
        self.assertIn("possession", notes[0])
        self.assertIn("once a year", notes[1])
        self.assertIn("SALEABLE", notes[4])


@unittest.skipUnless(os.path.isfile(RECALC), "set RE_RECALC_SAMPLE to a recalculated sample")
class ReportReaderTests(unittest.TestCase):
    def setUp(self):
        with open(RECALC, "rb") as f:
            self.data = f.read()

    def test_headline_and_checks(self):
        k = rep.headline_kpis(self.data)
        self.assertGreater(k["total_revenue"], 0)
        self.assertEqual(k["units_sold"], 100)
        checks = rep.consistency_checks(self.data)
        self.assertTrue(all(c["ok"] for c in checks), checks)

    def test_tables_add_up_to_the_workbook_totals(self):
        tables = {t["key"]: t for t in rep.statement_tables(self.data)}
        k = rep.headline_kpis(self.data)
        rev = dict((lbl, v) for lbl, v, _ in tables["re_pnl"]["rows"])["Revenue"]
        self.assertAlmostEqual(sum(x or 0 for x in rev), k["total_revenue"], delta=1)
        cost = dict((lbl, v) for lbl, v, _ in tables["re_cost"]["rows"])["Total development cost"]
        self.assertAlmostEqual(sum(x or 0 for x in cost), k["total_development_cost"], delta=1)
        self.assertIn("re_scenario", tables)

    def test_summary_and_assumptions(self):
        s = rep.financial_summary(self.data)
        self.assertEqual(len(s["years"]), 5)
        rows = rep.key_assumptions(self.data, [("Corporate tax rate", "25.17%", "Assumption Sheet")])
        labels = [r[0] for r in rows]
        self.assertIn("Corporate tax rate (assumed: Assumption Sheet)", labels)
        self.assertIn("A. PROJECT", labels)

    def test_limitations_name_possession_and_overhead_end(self):
        notes = rep.limitations(self.data)
        self.assertEqual(len(notes), 5)
        self.assertIn("month 42 here", notes[0])     # possession
        self.assertIn("month 42 here", notes[2])     # overheads stop (last sale is month 39)

    def test_loan_cover_matches_the_cash_flow(self):
        c = rep.loan_cover(self.data)
        k = rep.headline_kpis(self.data)
        self.assertGreater(c["loan_amount"], 0)
        self.assertAlmostEqual(c["loan_repaid"], c["loan_amount"], delta=1)
        self.assertAlmostEqual(c["total_interest"], k["total_interest"], delta=1)
        self.assertLess(c["drawdown_month"], c["repayment_month"])
        self.assertAlmostEqual(c["closing_loan"], 0, delta=1)
        self.assertGreater(c["repayment_cover"], 1)
        self.assertAlmostEqual(c["loan_to_cost"],
                               c["loan_amount"] / k["total_development_cost"])

    def test_monthly_table_has_60_months_that_add_up(self):
        t = rep.monthly_cash_table(self.data)
        self.assertEqual(len(t["rows"]), 61)                  # 60 months + Total
        self.assertTrue(t["rows"][0][0].startswith("M1 ("))
        months, total = t["rows"][:60], t["rows"][60][1]
        col = t["columns"].index
        self.assertEqual(sum(r[1][col("Units sold")] for r in months),
                         rep.headline_kpis(self.data)["units_sold"])
        net = sum(r[1][col("Net cash flow")] for r in months)
        self.assertAlmostEqual(net, months[-1][1][col("Closing cash")], delta=1)
        self.assertAlmostEqual(total[col("Net cash flow")], net, delta=1)
        low = t["lowest_cash_row"]
        self.assertEqual(months[low][1][col("Closing cash")],
                         min(r[1][col("Closing cash")] for r in months))

    def test_bank_loan_view_bundles_everything(self):
        v = rep.bank_loan_view(self.data)
        self.assertIn("month by month", v["note"])
        self.assertEqual(v["tables"][0]["key"], "re_monthly_cash")
        self.assertEqual(v["tables"][1]["key"], "re_loan")
        self.assertEqual(len(v["limitations"]), 5)
        self.assertIsNotNone(v["verdict"])

    def test_assumptions_list_every_unit_type_when_given(self):
        mix = [{"name": n, "units": 10, "size_sqft": 900, "price_per_sqft": 6000}
               for n in ("1 BHK", "2 BHK", "3 BHK", "4 BHK", "Studio", "Duplex")]
        labels = [r[0] for r in rep.key_assumptions(self.data, unit_mix=mix)]
        for n in ("1 BHK", "Studio", "Duplex"):
            self.assertTrue(any(lbl.startswith(n + " —") for lbl in labels), n)


class IrrGuardTests(unittest.TestCase):
    """The Residential template writes =IFERROR(IRR(...),0): a 0 there is "no IRR", not a
    0% return, and must never drive the verdict."""
    BASE = {"total_revenue": 100.0, "total_development_cost": 80.0, "net_profit": 12.0,
            "lowest_cash_balance": 5.0}

    def test_no_irr_is_judged_on_margin_and_says_so(self):
        for margin, tier in ((0.20, "STRONG"), (0.10, "VIABLE"), (0.05, "MARGINAL")):
            t, why = rep.verdict({**self.BASE, "profit_margin": margin, "project_irr": None})
            self.assertEqual(t, tier)
            self.assertIn("could not be calculated", why)
            self.assertNotIn("IRR 0.0%", why)

    def test_a_real_irr_is_still_used(self):
        t, why = rep.verdict({**self.BASE, "profit_margin": 0.20, "project_irr": 0.10})
        self.assertEqual(t, "MARGINAL")
        self.assertIn("project IRR 10.0%", why)

    @unittest.skipUnless(os.path.isfile(RECALC), "set RE_RECALC_SAMPLE to a recalculated sample")
    def test_workbook_zero_irr_reads_as_unavailable(self):
        import io
        from openpyxl import load_workbook
        wb = load_workbook(RECALC, data_only=True)
        self.assertNotEqual(wb["Valuation"]["B25"].value, 0)
        wb["Valuation"]["B25"].value = 0
        wb["Valuation"]["B27"].value = 0
        buf = io.BytesIO()
        wb.save(buf)
        k = rep.headline_kpis(buf.getvalue())
        self.assertIsNone(k["project_irr"])
        self.assertIsNone(k["equity_irr"])
        self.assertTrue(k["project_irr_unavailable"])
        self.assertIn("could not be calculated", rep.verdict(k)[1])
        k2 = rep.headline_kpis(open(RECALC, "rb").read())
        self.assertIsInstance(k2["project_irr"], float)
        self.assertFalse(k2["project_irr_unavailable"])


@unittest.skipUnless(os.path.isfile(RECALC), "set RE_RECALC_SAMPLE to a recalculated sample")
class CorrectedTemplateTests(unittest.TestCase):
    """The 12 points fixed in the Residential template on 28 Nov 2026."""

    def setUp(self):
        from openpyxl import load_workbook
        self.wb = load_workbook(RECALC, data_only=True)

    def row(self, sheet, r):
        return [self.wb[sheet].cell(r, c).value or 0 for c in range(3, 63)]

    def test_statements_hold_together(self):
        self.assertTrue(all(abs(x) < 1 for x in self.row("BalanceSheet", 18)))
        self.assertGreaterEqual(min(self.row("BalanceSheet", 10)), -1)      # inventory
        self.assertGreaterEqual(min(self.row("CashFlow", 28)), -1)          # cash

    def test_revenue_at_possession_and_yearly_tax(self):
        a, p = self.wb["Assumptions"], self.wb["P&L"]
        rev = self.row("P&L", 8)
        first = next(i + 1 for i, x in enumerate(rev) if x)
        self.assertEqual(first, a["C66"].value)
        self.assertAlmostEqual(p["B23"].value, a["C63"].value * p["B22"].value, delta=1)
        self.assertTrue(all(x == 0 for i, x in enumerate(self.row("P&L", 23)) if (i + 1) % 12))

    def test_totals_ratios_and_returns(self):
        a, p, v, sc = (self.wb[s] for s in ("Assumptions", "P&L", "Valuation", "Scenario"))
        self.assertAlmostEqual(p["B11"].value, p["B10"].value / p["B8"].value)
        self.assertAlmostEqual(p["B26"].value, p["B24"].value / p["B8"].value)
        self.assertAlmostEqual(v["B23"].value, p["B24"].value / self.wb["Construction"]["B15"].value)
        self.assertNotAlmostEqual(v["B23"].value, v["B22"].value)
        self.assertAlmostEqual(sc["B17"].value, v["B21"].value, places=6)   # base ROE matches
        self.assertGreater(v["B27"].value, 0.1)                            # equity IRR
        self.assertEqual(a["C8"].value, 60)
        self.assertEqual(self.wb["Timeline"]["C5"].value.day, 31)          # month end

    def test_overheads_and_payouts_follow_the_project(self):
        a, cf = self.wb["Assumptions"], self.wb["CashFlow"]
        end = a["C67"].value
        admin = self.row("OpEx", 10)
        self.assertTrue(all(x == 0 for x in admin[int(end):]))
        pay = self.row("CashFlow", 30)
        first = next(i + 1 for i, x in enumerate(pay) if x)
        self.assertGreaterEqual(first, max(a["C66"].value, end, a["C59"].value))

    def test_repayment_cover_counts_cash_before_any_payout(self):
        c = rep.loan_cover(open(RECALC, "rb").read())
        self.assertGreater(c["repayment_cover"], 1.5)


if __name__ == "__main__":
    unittest.main()
