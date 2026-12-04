"""Real Estate inside Bank Loan CMA: the switch, the routing gate and the generation track.

No LibreOffice, no AI, no live database: DATABASE_URL is SQLite, every model call hits a
tripwire, and the recalculation is replaced by a workbook already calculated by Excel
(point RE_RECALC_SAMPLE at one; those tests are skipped without it)."""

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

from services import real_estate_bank_loan as rebl  # noqa: E402

RECALC = os.environ.get("RE_RECALC_SAMPLE", "")


def answers(**over):
    a = {
        "real_estate_model": "residential", "business_model": "developer",
        "project_name": "Green Heights", "location": "Pune",
        "unit_mix": [
            {"name": "2 BHK", "units": 60, "size_sqft": 900, "price_per_sqft": 6000},
            {"name": "3 BHK", "units": 40, "size_sqft": 1150, "price_per_sqft": 6200},
        ],
        "land_area_sqft": 43560, "land_cost": "15 crore",
        "construction_cost_per_sqft": 2500, "construction_months": 36,
        "construction_start_month": 6, "own_contribution": "20 cr",
        "loan_amount": "10 crore", "interest_rate": "10.5%",
        "admin_per_month": "3 lakh", "salaries_per_month": "5 lakh",
    }
    a.update(over)
    return a


class Switch:
    """with Switch(True): ... -- sets / clears REAL_ESTATE_ENABLED for the block."""

    def __init__(self, on):
        self.on = on

    def __enter__(self):
        self.old = os.environ.get(rebl.SWITCH)
        if self.on:
            os.environ[rebl.SWITCH] = "1"
        else:
            os.environ.pop(rebl.SWITCH, None)

    def __exit__(self, *exc):
        if self.old is None:
            os.environ.pop(rebl.SWITCH, None)
        else:
            os.environ[rebl.SWITCH] = self.old


class SwitchAndGateTests(unittest.TestCase):
    def test_switch_is_off_by_default(self):
        with Switch(False):
            self.assertFalse(rebl.enabled())
            self.assertEqual(rebl.template_for(answers(), "bank_loan"), (None, None))
        for v in ("0", "false", "off", "", "no"):
            os.environ[rebl.SWITCH] = v
            self.assertFalse(rebl.enabled(), v)
        os.environ.pop(rebl.SWITCH, None)

    def test_gate_needs_switch_card_bank_loan_and_developer(self):
        with Switch(True):
            tp, t = rebl.template_for(answers(), "bank_loan")
            self.assertEqual(tp, "real_estate")
            self.assertTrue(rebl.is_real_estate(t))
            # no Real Estate card -> no route, whatever the industry text says
            self.assertEqual(rebl.template_for(answers(real_estate_model=None), "bank_loan"),
                             (None, None))
            # not a bank-loan purpose
            for p in ("feasibility_study", "government_grant", "venture_capital", None):
                self.assertEqual(rebl.template_for(answers(), p), (None, None), p)
            # a contractor never comes here
            for bm in ("contractor", "Theke pe construction", "EPC contract"):
                self.assertEqual(rebl.template_for(answers(business_model=bm), "bank_loan"),
                                 (None, None), bm)

    def test_status_endpoint_follows_the_switch(self):
        from routers.real_estate_router import real_estate_status
        with Switch(False):
            self.assertEqual(real_estate_status(), {"enabled": False})
        with Switch(True):
            self.assertEqual(real_estate_status(), {"enabled": True})

    def test_cma_guard_chain_never_touches_a_real_estate_project(self):
        from routers import generation_router as g
        a = answers()
        self.assertIs(g._reconcile_all(a, object(), dict(rebl.TEMPLATE)), a)

    def test_router_resolves_real_estate_only_with_the_switch_on(self):
        from routers import generation_router as g
        for industry in ("Real Estate", "Real Estate & Construction", "Construction"):
            with Switch(False):
                _, t = g._resolve_template("bank_loan", answers(), industry, "bank_loan", "INR")
                self.assertFalse(rebl.is_real_estate(t), industry)
            with Switch(True):
                _, t = g._resolve_template("bank_loan", answers(), industry, "bank_loan", "INR")
                self.assertTrue(rebl.is_real_estate(t), industry)
                _, t = g._resolve_template("bank_loan", {}, industry, "bank_loan", "INR")
                self.assertFalse(rebl.is_real_estate(t), industry)

    def test_incomplete_answers_stop_before_any_ai_call(self):
        from fastapi import HTTPException
        a = answers()
        del a["land_cost"]
        with self.assertRaises(HTTPException) as cm:
            rebl.require_ready(a, None)
        self.assertEqual(cm.exception.status_code, 409)
        self.assertIn("land_cost", cm.exception.detail)

    def test_filled_workbook_carries_the_inputs(self):
        from openpyxl import load_workbook
        data = rebl.filled_workbook(answers(), None)
        ws = load_workbook(io.BytesIO(data))["Assumptions"]
        self.assertEqual(ws["C5"].value, "Green Heights")
        self.assertEqual(ws["C35"].value, 150_000_000)
        self.assertTrue(str(ws["C66"].value).startswith("="))


@unittest.skipUnless(os.path.isfile(RECALC), "set RE_RECALC_SAMPLE to a recalculated sample")
class RealEstateGenerationTests(unittest.TestCase):
    """_run_generation (workbook-only) and the downloads for a Real Estate bank-loan
    project, on SQLite, with the switch ON for the test only."""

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
        user = User(email="re@example.com", hashed_password="x")
        self.db.add(user)
        self.db.commit()
        self.project = Project(title="Green Heights", user_id=user.id, industry="Real Estate",
                               purpose="bank_loan", currency="INR", country="India",
                               financial_format="standard", report_format="long",
                               project_cost=445000000, loan_amount=100000000,
                               own_contribution=200000000)
        self.db.add(self.project)
        self.db.commit()

        with open(RECALC, "rb") as fh:
            sample = fh.read()
        self.llm_calls = []

        def tripwire(*a, **k):
            self.llm_calls.append(a[1] if len(a) > 1 else k.get("model"))
            raise RuntimeError("model call attempted in a test")

        def no_cma_fill(*a, **k):
            raise AssertionError("the CMA AI cell-filling ran for a Real Estate project")

        self.saved = []
        self.cache_dir = tempfile.mkdtemp(prefix="re_test_cache_")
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

    def generate(self, **over):
        req = self.g.GenerateRequest(excel_only=True, purpose_answers=answers(**over))
        self.g._run_generation(self.db, self.project, req)
        self.db.refresh(self.project)
        return json.loads(self.project.report.financial_model)

    def test_generation_builds_the_real_estate_model_without_ai(self):
        model = self.generate()
        self.assertEqual(self.llm_calls, [])
        re = model["real_estate"]
        self.assertEqual(re["verdict"][0], "STRONG")
        self.assertEqual(len(re["monthly_cash"]["rows"]), 61)
        keys = [t["key"] for t in model["statement_tables"]]
        self.assertEqual(keys[0], "re_loan")
        self.assertNotIn("re_monthly_cash", keys)      # Word prints Year 1..5 columns only
        for t in model["statement_tables"]:
            for _, vals, head in t["rows"]:
                self.assertLessEqual(len(vals), 5, t["key"])
        labels = [k["label"] for k in model["kpis"]]
        self.assertIn("Repayment cover", labels)
        self.assertTrue(all(c["ok"] for c in model["consistency_checks"]),
                        model["consistency_checks"])

    def test_downloads_build_without_a_model_call(self):
        from docx import Document
        self.generate()
        xlsx, fname, _ = self.g._build_excel_file(self.db, self.project)
        self.assertTrue(fname.endswith("_real_estate_model.xlsx"))
        self.assertTrue(xlsx)
        for fmt in ("long", "short"):
            with self.subTest(report_format=fmt):
                self.project.report_format = fmt
                self.db.commit()
                data, _ = self.g._build_word_report(self.project, self.db, cover_art=False)
                self.assertTrue(Document(io.BytesIO(data)).paragraphs)
        self.assertEqual(self.llm_calls, [])

    def test_contractor_is_not_built_on_the_real_estate_model(self):
        from routers import generation_router as g
        _, t = g._resolve_template("bank_loan", answers(business_model="contractor"),
                                   "Real Estate", "bank_loan", "INR")
        self.assertFalse(rebl.is_real_estate(t))


if __name__ == "__main__":
    unittest.main()
