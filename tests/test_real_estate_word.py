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


def _kind(prompt: str) -> str:
    for kind, mark in (("exec_summary", "EXECUTIVE SUMMARY"), ("business_model", "BUSINESS MODEL"),
                       ("market", "MARKET AND DEMAND"), ("feasibility", "FEASIBILITY ASSESSMENT"),
                       ("swot", "SWOT ANALYSIS")):
        if mark in prompt:
            return kind
    raise AssertionError("unknown prompt")


def _fake_answer(prompt: str, title: str) -> str:
    """What a model might write: mostly from the fact sheet, plus invented lines the guard
    must remove."""
    kind = _kind(prompt)
    bad = ("According to a recent survey, demand in the city grew 18% a year. "
           "Nearby, the Sunrise Towers project by Kumar Builders sells at ₹7,500 per sq ft.")
    good = (f"{title} is a real estate project described in the fact sheet. The figures in "
            f"this report come from the recalculated model. The lender should read the bank "
            f"verdict together with the loan cover. Prices of similar projects nearby must be "
            f"checked (to be verified). Land title and approvals must be confirmed (to be "
            f"verified). The promoter's past projects must be confirmed (to be verified).")
    if kind == "swot":
        pt = ["The figures come from the project's own model.", "Approvals are pending (to be verified)."]
        return json.dumps({"strengths": pt, "weaknesses": pt + ["Kumar Builders sells cheaper."],
                           "opportunities": pt, "threats": pt})
    if kind == "exec_summary":
        return "Rexecmarker. " + good + " " + bad
    if kind == "business_model":
        return "Rbmmarker. " + good
    if kind == "market":
        return good + " " + bad + "\n\n## Points to verify\n- Prices nearby (to be verified)\n" \
               "- Sales speed of similar projects (to be verified)"
    return ("## Technical feasibility\n" + good + "\n## Financial feasibility\n" + good
            + "\n## Overall view\nThe view agrees with the bank verdict.")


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
        """The CMA's market / feasibility / SWOT / business-model / summary agents never run
        for Real Estate -- not even the annex's own SWOT fallback. Its own five data-only
        writers (services/real_estate_ai.py) run ONCE, on the first long download."""
        import agents.business_model_agent as bma
        import agents.references_agent as ra
        import agents.swot_agent as sa
        from services import real_estate_ai as ai
        calls, writers = [], []
        self.g._build_agent_context = lambda *a, **k: calls.append("market+feasibility+swot") or ""
        sa.swot_agent = self.g.swot_agent = lambda **k: calls.append("swot") or ""
        ra.references_agent = lambda *a, **k: calls.append("references") or None
        bma.business_model_agent = lambda *a, **k: calls.append("business_model") or None
        bma.exec_summary_agent = lambda *a, **k: calls.append("exec_summary") or None
        ai._ask = lambda p: writers.append(_kind(p)) or _fake_answer(p, self.project.title)
        req = self.g.GenerateRequest(excel_only=False, purpose_answers=self.MOD.answers())
        self.g._run_generation(self.db, self.project, req)
        texts = {}
        for fmt in ("long", "short", "long"):
            self.project.report_format = fmt
            self.db.commit()
            data, _ = self.g._build_word_report(self.project, self.db, cover_art=False)
            texts[fmt] = _text(data)
        self.assertEqual(set(calls), {"references"})
        self.assertEqual(sorted(writers), sorted(ai.SECTIONS))      # five, once
        self.assertEqual(self.llm_calls, [])
        long_ = texts["long"]
        for head in ("Market and Demand", "Feasibility Assessment", "SWOT Analysis",
                     "Technical feasibility", "Points to verify", "(to be verified)",
                     "Strengths | Weaknesses", "no outside market data is used"):
            self.assertIn(head, long_)
        self.assertIn("Rexecmarker", long_)
        self.assertIn("Rbmmarker", long_)
        for invented in ("Sunrise", "Kumar", "survey", "18%", "₹7,500 per sq ft"):
            self.assertNotIn(invented, long_)
        self.assertNotIn("Market and Demand", texts["short"])
        model = json.loads(self.project.report.financial_model)
        self.assertEqual(set(model["re_ai"]), set(ai.SECTIONS))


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
