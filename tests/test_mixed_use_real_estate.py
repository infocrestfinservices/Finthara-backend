"""Residential-cum-Commercial (mixed-use) real estate, inside Bank Loan -> Real Estate:
template I/O, reconcile, report, routing and the generation track.

No LibreOffice, no AI, no live database. The report / generation tests need a workbook
already calculated by Excel from answers() below: point MX_RECALC_SAMPLE at one (they are
skipped without it)."""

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

from services import mixed_use_reconcile as mr  # noqa: E402
from services import mixed_use_report as mrep  # noqa: E402
from services import mixed_use_template_io as mio  # noqa: E402
from services import real_estate_bank_loan as rebl  # noqa: E402

RECALC = os.environ.get("MX_RECALC_SAMPLE", "")
TODAY = dt.date(2026, 11, 25)


def answers(**over):
    """What the Real Estate chat sends for a mixed-use project: loose, human-typed."""
    a = {"real_estate_model": "residential", "property_segment": "mixed",
         "business_model": "developer", "project_name": "Riverside Mixed",
         "location": "Pune", "start_date": "Dec 2026",
         "unit_mix": [{"name": "2 BHK", "units": 120, "size_sqft": 1000, "price_per_sqft": 6500},
                      {"name": "3 BHK", "units": 60, "size_sqft": 1400, "price_per_sqft": 6800}],
         "space_mix": [{"name": "Retail", "area_sqft": 60000, "rent_per_sqft_month": 120},
                       {"name": "Office", "area_sqft": 40000, "rent_per_sqft_month": 80}],
         "buildable_area_sqft": 380000, "land_cost": "40 crore",
         "construction_cost_per_sqft": 3200, "construction_months": 30,
         "own_contribution": "60 crore", "loan_amount": "80 crore",
         "interest_rate": "10.5%", "admin_per_month": "10 lakh"}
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


def reconciled(**over):
    return mr.reconcile(answers(**over), today=TODAY)


class TemplateTests(unittest.TestCase):
    def test_every_input_cell_is_blank_and_every_output_a_formula(self):
        wb = load_workbook(mio.TEMPLATE_PATH)
        for k, (sheet, cell, _) in mio.INPUTS.items():
            v = wb[sheet][cell].value
            self.assertFalse(isinstance(v, str) and v.startswith("="), (k, cell, v))
        for r in mio.UNIT_ROWS + mio.SPACE_ROWS:
            for c in "CDEFGH":
                self.assertIsNone(wb["Assumptions"][f"{c}{r}"].value, f"{c}{r}")
        for k, (sheet, cell) in mio.OUTPUTS.items():
            v = wb[sheet][cell].value
            self.assertTrue(isinstance(v, str) and v.startswith("="), (k, sheet, cell, v))

    def test_only_the_funding_gap_check_was_changed_to_review(self):
        ws = load_workbook(mio.TEMPLATE_PATH)["Checks"]
        self.assertEqual(ws["D23"].value, '=IF(C23<=0.5,"PASS","REVIEW")')
        self.assertEqual(ws["D8"].value, '=IF(C8<1,"PASS","FAIL")')       # still a hard FAIL
        bv = load_workbook(mio.TEMPLATE_PATH)["Bank Verdict"]
        self.assertEqual(bv["E53"].value, '=IF(C53<=0.5,"PASS","FAIL")')  # gap still fails

    def test_fill_writes_inputs_mixes_fixed_choices_and_covenants(self):
        r = reconciled()
        out = os.path.join(tempfile.mkdtemp(), "m.xlsx")
        mio.fill_inputs(r["values"], out)
        wb = load_workbook(out)
        a = wb["Assumptions"]
        self.assertEqual(a["C43"].value, 400_000_000)
        self.assertEqual(a["C71"].value, 800_000_000)
        self.assertEqual(a["C72"].value, 0.0)
        self.assertEqual((a["C20"].value, a["D20"].value, a["F20"].value), ("2 BHK", 120, 6500))
        self.assertEqual((a["C33"].value, a["D33"].value, a["F33"].value), ("Office", 40000, 80))
        self.assertIsNone(a["C22"].value)                       # unused rows stay blank
        for k, v in {**mio.FIXED, **mio.COVENANTS}.items():
            self.assertEqual(a[mio.INPUTS[k][1]].value, v, k)
        self.assertTrue(str(a["C27"].value).startswith("="))    # formulas untouched
        self.assertTrue(str(wb["Checks"]["C4"].value).startswith("="))

    def test_more_than_four_types_fold_into_others_keeping_the_totals(self):
        units = [{"name": f"T{i}", "units": 10 + i, "size_sqft": 800 + 50 * i,
                  "price_per_sqft": 6000 + 100 * i, "sales_start": 4, "sales_months": 30}
                 for i in range(7)]
        rows = mio.display_unit_mix(units)
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[3]["name"], "Others (4 types)")
        for key in ("units", "area", "value"):
            self.assertAlmostEqual(mio.unit_mix_totals(rows)[key],
                                   mio.unit_mix_totals(units)[key], places=4)
        spaces = [{"name": f"S{i}", "area_sqft": 5000 * (i + 1), "occupancy": 0.8 + 0.02 * i,
                   "rent_per_sqft_month": 60 + 10 * i, "leaseup_start": 34, "leaseup_months": 12}
                  for i in range(6)]
        srows = mio.display_space_mix(spaces)
        self.assertEqual(len(srows), 4)
        for key in ("area", "monthly_rent"):
            self.assertAlmostEqual(mio.space_mix_totals(srows)[key],
                                   mio.space_mix_totals(spaces)[key], places=4)
        self.assertFalse(mio.folded_timing_differs(units, "sales_start", "sales_months"))

    def test_validation_catches_bad_values(self):
        v = reconciled()["values"]
        for bad, word in (({"buildable_area_sqft": 100000}, "smaller"),
                          ({"construction_start_month": 40, "construction_months": 30}, "inside"),
                          ({"capitalise_interest": 2}, "0 or 1"),
                          ({"interest_rate": 10.5}, "fraction")):
            with self.assertRaises(ValueError) as e:
                mio.validate({**v, **bad})
            self.assertIn(word, str(e.exception))


class ReconcileTests(unittest.TestCase):
    def test_chat_answers_reconcile_cleanly(self):
        r = reconciled()
        self.assertEqual((r["missing"], r["errors"]), ([], []))
        v = r["values"]
        self.assertEqual(v["start_date"], dt.datetime(2026, 12, 1))
        self.assertEqual(v["land_cost"], 400_000_000)
        self.assertEqual(v["equity"], 600_000_000)
        self.assertEqual(v["interest_rate"], 0.105)
        self.assertEqual(v["construction_start_month"], 4)
        self.assertEqual([u["sales_start"] for u in v["unit_mix"]], [4, 4])
        self.assertEqual([s["leaseup_start"] for s in v["space_mix"]], [34, 34])
        construction = 380000 * 3200 * 1.13
        self.assertAlmostEqual(v["loan_construction_pct"], 800_000_000 / construction)
        self.assertEqual(v["loan_land_pct"], 0.0)
        labels = [x[0] for x in r["assumed"]]
        self.assertIn("Loan share of the land cost", labels)
        self.assertNotIn("Loan interest rate", labels)          # given, so not assumed
        self.assertTrue(r["notes"])                              # equity + loan < cost

    def test_loan_sizes(self):
        big = reconciled(loan_amount="150 crore")["values"]       # > construction cost
        self.assertEqual(big["loan_construction_pct"], 1.0)
        self.assertGreater(big["loan_land_pct"], 0)
        self.assertIn("larger than the whole", " ".join(reconciled(loan_amount="200 crore")["errors"]))
        none = reconciled(loan_amount=0)
        self.assertEqual(none["errors"], [])
        self.assertEqual((none["values"]["repayment_months"], none["values"]["interest_rate"]),
                         (0, 0.0))

    def test_totals_instead_of_mixes(self):
        r = reconciled(unit_mix=None, total_units=180, avg_unit_size_sqft=1133,
                       price_per_sqft=6600, space_mix=None, leasable_area_sqft=100000,
                       rent_per_sqft_month=100)
        self.assertEqual(r["errors"], [])
        self.assertEqual(len(r["values"]["unit_mix"]), 1)
        self.assertEqual(r["values"]["space_mix"][0]["area_sqft"], 100000)

    def test_missing_and_bad_answers_are_reported(self):
        r = reconciled(space_mix=None, own_contribution=None, loan_amount=None)
        self.assertIn("own_contribution", r["missing"])
        self.assertIn("loan_amount", r["missing"])
        self.assertTrue(any(m.startswith("space_mix") for m in r["missing"]))
        r = reconciled(unit_mix=[{"name": "2 BHK", "units": 10}])
        self.assertTrue(any("2 BHK needs" in e for e in r["errors"]))
        r = reconciled(business_model="contractor")
        self.assertTrue(any("contract" in e for e in r["errors"]))


class VerdictTests(unittest.TestCase):
    def test_workbook_tiers_are_read_in_its_own_words(self):
        self.assertEqual(mrep.tier_of("SUPPORTABLE  —  all applicable tests passed"), "SUPPORTABLE")
        self.assertEqual(mrep.tier_of("SUPPORTABLE WITH REVIEW  —  balance remains"),
                         "SUPPORTABLE WITH REVIEW")
        self.assertEqual(mrep.tier_of("NOT SUPPORTABLE AS STRUCTURED  —  2 test(s) failed"),
                         "NOT SUPPORTABLE AS STRUCTURED")
        self.assertEqual(mrep.tier_of("NO BANK LOAN ENTERED"), "NO BANK LOAN ENTERED")
        self.assertIsNone(mrep.tier_of(None))

    def test_reason_names_the_failed_tests(self):
        k = {"bank_verdict": "NOT SUPPORTABLE AS STRUCTURED", "min_dscr": 0.9, "avg_dscr": 1.1,
             "project_irr": 0.2, "equity_irr": 0.15}
        tests = [{"test": "Minimum DSCR", "actual": 0.9, "required": 1.2, "result": "FAIL"},
                 {"test": "Loan-to-cost", "actual": 0.45, "required": 0.6, "result": "PASS"},
                 {"test": "No funding gap (sponsor top-up = 0)", "actual": 5e7, "required": 0,
                  "result": "FAIL"}]
        tier, why = mrep.verdict(k, tests)
        self.assertEqual(tier, "NOT SUPPORTABLE AS STRUCTURED")
        self.assertIn("minimum DSCR 0.90x (required 1.20x)", why)
        self.assertIn("funding gap of ₹50,000,000", why)
        self.assertNotIn("loan-to-cost", why)
        self.assertIsNone(mrep.verdict({}, tests))


class GateTests(unittest.TestCase):
    def test_mixed_routes_only_with_switch_card_and_segment(self):
        with Switch(False):
            self.assertEqual(rebl.template_for(answers(), "bank_loan"), (None, None))
        with Switch(True):
            for seg in ("mixed", "Residential-cum-Commercial", "residential + commercial"):
                _, t = rebl.template_for(answers(property_segment=seg), "bank_loan")
                self.assertEqual(t["id"], rebl.MIXED_TEMPLATE["id"], seg)
                self.assertTrue(rebl.is_real_estate(t))
            _, t = rebl.template_for(answers(property_segment="commercial"), "bank_loan")
            self.assertEqual(t["id"], rebl.COMMERCIAL_TEMPLATE["id"])
            _, t = rebl.template_for(answers(property_segment="residential"), "bank_loan")
            self.assertEqual(t["id"], rebl.TEMPLATE["id"])
            self.assertEqual(rebl.template_for(answers(business_model="contractor"),
                                               "bank_loan"), (None, None))
            self.assertEqual(rebl.template_for(answers(real_estate_model=None), "bank_loan"),
                             (None, None))
            self.assertEqual(rebl.template_for(answers(), "feasibility_study"), (None, None))

    def test_router_sends_mixed_to_its_own_workbook(self):
        from routers import generation_router as g
        with Switch(True):
            _, t = g._resolve_template("bank_loan", answers(), "Real Estate", "bank_loan", "INR")
            self.assertEqual(t["id"], rebl.MIXED_TEMPLATE["id"])
            a = answers()
            self.assertIs(g._reconcile_all(a, object(), t), a)   # CMA guards never touch it
        with Switch(False):
            _, t = g._resolve_template("bank_loan", answers(), "Real Estate", "bank_loan", "INR")
            self.assertFalse(rebl.is_real_estate(t))

    def test_filled_mixed_workbook_and_review_fields(self):
        data = rebl.filled_workbook(answers(), None)
        wb = load_workbook(io.BytesIO(data))
        self.assertIn("Bank Verdict", wb.sheetnames)
        self.assertEqual(wb["Assumptions"]["C44"].value, 380000)
        keys = [f["key"] for f in rebl.review_fields(answers(), None)]
        for k in ("buildable_area_sqft", "unit_mix_1", "space_mix_2", "loan_amount"):
            self.assertIn(k, keys)


@unittest.skipUnless(os.path.isfile(RECALC), "set MX_RECALC_SAMPLE to a recalculated sample")
class ReportTests(unittest.TestCase):
    def setUp(self):
        with open(RECALC, "rb") as fh:
            self.data = fh.read()

    def test_checks_covenants_and_verdict(self):
        checks = mrep.consistency_checks(self.data)
        self.assertEqual(len(checks), 18)
        self.assertFalse([c for c in checks if c["value"] == "FAIL"], checks)
        gap = next(c for c in checks if c["name"].startswith("Funding gap"))
        self.assertEqual(gap["value"], "REVIEW")                 # option A
        tests = {t["test"]: t["result"] for t in mrep.covenant_tests(self.data)}
        self.assertEqual(tests["Model integrity checks"], "PASS")
        self.assertEqual(tests["No funding gap (sponsor top-up = 0)"], "FAIL")
        k = mrep.headline_kpis(self.data)
        self.assertEqual(k["bank_verdict"], "NOT SUPPORTABLE AS STRUCTURED")
        self.assertIn("2 test(s) failed", k["bank_verdict_text"])
        tier, why = mrep.verdict(k, mrep.covenant_tests(self.data))
        self.assertIn("funding gap", why)

    def test_tables_fit_the_word_builder_and_add_up(self):
        tables = {t["key"]: t for t in mrep.statement_tables(self.data)}
        for t in tables.values():
            for _, vals, _ in t["rows"]:
                self.assertLessEqual(len(vals), 5, t["key"])
        bs = dict((lbl, v) for lbl, v, _ in tables["mx_balance_sheet"]["rows"])
        self.assertTrue(all(abs(x or 0) < 1 for x in bs["Balance check (must be 0)"]))
        pnl = dict((lbl, v) for lbl, v, _ in tables["mx_pnl"]["rows"])
        k = mrep.headline_kpis(self.data)
        self.assertAlmostEqual(sum(x or 0 for x in pnl["Profit after tax"]), k["net_profit"],
                               delta=1)
        m = mrep.monthly_cash_table(self.data)
        self.assertEqual(len(m["rows"]), 61)
        self.assertIsNotNone(m["first_gap_row"])
        self.assertTrue(mrep.limitations(self.data))
        r = mr.reconcile(answers(), today=TODAY)
        ka = mrep.key_assumptions(self.data, r["assumed"], r["values"]["unit_mix"],
                                  r["values"]["space_mix"])
        self.assertTrue(any(lbl.startswith("2 BHK") for lbl, _ in ka))
        self.assertTrue(any(lbl.startswith("Office") for lbl, _ in ka))


@unittest.skipUnless(os.path.isfile(RECALC), "set MX_RECALC_SAMPLE to a recalculated sample")
class MixedGenerationTests(unittest.TestCase):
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
        user = User(email="mx@example.com", hashed_password="x")
        self.db.add(user)
        self.db.commit()
        self.project = Project(title="Riverside Mixed", user_id=user.id,
                               industry="Real Estate", purpose="bank_loan", currency="INR",
                               country="India", financial_format="standard",
                               report_format="long", project_cost=1774080000,
                               loan_amount=800000000, own_contribution=600000000)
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
        self.cache_dir = tempfile.mkdtemp(prefix="mx_test_cache_")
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
        self.assertEqual(model["real_estate"]["segment"], "mixed")
        self.assertEqual(model["real_estate"]["verdict"][0], "NOT SUPPORTABLE AS STRUCTURED")
        self.assertEqual(len(model["real_estate"]["covenants"]), 7)
        self.assertEqual(model["statement_tables"][0]["key"], "mx_bank")
        xlsx, fname, _ = self.g._build_excel_file(self.db, self.project)
        self.assertTrue(fname.endswith("_mixed_use_real_estate_model.xlsx"))
        for fmt in ("long", "short"):
            self.project.report_format = fmt
            self.db.commit()
            data, _ = self.g._build_word_report(self.project, self.db, cover_art=False)
            self.assertTrue(Document(io.BytesIO(data)).paragraphs)
        self.assertEqual(self.llm_calls, [])


if __name__ == "__main__":
    unittest.main()
