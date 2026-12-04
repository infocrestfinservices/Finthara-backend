"""Commercial real estate (inside Bank Loan -> Real Estate): template I/O, reconcile, report,
routing and the generation track.

No LibreOffice, no AI, no live database. The report / generation tests need a workbook
already calculated by Excel: point CO_RECALC_SAMPLE at one (they are skipped without it)."""

import datetime as dt
import io
import importlib
import json
import os
import shutil
import sys
import tempfile
import unittest

os.environ["DATABASE_URL"] = "sqlite://"
for _k in ("DEEPSEEK_API_KEY", "HEAVY_API_KEY", "OPENAI_API_KEY"):
    os.environ[_k] = "test-dummy"
for _k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
    os.environ[_k] = "http://127.0.0.1:9"
os.environ.pop("REAL_ESTATE_ENABLED", None)

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

from openpyxl import load_workbook  # noqa: E402

from services import commercial_reconcile as cr  # noqa: E402
from services import commercial_report as crep  # noqa: E402
from services import commercial_template_io as cio  # noqa: E402
from services import real_estate_bank_loan as rebl  # noqa: E402

RECALC = os.environ.get("CO_RECALC_SAMPLE", "")


def answers(**over):
    """What the Real Estate chat sends for a commercial project: loose, human-typed."""
    a = {"real_estate_model": "residential", "property_segment": "commercial",
         "business_model": "developer", "project_name": "Skyline Business Park",
         "location": "Pune", "built_up_area_sqft": "2 lakh", "land_cost": "20 crore",
         "construction_cost_per_sqft": 3000, "construction_months": "2 years",
         "leaseup_months": 12,
         "space_mix": [{"name": "Office", "share_pct": "70%", "rent_per_sqft_month": 80,
                        "cam_per_sqft_month": 10},
                       {"name": "Retail", "share_pct": 30, "rent_per_sqft_month": "₹120",
                        "cam_per_sqft_month": 15}],
         "loan_amount": "58.58 crore", "interest_rate": "10.5%",
         "loan_tenure_months": "10 years", "own_contribution": "39 crore"}
    a.update(over)
    return a


class Switch:
    def __init__(self, on):
        self.on = on

    def __enter__(self):
        self.old = os.environ.get(rebl.SWITCH)
        os.environ.pop(rebl.SWITCH, None)
        if self.on:
            os.environ[rebl.SWITCH] = "1"

    def __exit__(self, *exc):
        os.environ.pop(rebl.SWITCH, None)
        if self.old is not None:
            os.environ[rebl.SWITCH] = self.old


class TemplateTests(unittest.TestCase):
    def test_every_input_cell_is_an_input_and_every_output_a_formula(self):
        wb = load_workbook(cio.TEMPLATE_PATH)
        for k, (sheet, cell, _) in cio.INPUTS.items():
            v = wb[sheet][cell].value
            self.assertFalse(isinstance(v, str) and v.startswith("="), k)
        for row in cio.SPACE_ROWS:
            for col in "CDE":
                v = wb["Assumptions"][f"{col}{row}"].value
                self.assertFalse(isinstance(v, str) and str(v).startswith("="), f"{col}{row}")
        for k, (sheet, cell) in cio.OUTPUTS.items():
            self.assertTrue(str(wb[sheet][cell].value).startswith("="), k)

    def test_fill_writes_inputs_mix_and_a_zero_buffer_and_keeps_formulas(self):
        r = cr.reconcile(answers(), today=dt.date(2026, 11, 25))
        before = os.path.getmtime(cio.TEMPLATE_PATH)
        with tempfile.TemporaryDirectory() as d:
            out = cio.fill_inputs(dict(r["values"], min_cash_buffer=5_000_000),
                                  os.path.join(d, "c.xlsx"))
            a = load_workbook(out)["Assumptions"]
            self.assertEqual(a["C6"].value, 200_000)
            self.assertEqual(a["C59"].value, 0.0)              # buffer always 0
            self.assertEqual((a["B32"].value, a["C32"].value, a["D32"].value),
                             ("Office", 0.7, 80))
            self.assertEqual(a["B33"].value, "Retail")
            self.assertIsNone(a["C34"].value)
            self.assertEqual(a["C78"].value, 1.5)
            self.assertTrue(str(a["C37"].value).startswith("="))
        self.assertEqual(os.path.getmtime(cio.TEMPLATE_PATH), before)

    def test_more_than_four_space_types_fold_into_others_keeping_the_averages(self):
        mix = [{"name": n, "share": s, "rent": rt, "cam": c} for n, s, rt, c in (
            ("Office", 0.4, 80, 10), ("Retail", 0.2, 120, 15), ("Warehouse", 0.2, 30, 3),
            ("Food court", 0.1, 150, 20), ("Kiosk", 0.05, 200, 25), ("Parking", 0.05, 10, 0))]
        rows = cio.display_space_mix(mix)
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[3]["name"], "Others (3 types)")
        self.assertEqual(cio.space_mix_totals(rows), cio.space_mix_totals(mix))

    def test_validation_catches_bad_values(self):
        with self.assertRaises(ValueError) as cm:
            cio.validate({"loan_to_cost": 1.2, "construction_months": 50, "leaseup_months": 20,
                          "space_mix": [{"name": "x", "share": 0.5, "rent": 50}]},
                         allow_missing=True)
        msg = str(cm.exception)
        self.assertIn("loan_to_cost", msg)
        self.assertIn("lease-up", msg)
        self.assertIn("100%", msg)


class ReconcileTests(unittest.TestCase):
    def test_chat_answers_reconcile_cleanly(self):
        r = cr.reconcile(answers(), today=dt.date(2026, 11, 25))
        self.assertEqual((r["missing"], r["errors"]), ([], []))
        v = r["values"]
        self.assertEqual(v["built_up_area_sqft"], 200_000)
        self.assertEqual(v["land_cost"], 200_000_000)
        self.assertEqual(v["construction_months"], 24)
        self.assertEqual(v["loan_tenure_months"], 120)
        self.assertAlmostEqual(v["space_mix"][0]["share"], 0.7)
        self.assertEqual(v["start_date"], dt.datetime(2026, 12, 1))
        labels = {x[0]: x[2] for x in r["assumed"]}
        self.assertIn("Assumption Sheet", labels["Occupancy when full"])
        self.assertIn("worked out from", labels["Loan-to-cost"])
        self.assertNotIn("min_cash_buffer", v)

    def test_capitalised_interest_replays_the_workbook_exactly(self):
        # Excel-calculated on the corrected template: C26 = 98,349,580.54 at 60% LTC.
        v = dict(construction_months=24, interest_reserve_months=6, moratorium_months=12,
                 built_up_area_sqft=200000, hard_cost_per_sqft=3000, soft_cost_pct=0.08,
                 contingency_pct=0.05, interest_rate=0.105, land_cost=200000000)
        self.assertAlmostEqual(cr._capitalised_interest(0.6, v), 98349580.53916112, delta=0.01)
        loan = 0.6 * (cr.base_cost(v) + cr._capitalised_interest(0.6, v))
        self.assertAlmostEqual(cr.loan_to_cost_for(loan, v), 0.6, places=9)

    def test_loan_bigger_than_the_project_is_an_error_and_no_loan_is_fine(self):
        self.assertTrue(cr.reconcile(answers(loan_amount="500 crore"))["errors"])
        r = cr.reconcile(answers(loan_amount=0))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["values"]["loan_to_cost"], 0.0)

    def test_space_mix_from_areas_or_a_single_rent(self):
        r = cr.reconcile(answers(space_mix=[
            {"name": "Office", "area_sqft": "1,00,000", "rent_per_sqft_month": 80},
            {"name": "Shops", "area_sqft": 50000, "rent_per_sqft_month": 120}]))
        self.assertAlmostEqual(r["values"]["space_mix"][0]["share"], 2 / 3)
        a = answers(rent_per_sqft_month=90, cam_per_sqft_month=12)
        del a["space_mix"]
        r = cr.reconcile(a)
        self.assertEqual(r["values"]["space_mix"][0]["share"], 1.0)
        self.assertEqual(r["errors"], [])

    def test_shares_not_adding_to_100_and_missing_answers_are_reported(self):
        r = cr.reconcile(answers(space_mix=[{"name": "A", "share_pct": 50,
                                              "rent_per_sqft_month": 80}]))
        self.assertTrue(any("100%" in e for e in r["errors"]))
        a = answers()
        for k in ("land_cost", "space_mix", "loan_amount"):
            del a[k]
        r = cr.reconcile(a)
        self.assertIn("land_cost", r["missing"])
        self.assertIn("loan_amount", r["missing"])
        self.assertTrue(any(m.startswith("space_mix") for m in r["missing"]))

    def test_own_money_far_from_the_models_figure_is_noted(self):
        r = cr.reconcile(answers(own_contribution="5 crore"))
        self.assertTrue(r["notes"])


class VerdictTests(unittest.TestCase):
    base = {"bank_verdict": "BANKABLE", "bank_what_to_do": "Meets the thresholds.",
            "avg_dscr": 1.69, "min_dscr": 1.17, "yield_on_cost": 0.18,
            "project_irr": 0.3, "equity_irr": 0.37, "bank_evidence_note": ""}

    def tier(self, checks=None, **over):
        return crep.verdict({**self.base, **over}, checks)

    def test_workbook_verdict_is_used_with_sanity_overrides(self):
        self.assertEqual(self.tier()[0], "BANKABLE")
        self.assertIn("1.69x", self.tier()[1])
        self.assertEqual(self.tier(bank_verdict="FUNDING GAP")[0], "FUNDING GAP")
        self.assertEqual(self.tier(yield_on_cost=0.5)[0], "REVIEW REQUIRED")
        self.assertEqual(self.tier(avg_dscr=25.0)[0], "REVIEW REQUIRED")
        self.assertEqual(self.tier([{"name": "Balance", "value": "FAIL"}])[0], "REVIEW REQUIRED")
        self.assertIn("n/a", self.tier(project_irr="")[1])
        self.assertIsNone(crep.verdict({}))


class GateTests(unittest.TestCase):
    def test_commercial_routes_only_with_switch_card_and_segment(self):
        with Switch(False):
            self.assertEqual(rebl.template_for(answers(), "bank_loan"), (None, None))
        with Switch(True):
            _, t = rebl.template_for(answers(), "bank_loan")
            self.assertEqual(t["id"], rebl.COMMERCIAL_TEMPLATE["id"])
            self.assertTrue(rebl.is_real_estate(t))
            _, t = rebl.template_for(answers(property_segment="residential"), "bank_loan")
            self.assertEqual(t["id"], rebl.TEMPLATE["id"])
            self.assertEqual(rebl.template_for(answers(business_model="contractor"),
                                               "bank_loan"), (None, None))
            self.assertEqual(rebl.template_for(answers(real_estate_model=None), "bank_loan"),
                             (None, None))
            self.assertEqual(rebl.template_for(answers(), "feasibility_study"), (None, None))

    def test_router_sends_commercial_to_its_own_workbook(self):
        from routers import generation_router as g
        with Switch(True):
            _, t = g._resolve_template("bank_loan", answers(), "Real Estate", "bank_loan", "INR")
            self.assertEqual(t["id"], rebl.COMMERCIAL_TEMPLATE["id"])
            a = answers()
            self.assertIs(g._reconcile_all(a, object(), t), a)   # CMA guards never touch it
        with Switch(False):
            _, t = g._resolve_template("bank_loan", answers(), "Real Estate", "bank_loan", "INR")
            self.assertFalse(rebl.is_real_estate(t))

    def test_filled_commercial_workbook_and_review_fields(self):
        data = rebl.filled_workbook(answers(), None)
        a = load_workbook(io.BytesIO(data))["Assumptions"]
        self.assertEqual(a["C18"].value, 200_000_000)
        self.assertEqual(a["C59"].value, 0.0)
        keys = [f["key"] for f in rebl.review_fields(answers(), None)]
        self.assertIn("built_up_area_sqft", keys)
        self.assertIn("space_mix_1", keys)


@unittest.skipUnless(os.path.isfile(RECALC), "set CO_RECALC_SAMPLE to a recalculated sample")
class ReportTests(unittest.TestCase):
    def setUp(self):
        with open(RECALC, "rb") as fh:
            self.data = fh.read()

    def test_checks_tables_and_verdict(self):
        checks = crep.consistency_checks(self.data)
        self.assertEqual(len(checks), 10)
        self.assertTrue(all(c["value"] == "PASS" for c in checks), checks)
        k = crep.headline_kpis(self.data)
        self.assertEqual(crep.verdict(k, checks)[0], "BANKABLE")
        for t in crep.statement_tables(self.data):
            for _, vals, _ in t["rows"]:
                self.assertLessEqual(len(vals), 5, t["key"])
        m = crep.monthly_cash_table(self.data)
        self.assertEqual(len(m["rows"]), 61)
        self.assertTrue(crep.limitations(self.data))

    def test_yearly_noi_adds_up_to_the_bank_sheet(self):
        t = {x["key"]: x for x in crep.statement_tables(self.data)}
        rows = dict((lbl, v) for lbl, v, _ in t["co_revenue"]["rows"])
        dscr = dict((lbl, v) for lbl, v, _ in t["co_loan_dscr"]["rows"])
        for a, b in zip(rows["Net operating income (NOI)"], dscr["Net operating income"]):
            self.assertAlmostEqual(a or 0, b or 0, delta=1)


@unittest.skipUnless(os.path.isfile(RECALC), "set CO_RECALC_SAMPLE to a recalculated sample")
class CommercialGenerationTests(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy.pool import StaticPool
        from database import Base
        from models.project_model import Project
        from models.user_model import User
        from routers import generation_router as g
        import agents.swot_agent
        import agents.business_model_agent
        import agents.references_agent
        from services import claude_service, excel_cache, recalc_service

        self.switch = Switch(True)
        self.switch.__enter__()
        self.g = g
        self.engine = create_engine("sqlite://", poolclass=StaticPool,
                                    connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine, autoflush=False)()
        user = User(email="co@example.com", hashed_password="x")
        self.db.add(user)
        self.db.commit()
        self.project = Project(title="Skyline Business Park", user_id=user.id,
                               industry="Real Estate", purpose="bank_loan", currency="INR",
                               country="India", financial_format="standard",
                               report_format="long", project_cost=976000000,
                               loan_amount=585800000, own_contribution=390000000)
        self.db.add(self.project)
        self.db.commit()
        with open(RECALC, "rb") as fh:
            sample = fh.read()
        self.llm_calls = []

        def tripwire(*a, **k):
            self.llm_calls.append(1)
            raise RuntimeError("model call attempted in a test")

        def no_cma_fill(*a, **k):
            raise AssertionError("the CMA AI cell-filling ran for a Real Estate project")

        self.saved = []
        self.cache_dir = tempfile.mkdtemp(prefix="co_test_cache_")
        for obj, name, value in (
                (claude_service, "_create", tripwire),
                (g, "_build_agent_context", lambda *a, **k: ""),
                (g, "generate_template_inputs", no_cma_fill),
                (recalc_service, "libreoffice_available", lambda: True),
                (recalc_service, "recalculate_xlsx", lambda data, *a, **k: sample),
                (agents.swot_agent, "swot_agent", lambda **k: ""),
                (g, "swot_agent", lambda **k: ""),
                (agents.business_model_agent, "business_model_agent", lambda *a, **k: None),
                (agents.business_model_agent, "exec_summary_agent", lambda *a, **k: None),
                (agents.references_agent, "references_agent", lambda *a, **k: None),
                (importlib.import_module("services.real_estate_ai"), "_ask",
                 lambda *a, **k: ""),        # Part B writers: no model call in a test
                (excel_cache, "_DIR", self.cache_dir)):
            self.saved.append((obj, name, getattr(obj, name)))
            setattr(obj, name, value)

    def tearDown(self):
        for obj, name, value in reversed(self.saved):
            setattr(obj, name, value)
        self.switch.__exit__()
        self.db.close()
        self.engine.dispose()
        shutil.rmtree(self.cache_dir, ignore_errors=True)

    def test_generation_and_downloads_without_ai(self):
        from docx import Document
        req = self.g.GenerateRequest(excel_only=True, purpose_answers=answers())
        self.g._run_generation(self.db, self.project, req)
        self.db.refresh(self.project)
        model = json.loads(self.project.report.financial_model)
        self.assertEqual(self.llm_calls, [])
        self.assertEqual(model["real_estate"]["segment"], "commercial")
        self.assertEqual(model["real_estate"]["verdict"][0], "BANKABLE")
        self.assertEqual(model["statement_tables"][0]["key"], "co_loan_dscr")
        xlsx, fname, _ = self.g._build_excel_file(self.db, self.project)
        self.assertTrue(fname.endswith("_commercial_real_estate_model.xlsx"))
        for fmt in ("long", "short"):
            self.project.report_format = fmt
            self.db.commit()
            data, _ = self.g._build_word_report(self.project, self.db, cover_art=False)
            self.assertTrue(Document(io.BytesIO(data)).paragraphs)
        self.assertEqual(self.llm_calls, [])


if __name__ == "__main__":
    unittest.main()
