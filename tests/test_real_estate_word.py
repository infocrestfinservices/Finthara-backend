"""The Real Estate Word report (long + short), for Residential, Commercial and mixed-use,
through the router exactly as a download runs it. No AI (tripwired), no LibreOffice, no
live database. Needs the three recalculated samples (RE_RECALC_SAMPLE, CO_RECALC_SAMPLE,
MX_RECALC_SAMPLE); each segment is skipped without its sample."""

import io
import json
import os
import re
import sys
import unittest

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

from tests import test_commercial_real_estate as tc  # noqa: E402
from tests import test_mixed_use_real_estate as tm  # noqa: E402
from tests import test_real_estate_bank_loan as tr  # noqa: E402

FORBIDDEN = [r"\bMPBF\b", r"Tandon", r"Working Capital Analysis", r"standard CMA formats",
             r"CMA forms", r"Borrower & Banking", r"current ratio", r"TOL/TNW",
             r"Monthly Cash Flow \(60 months\)"]


def _text(data: bytes) -> str:
    from docx import Document
    d = Document(io.BytesIO(data))
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    return "\n".join(parts)


class _Base:
    """Mixed into a copy of each segment's generation test (which sets up the stubbed
    database, the tripwire and the recalculated sample)."""
    MOD = None
    VERDICT = None
    MUST = ()

    def test_word_reports_are_real_estate_and_need_no_ai(self):
        req = self.g.GenerateRequest(excel_only=False, purpose_answers=self.MOD.answers())
        self.g._run_generation(self.db, self.project, req)
        self.db.refresh(self.project)
        model = json.loads(self.project.report.financial_model)
        self.assertEqual(self.llm_calls, [])                 # CMA narrative call skipped
        self.assertEqual(model.get("narrative"), {})
        self.assertTrue(model.get("word_report"))
        for fmt in ("long", "short"):
            self.project.report_format = fmt
            self.db.commit()
            data, base = self.g._build_word_report(self.project, self.db, cover_art=False)
            txt = _text(data)
            self.assertIn(f"BANK VERDICT:  {self.VERDICT}", txt, fmt)
            for pat in FORBIDDEN:
                self.assertIsNone(re.search(pat, txt, re.I), (fmt, pat))
            if fmt == "long":
                self.assertTrue(base.endswith("_real_estate"))
                for must in self.MUST:
                    self.assertIn(must, txt)
                self.assertIn("Model Integrity Checks", txt)
                self.assertIn("Key Assumptions", txt)
            else:
                self.assertTrue(base.endswith("_overview"))
                self.assertIn("Points to Note", txt)
        self.assertEqual(self.llm_calls, [])

    def test_only_the_agents_the_report_uses_are_called(self):
        """Market research, feasibility and SWOT are not used by the Real Estate report,
        so none of them may run -- not even the annex's own SWOT fallback."""
        import agents.business_model_agent as bma
        import agents.references_agent as ra
        import agents.swot_agent as sa
        calls = []
        self.g._build_agent_context = lambda *a, **k: calls.append("market+feasibility+swot") or ""
        sa.swot_agent = self.g.swot_agent = lambda **k: calls.append("swot") or ""
        ra.references_agent = lambda *a, **k: calls.append("references") or None
        bma.business_model_agent = lambda *a, **k: calls.append("business_model") or None
        bma.exec_summary_agent = lambda *a, **k: calls.append("exec_summary") or None
        req = self.g.GenerateRequest(excel_only=False, purpose_answers=self.MOD.answers())
        self.g._run_generation(self.db, self.project, req)
        for fmt in ("long", "short"):
            self.project.report_format = fmt
            self.db.commit()
            self.g._build_word_report(self.project, self.db, cover_art=False)
        self.assertNotIn("market+feasibility+swot", calls)
        self.assertNotIn("swot", calls)
        self.assertLessEqual(set(calls), {"references", "business_model", "exec_summary"})
        self.assertEqual(self.llm_calls, [])


@unittest.skipUnless(os.path.isfile(tr.RECALC), "set RE_RECALC_SAMPLE")
class ResidentialWordTests(_Base, tr.RealEstateGenerationTests):
    MOD, VERDICT = tr, "STRONG"
    MUST = ("Loan Cover", "Repayment cover", "Scenario Analysis")


@unittest.skipUnless(os.path.isfile(tc.RECALC), "set CO_RECALC_SAMPLE")
class CommercialWordTests(_Base, tc.CommercialGenerationTests):
    MOD, VERDICT = tc, "BANKABLE"
    MUST = ("Bank Loan & DSCR", "Leasing & Revenue")


@unittest.skipUnless(os.path.isfile(tm.RECALC), "set MX_RECALC_SAMPLE")
class MixedWordTests(_Base, tm.MixedGenerationTests):
    MOD, VERDICT = tm, "NOT SUPPORTABLE AS STRUCTURED"
    MUST = ("Lending Tests", "Minimum DSCR | 1.198× | 1.200× | FAIL", "Flat Sales & Rent")


class FormatTests(unittest.TestCase):
    def test_values_are_formatted_by_row(self):
        from services import real_estate_word as rew
        self.assertEqual(rew._value("DSCR (x)", 1.5), "1.50×")
        self.assertEqual(rew._value("Average occupancy", 0.85), "85.0%")
        self.assertEqual(rew._value("Loan drawn", -2.5e7), "-₹2.50 Cr")
        self.assertEqual(rew._value("Loan drawn", -0.0), "0")
        self.assertEqual(rew._value("Loan drawn", None), "—")


# The inherited generation tests already run in their own modules; do not run them twice.
for _cls in (ResidentialWordTests, CommercialWordTests, MixedWordTests):
    for _name in [n for n in dir(_cls) if n.startswith("test_")
                  and n not in ("test_word_reports_are_real_estate_and_need_no_ai",
                                "test_only_the_agents_the_report_uses_are_called")]:
        setattr(_cls, _name, None)


if __name__ == "__main__":
    unittest.main()
