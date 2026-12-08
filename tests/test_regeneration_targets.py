"""Targeted regeneration (Excel / Word picked by the user) and report versions.

In-memory SQLite, no live database, no LibreOffice, and NO real AI: every AI entry point
the pipeline can reach is replaced by a fake that records it was called. That is the point
of these tests — they show which AI each choice calls, and that nothing else is called.

What is checked:
  * a first generation (no targets) runs the classic pipeline unchanged and becomes v1;
  * Excel only: one instruction -> input-cell call; no agents, no narrative, no references;
    the written report of v1 is kept; v1's snapshot still holds the old figure;
  * the same instruction again: no AI call at all (it would compound the change);
  * Word only: the narrative call only; the instruction does not touch the input cells;
  * Excel + Word: both calls; nothing else;
  * an older version's Excel and Word are rebuilt from its own snapshot with no AI call.
"""
import json
import os
import sys
import unittest
from unittest import mock

os.environ["DATABASE_URL"] = "sqlite://"

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from database import Base  # noqa: E402
from models.project_model import Project  # noqa: E402
from models.questionnaire_model import QuestionnaireAnswer  # noqa: E402
from models.report_version_model import ReportVersion  # noqa: E402
from models.user_model import User  # noqa: E402
from routers import generation_router as g  # noqa: E402
from services import template_model_service as tms  # noqa: E402

PRICE = "Assumptions!C38"       # Administrative expenses / month (Bank Loan CMA input)


class Calls:
    def __init__(self):
        self.names = []

    def __call__(self, name):
        self.names.append(name)


class RegenTargetsTests(unittest.TestCase):

    def setUp(self):
        self.engine = create_engine("sqlite://", poolclass=StaticPool,
                                    connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine, autoflush=False)()
        self.user = User(email="t@example.com", hashed_password="x")
        self.db.add(self.user)
        self.db.commit()
        self.project = Project(title="Regen test", user_id=self.user.id, industry="Manufacturing",
                               purpose="Bank Loan", currency="INR", country="India",
                               project_cost=10_000_000, own_contribution=3_000_000,
                               loan_amount=7_000_000)
        self.db.add(self.project)
        self.db.commit()
        self.db.add(QuestionnaireAnswer(project_id=self.project.id, collected_data="{}"))
        self.db.commit()

        self.calls = Calls()
        schema = g.load_schema("bank_loan", "bank_loan_cma")
        cells = [f"{gr['sheet']}!{f['cell']}" for gr in schema["groups"] for f in gr["fields"]]
        self.assertIn(PRICE, cells)
        self.fill = {c: 1 for c in cells}

        c = self.calls
        patches = [
            mock.patch.object(g, "market_research_agent",
                              lambda **k: (c("market"), "Market text " * 10)[1]),
            mock.patch.object(g, "feasibility_agent",
                              lambda **k: (c("feasibility"), "Feasible text " * 10)[1]),
            mock.patch.object(g, "swot_agent",
                              lambda **k: (c("swot"), "Strengths:\n- a\nWeaknesses:\n- b")[1]),
            mock.patch.object(g, "generate_template_inputs",
                              lambda *a, **k: (c("cell_fill"), dict(self.fill))[1]),
            mock.patch.object(g, "generate_financial_model",
                              lambda *a, **k: (c("narrative"),
                                               {"narrative": {"Executive Summary": "ES " + str(
                                                   len(self.calls.names))},
                                                "kpis": [], "sheets": []})[1]),
            mock.patch("agents.references_agent.references_agent",
                       lambda *a, **k: (c("references"), [{"title": "Ref"}])[1]),
            mock.patch.object(tms, "invoke_llm",
                              lambda prompt, **k: (c("excel_instruction"), json.dumps(
                                  {"changes": {PRICE: 999}, "not_applied": ""}))[1]),
            mock.patch("services.report_annex_service.build_annex_cell_answers",
                       lambda *a, **k: {}),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    # helpers ---------------------------------------------------------------------------
    def run_gen(self, **req):
        """What generate()'s worker does, on this test's session."""
        self.db.refresh(self.project)
        is_regen = self.project.report is not None
        based_on = g._ensure_current_version(self.db, self.project) if is_regen else None
        audit = {"based_on": based_on, "ai_calls": [], "changed_cells": {}, "notes": []}
        r = g.GenerateRequest(**req)
        self.calls.names.clear()
        result = g._run_generation(self.db, self.project, r, audit=audit)
        self.db.refresh(self.project)
        v = g._record_version(self.db, self.project, targets=result["targets"],
                              instructions=(r.instructions or "").strip() or None,
                              audit=audit, user_id=self.user.id)
        return result, audit, v

    def answers(self):
        return g._stored_answers(self.db, self.project)

    def model(self):
        self.db.refresh(self.project)
        return json.loads(self.project.report.financial_model)

    def first(self):
        return self.run_gen(excel_only=False)

    # tests -----------------------------------------------------------------------------
    def test_first_generation_is_the_classic_pipeline(self):
        result, audit, v = self.first()
        self.assertEqual(sorted(self.calls.names),
                         ["cell_fill", "feasibility", "market", "narrative", "references",
                          "swot"])
        self.assertEqual(v.version_no, 1)
        self.assertEqual(result["targets"], "excel,word")
        self.assertTrue(self.model()["word_report"])

    def test_excel_only_calls_only_the_excel_ai_and_keeps_the_word_text(self):
        self.first()
        es_before = self.model()["narrative"]["Executive Summary"]
        result, audit, v = self.run_gen(targets=["excel"], instructions="Set price to 999")
        self.assertEqual(self.calls.names, ["excel_instruction"])
        self.assertEqual(self.answers()[PRICE], 999)
        self.assertEqual(audit["changed_cells"][PRICE]["from"], 1)
        self.assertEqual(self.model()["narrative"]["Executive Summary"], es_before)
        self.assertEqual(self.model()["references"], [{"title": "Ref"}])
        self.assertTrue(self.model()["word_report"])
        self.assertEqual(v.version_no, 2)
        v1 = self.db.query(ReportVersion).filter_by(project_id=self.project.id,
                                                    version_no=1).one()
        self.assertEqual(json.loads(v1.answers)[PRICE], 1)     # v1 still has the old figure
        self.assertTrue(any(n.startswith("Word:") for n in audit["notes"]))

        # The same text again must not be applied twice — and costs no AI call.
        _, audit3, v3 = self.run_gen(targets=["excel"], instructions="Set price to 999")
        self.assertEqual(self.calls.names, [])
        self.assertEqual(self.answers()[PRICE], 999)
        self.assertEqual(v3.version_no, 3)

    def test_word_only_calls_only_the_narrative(self):
        self.first()
        _, audit, v = self.run_gen(targets=["word"], instructions="Keep the summary short")
        self.assertEqual(self.calls.names, ["narrative"])
        self.assertEqual(self.answers()[PRICE], 1)              # cells untouched
        self.assertEqual(audit["changed_cells"], {})
        self.assertEqual(self.answers()[g._INSTRUCTIONS_KEY], "Keep the summary short")

    def test_excel_and_word_call_both_and_nothing_else(self):
        self.first()
        _, audit, _ = self.run_gen(targets=["excel", "word"], instructions="Set price to 999")
        self.assertEqual(sorted(self.calls.names), ["excel_instruction", "narrative"])
        self.assertEqual(self.answers()[PRICE], 999)

    def test_versions_are_listed_and_old_files_rebuild_without_ai(self):
        self.first()
        self.run_gen(targets=["excel"], instructions="Set price to 999")
        listed = g.list_versions(project=self.project, db=self.db)["versions"]
        self.assertEqual([x["version"] for x in listed], [2, 1])
        self.assertTrue(listed[0]["is_current"])
        self.assertEqual(listed[0]["ai_calls"],
                         ["Excel: instruction -> input cells (cell-fill model)"])

        seen = {}
        self.calls.names.clear()
        with mock.patch.object(g, "fill_template",
                               lambda tp, tid, answers, **k: (seen.setdefault("a", answers),
                                                              b"XLSX")[1]), \
             mock.patch.object(g.optional_sheets, "apply", lambda data, answers: data), \
             mock.patch.object(g, "build_word",
                               lambda model, pk, pd: (seen.setdefault("m", model), b"DOCX")[1]):
            data, fname, _ = g._build_version_excel(self.db, self.project, 1)
            self.assertEqual(seen["a"][PRICE], 1)          # v1's own figure, not today's 999
            self.assertTrue(fname.endswith("_v1.xlsx"))
            proj, ans, model = g._snapshot_view(self.project, g._version_or_404(
                self.db, self.project, 1))
            g._build_word_report(proj, self.db, answers=ans, model=model, allow_ai=False)
            self.assertIn("Executive Summary", seen["m"]["narrative"])
        self.assertEqual(self.calls.names, [])             # no AI for an old version
        self.assertEqual(self.answers()[PRICE], 999)       # live report untouched

    def test_old_report_without_versions_becomes_v1_before_regeneration(self):
        self.first()
        self.db.query(ReportVersion).delete()
        self.db.commit()
        _, audit, v = self.run_gen(targets=["word"])
        self.assertEqual(audit["based_on"], 1)
        self.assertEqual(v.version_no, 2)
        self.assertEqual(self.db.query(ReportVersion).filter_by(version_no=1).one().targets,
                         "original")


if __name__ == "__main__":
    unittest.main()
