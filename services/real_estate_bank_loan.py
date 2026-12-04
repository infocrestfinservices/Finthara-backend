"""
real_estate_bank_loan.py

Real Estate (Residential, develop-and-sell) as an INDUSTRY inside Bank Loan CMA.

Everything the shared generation router needs for a Real Estate project lives here, so the
router only gains a few guarded calls. All of it is behind one switch:

    REAL_ESTATE_ENABLED   backend environment variable, read at RUN time.
                          OFF unless set to 1 / true / yes / on.  Default: OFF.

With the switch OFF, `template_for` always returns (None, None): no project is ever routed
here, and Bank Loan, Feasibility and every other purpose behave exactly as before. The
frontend asks /real-estate/status and shows the Real Estate card only when this is ON, so
the two can never disagree.

A project comes here only when ALL of these hold:
  * the switch is ON;
  * the purpose is a bank-loan / CMA purpose;
  * the answers carry real_estate_model == "residential" -- set by the frontend when the
    user clicks the Real Estate card, never inferred from the industry name. So "Real Estate
    & Construction", "Construction" or a civil contractor keep their old routing;
  * the client is a developer, not a contractor (real_estate_reconcile.is_contractor).

No AI picks a cell: the chat's plain answers go through real_estate_reconcile (defaults
recorded as assumed), real_estate_template_io fills the Residential workbook, LibreOffice
recalculates it, and real_estate_report reads it.

Two sub-categories share the one Real Estate card; the chat's property_segment answer
picks between them:
  * Residential (default) -- build and SELL homes: real_estate_reconcile /
    real_estate_template_io / real_estate_report, verdict on loan cover.
  * Commercial ("commercial") -- build and LEASE office / retail / warehouse space:
    commercial_reconcile / commercial_template_io / commercial_report, verdict = the
    workbook's own DSCR verdict (Bank Loan & DSCR sheet).
  * Residential-cum-Commercial ("mixed") -- flats built and SOLD plus commercial space
    built and LEASED in one project: mixed_use_reconcile / mixed_use_template_io /
    mixed_use_report, verdict = the workbook's own Bank Verdict (SUPPORTABLE / ...).
The shared router never needs to know which: it only calls the functions below.
"""

from __future__ import annotations

import logging
import os
import tempfile
from typing import Optional

from fastapi import HTTPException

from services import real_estate_reconcile as rr
from services import real_estate_report as rep
from services import real_estate_template_io as rio

logger = logging.getLogger("real_estate")

SWITCH = "REAL_ESTATE_ENABLED"
MARKER_KEY = "real_estate_model"
MARKER_VALUE = "residential"
TPURPOSE = "real_estate"
TEMPLATE = {
    "id": "real_estate_residential_bank_loan_v1",
    "label": "Residential Real Estate (60-month model)",
    "folder": "real_estate",
    "engine": "real_estate_fill",
}
# Commercial (build -> lease -> exit; office / retail / warehouse): same Real Estate card,
# chosen by the chat's property_segment answer. Its own workbook, reconcile and report.
SEGMENT_KEY = "property_segment"
COMMERCIAL_TEMPLATE = {
    "id": "real_estate_commercial_bank_loan_v1",
    "label": "Commercial Real Estate (60-month lease model)",
    "folder": "real_estate",
    "engine": "real_estate_fill",
}
# Residential-cum-Commercial (mixed-use): flats for sale + commercial space for lease.
MIXED_TEMPLATE = {
    "id": "real_estate_mixed_use_bank_loan_v1",
    "label": "Residential-cum-Commercial Real Estate (60-month model)",
    "folder": "real_estate",
    "engine": "real_estate_fill",
}
_TEMPLATE_IDS = {TEMPLATE["id"], COMMERCIAL_TEMPLATE["id"], MIXED_TEMPLATE["id"]}
# The bank-loan / CMA purposes (same list as generation_router._CMA_PURPOSES; kept here so
# this module never imports the router).
BANK_LOAN_PURPOSES = {"bank_loan", "cma_data", "term_loan", "project_finance", "dpr"}


def is_mixed(answers: Optional[dict]) -> bool:
    """property_segment "mixed" (or "residential-cum-commercial", "resi + commercial", ...):
    flats for sale AND commercial space for lease in one project."""
    seg = str((answers or {}).get(SEGMENT_KEY) or "").strip().lower()
    return "mixed" in seg or ("resid" in seg and "commerc" in seg)


def is_commercial(answers: Optional[dict]) -> bool:
    """The chat stores property_segment = "commercial" for office / retail / warehouse
    built to lease; anything else (or nothing) is Residential, as before. A mixed-use
    segment is NOT commercial (see is_mixed)."""
    if is_mixed(answers):
        return False
    return "commerc" in str((answers or {}).get(SEGMENT_KEY) or "").strip().lower()


def enabled() -> bool:
    """The switch, read on every call (no restart-time caching beyond the process env)."""
    return str(os.environ.get(SWITCH, "")).strip().lower() in ("1", "true", "yes", "on")


def template_for(answers: Optional[dict], app_purpose: Optional[str]):
    """(TPURPOSE, TEMPLATE) for a Real Estate bank-loan project, else (None, None)."""
    if not enabled():
        return None, None
    a = answers or {}
    if str(app_purpose or "").strip().lower() not in BANK_LOAN_PURPOSES:
        return None, None
    if str(a.get(MARKER_KEY) or "").strip().lower() != MARKER_VALUE:
        return None, None
    if rr.is_contractor(a):
        return None, None
    if is_mixed(a):
        return TPURPOSE, dict(MIXED_TEMPLATE)
    return TPURPOSE, dict(COMMERCIAL_TEMPLATE if is_commercial(a) else TEMPLATE)


def is_real_estate(template) -> bool:
    return bool(template) and template.get("id") in _TEMPLATE_IDS


# ── generation ────────────────────────────────────────────────────────────────
def require_ready(answers: dict, project) -> dict:
    """Run BEFORE any AI call. Raises 409 when the answers are incomplete or the
    calculation engine is missing -- a Real Estate report without its numbers is worse than
    none. Returns the reconcile result."""
    r = _reconcile(answers, project)
    if r["missing"] or r["errors"]:
        parts = []
        if r["missing"]:
            parts.append("missing: " + ", ".join(r["missing"]))
        if r["errors"]:
            parts.append("; ".join(r["errors"]))
        raise HTTPException(status_code=409,
                            detail="Real Estate inputs are not complete — " + " | ".join(parts))
    from services.recalc_service import libreoffice_available
    if not libreoffice_available():
        raise HTTPException(status_code=409, detail="The calculation engine is not available "
                            "on this server, so the Real Estate model cannot be built.")
    return r


def _reconcile(answers: dict, project) -> dict:
    """Residential, Commercial or mixed-use reconcile, by the chat's property_segment."""
    if is_mixed(answers):
        from services import mixed_use_reconcile as mr
        return mr.reconcile(answers, project)
    if is_commercial(answers):
        from services import commercial_reconcile as cr
        return cr.reconcile(answers, project)
    return rr.reconcile(answers, project)


def filled_workbook(answers: dict, project) -> bytes:
    """The Residential or Commercial workbook with this project's inputs written in
    (not recalculated)."""
    r = _reconcile(answers, project)
    if r["missing"] or r["errors"]:
        raise HTTPException(status_code=409, detail="Real Estate inputs are not complete.")
    d = tempfile.mkdtemp(prefix="re_fill_")
    path = os.path.join(d, "real_estate.xlsx")
    try:
        if is_mixed(answers):
            from services import mixed_use_template_io as mio
            mio.fill_inputs(r["values"], path)
        elif is_commercial(answers):
            from services import commercial_template_io as cio
            cio.fill_inputs(r["values"], path)
        else:
            rio.fill_inputs(r["values"], path)
        with open(path, "rb") as fh:
            return fh.read()
    finally:
        try:
            os.remove(path)
            os.rmdir(d)
        except OSError:
            pass


def _kpi_rows(k: dict, cover: dict) -> list:
    def money(v):
        return None if v is None else f"₹{v:,.0f}"

    def pct(v):
        return None if v is None else f"{v:.1%}"

    def times(v):
        return None if v is None else f"{v:.2f}x"

    rows = [("Total sales value", money(k.get("total_revenue"))),
            ("Total development cost", money(k.get("total_development_cost"))),
            ("Net profit", money(k.get("net_profit"))),
            ("Net profit margin", pct(k.get("profit_margin"))),
            ("Project IRR (a year)", pct(k.get("project_irr")) or "n/a"),
            ("Peak funding needed", money(k.get("peak_funding"))),
            ("Lowest cash balance (before payouts to the promoter)",
             money(k.get("lowest_cash_balance"))),
            ("Bank loan", money(cover.get("loan_amount"))),
            ("Loan repaid in month", None if cover.get("repayment_month") is None
             else str(cover["repayment_month"])),
            ("Repayment cover", times(cover.get("repayment_cover"))),
            ("Interest cover", times(cover.get("interest_cover"))),
            ("Loan to development cost", pct(cover.get("loan_to_cost")))]
    return [{"label": a, "value": b} for a, b in rows if b is not None]


def build_model(answers: dict, project, prog=None) -> dict:
    """Fill, recalculate and read the Residential workbook. Returns the pieces the router
    puts on the stored model. Raises HTTPException(409) on failure -- never half a model."""
    r = require_ready(answers, project)
    from services.recalc_service import recalculate_xlsx
    if prog:
        prog(62, "Calculating the 60-month projections")
    try:
        data = recalculate_xlsx(filled_workbook(answers, project))
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("real estate: recalculation failed for project %s",
                         getattr(project, "id", None))
        raise HTTPException(status_code=409, detail=f"Real Estate model calculation failed: {exc}")
    if is_mixed(answers):
        return _mixed_model(data, r, project)
    if is_commercial(answers):
        return _commercial_model(data, r, project)
    view = rep.bank_loan_view(data)
    k, cover = view["kpis"], view["cover"]
    if not k or k.get("total_revenue") is None:
        raise HTTPException(status_code=409, detail="The Real Estate model calculated no figures.")
    tier = view["verdict"]
    by_key = {t["key"]: t for t in view["tables"]}
    # Only the YEAR-WISE tables go to statement_tables: the Word builder prints those with
    # fixed Year 1..5 columns. The 60-month table and the scenario table have other columns,
    # so they ride on model["real_estate"] until the Real Estate Word sections exist.
    yearly = [by_key[x] for x in ("re_loan", "re_sales", "re_cost", "re_pnl",
                                   "re_cash_flow", "re_balance_sheet") if x in by_key]
    checks = rep.consistency_checks(data)
    logger.info("real estate: project=%s verdict=%s revenue=%.0f irr=%s checks=%s",
                getattr(project, "id", None), tier[0] if tier else None,
                k.get("total_revenue") or 0, k.get("project_irr"),
                {c["name"][:20]: c["ok"] for c in checks})
    return {
        "recalc": data,
        "derived_kpis": _kpi_rows(k, cover),
        "consistency": checks,
        "excel_summary": rep.financial_summary(data) or None,
        "statement_tables": yearly or None,
        "key_assumptions": rep.key_assumptions(data, r["assumed"],
                                               unit_mix=r["values"].get("unit_mix")) or None,
        "verdict_info": f"{tier[0]} — {tier[1]}." if tier else "",
        "real_estate": {
            "note": view["note"],
            "verdict": list(tier) if tier else None,
            "project_verdict": list(view["project_verdict"]) if view["project_verdict"] else None,
            "cover": cover,
            "kpis": k,
            "monthly_cash": by_key.get("re_monthly_cash"),
            "scenario": by_key.get("re_scenario"),
            "limitations": view["limitations"],
            "notes": [n for n in (rep.loan_note(k, cover),) if n],
            "assumed": [list(x) for x in r["assumed"]],
        },
    }


def _commercial_kpi_rows(k: dict) -> list:
    def money(v):
        return f"₹{v:,.0f}" if isinstance(v, (int, float)) else None

    def pct(v):
        return f"{v:.1%}" if isinstance(v, (int, float)) else None

    def times(v):
        return f"{v:.2f}x" if isinstance(v, (int, float)) else None

    rows = [("Total project cost (incl. capitalised interest)", money(k.get("total_project_cost"))),
            ("Bank loan", money(k.get("total_debt"))),
            ("Own money (incl. any top-up)", money(k.get("total_equity"))),
            ("Stabilised annual NOI", money(k.get("stabilised_noi"))),
            ("Yield on cost", pct(k.get("yield_on_cost"))),
            ("Average DSCR (operating years)", times(k.get("avg_dscr"))),
            ("Weakest-year DSCR", times(k.get("min_dscr"))),
            ("Sponsor top-up needed", money(k.get("funding_gap"))),
            ("Project IRR (pre-tax)", pct(k.get("project_irr")) or "n/a"),
            ("Equity IRR", pct(k.get("equity_irr")) or "n/a"),
            ("Share of profit from the assumed sale", pct(k.get("sale_share_of_profit"))),
            ("Bank verdict", str(k.get("bank_verdict") or "") or None)]
    return [{"label": a, "value": b} for a, b in rows if b is not None]


def _commercial_model(data: bytes, r: dict, project) -> dict:
    """The Commercial workbook's pieces, in the same shape build_model returns."""
    from services import commercial_report as crep
    view = crep.bank_loan_view(data)
    k = view["kpis"]
    if not k or k.get("total_project_cost") is None:
        raise HTTPException(status_code=409, detail="The Real Estate model calculated no figures.")
    tier = view["verdict"]
    by_key = {t["key"]: t for t in view["tables"]}
    yearly = [t for t in view["tables"] if t["key"] != "co_monthly_cash"]
    logger.info("real estate (commercial): project=%s verdict=%s avg_dscr=%s checks=%s",
                getattr(project, "id", None), tier[0] if tier else None, k.get("avg_dscr"),
                {c["name"][:20]: c["value"] for c in view["checks"]})
    return {
        "recalc": data,
        "derived_kpis": _commercial_kpi_rows(k),
        "consistency": view["checks"],
        "excel_summary": crep.financial_summary(data) or None,
        "statement_tables": yearly or None,
        "key_assumptions": crep.key_assumptions(data, r["assumed"],
                                                space_mix=r["values"].get("space_mix")) or None,
        "verdict_info": f"{tier[0]} — {tier[1]}." if tier else "",
        "real_estate": {
            "segment": "commercial",
            "note": view["note"],
            "verdict": list(tier) if tier else None,
            "kpis": k,
            "monthly_cash": by_key.get("co_monthly_cash"),
            "limitations": view["limitations"],
            "notes": r.get("notes") or [],
            "assumed": [list(x) for x in r["assumed"]],
        },
    }


def _mx_cover(v):
    from services.mixed_use_report import fmt_cover
    return fmt_cover(v) if isinstance(v, (int, float)) else None


def _mixed_kpi_rows(k: dict) -> list:
    def money(v):
        return f"₹{v:,.0f}" if isinstance(v, (int, float)) else None

    def pct(v):
        return f"{v:.1%}" if isinstance(v, (int, float)) else None

    def times(v):
        return f"{v:.2f}x" if isinstance(v, (int, float)) else None

    rows = [("Total land & construction cost", money(k.get("total_development_cost"))),
            ("Flat sales booked", money(k.get("sales_booked"))),
            ("Commercial rent (60 months)", money(k.get("rental_income"))),
            ("Net profit after tax", money(k.get("net_profit"))),
            ("Bank loan sanctioned", money(k.get("loan_sanctioned"))),
            ("Own money", money(k.get("funded_by_equity"))),
            ("Funding gap (extra own money needed)", money(k.get("funding_gap"))),
            ("Weakest repayment-year DSCR", _mx_cover(k.get("min_dscr"))),
            ("Average DSCR (repayment years)", times(k.get("avg_dscr"))),
            ("Weakest interest cover", times(k.get("min_interest_cover"))),
            ("Loan to cost", pct(k.get("loan_to_cost"))),
            ("Debt : equity", times(k.get("debt_equity"))),
            ("Loan outstanding at month 60", money(k.get("loan_at_month_60"))),
            ("Project IRR (pre-tax)", pct(k.get("project_irr")) or "n/a"),
            ("Equity IRR", pct(k.get("equity_irr")) or "n/a"),
            ("Commercial yield on cost", pct(k.get("yield_on_cost"))),
            ("Bank verdict", str(k.get("bank_verdict") or "") or None)]
    return [{"label": a, "value": b} for a, b in rows if b is not None]


def _mixed_model(data: bytes, r: dict, project) -> dict:
    """The mixed-use workbook's pieces, in the same shape build_model returns."""
    from services import mixed_use_report as mrep
    view = mrep.bank_loan_view(data)
    k = view["kpis"]
    if not k or k.get("total_development_cost") is None or not k.get("bank_verdict"):
        raise HTTPException(status_code=409, detail="The Real Estate model calculated no figures.")
    tier = view["verdict"]
    by_key = {t["key"]: t for t in view["tables"]}
    yearly = [t for t in view["tables"] if t["key"] != "mx_monthly_cash"]
    logger.info("real estate (mixed-use): project=%s verdict=%s min_dscr=%s checks=%s",
                getattr(project, "id", None), tier[0] if tier else None, k.get("min_dscr"),
                {c["name"][:20]: c["value"] for c in view["checks"]})
    return {
        "recalc": data,
        "derived_kpis": _mixed_kpi_rows(k),
        "consistency": view["checks"],
        "excel_summary": mrep.financial_summary(data) or None,
        "statement_tables": yearly or None,
        "key_assumptions": mrep.key_assumptions(data, r["assumed"],
                                                unit_mix=r["values"].get("unit_mix"),
                                                space_mix=r["values"].get("space_mix")) or None,
        "verdict_info": f"{tier[0]} — {tier[1]}." if tier else "",
        "real_estate": {
            "segment": "mixed",
            "note": view["note"],
            "verdict": list(tier) if tier else None,
            "covenants": view["covenants"],
            "kpis": k,
            "monthly_cash": by_key.get("mx_monthly_cash"),
            "limitations": view["limitations"],
            "notes": r.get("notes") or [],
            "assumed": [list(x) for x in r["assumed"]],
        },
    }


# ── download / review ─────────────────────────────────────────────────────────
def word_report(model: dict, project: dict, short: bool = False) -> bytes:
    """The Real Estate Word report (long or short), built from the stored model's workbook
    figures by services/real_estate_word.py -- never the Bank Loan CMA layout."""
    from services import real_estate_word as rew
    return rew.build(model, project, short=short)


def fill_ai_sections(model: dict, project: dict) -> bool:
    """Part B: the written sections of the long Word report (services/real_estate_ai.py --
    data-only, guarded), plus the References when generation could not write them. Runs
    once per stored model; True when the model changed and must be saved."""
    from services import real_estate_ai as ai
    changed = False
    try:
        changed = ai.fill(model, project)
    except Exception:
        logger.warning("real estate: written sections failed", exc_info=True)
    if not model.get("references") and not model.get("re_references_tried"):
        model["re_references_tried"] = True          # one attempt per stored model
        changed = True
        try:
            from agents.references_agent import references_agent
            refs = references_agent(project)
            if refs:
                model["references"] = refs
        except Exception:
            logger.warning("real estate: references not written", exc_info=True)
    return changed


def excel_file(answers: dict, project, slug: str) -> tuple:
    """(bytes, filename, media) for the Excel download: the recalculated Residential
    workbook (the filled one when LibreOffice is unavailable; Excel recomputes on open)."""
    data = filled_workbook(answers, project)
    from services.recalc_service import libreoffice_available, recalculate_xlsx
    if libreoffice_available():
        try:
            data = recalculate_xlsx(data)
        except Exception:
            logger.warning("real estate: download recalc failed; serving filled workbook",
                           exc_info=True)
    name = ("mixed_use_real_estate_model" if is_mixed(answers) else
            "commercial_real_estate_model" if is_commercial(answers) else "real_estate_model")
    return (data, f"{slug}_{name}.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def _commercial_review_fields(answers: dict, project) -> list:
    from services import commercial_reconcile as cr
    r = cr.reconcile(answers, project)
    assumed = {lbl for lbl, _, _ in r["assumed"]}
    out = []
    for key, val in r["values"].items():
        if key == "space_mix" or key.startswith("dscr_"):
            continue
        label = cr.LABELS.get(key, key)
        out.append({"key": key, "label": label + (" (assumed)" if label in assumed else ""),
                    "value": val if not hasattr(val, "isoformat") else val.strftime("%b %Y"),
                    "type": "text" if isinstance(val, str) else "number", "options": None})
    for i, s in enumerate(r["values"].get("space_mix") or [], 1):
        out.append({"key": f"space_mix_{i}", "label": f"Space type {i}",
                    "value": f"{s['name']}: {s['share']:.0%} of area @ ₹{s['rent']:,.0f}/sq ft/month"
                             f" + ₹{s.get('cam') or 0:,.0f} CAM",
                    "type": "text", "options": None})
    return out


def _mixed_review_fields(answers: dict, project) -> list:
    from services import mixed_use_reconcile as mr
    r = mr.reconcile(answers, project)
    assumed = {lbl for lbl, _, _ in r["assumed"]}
    out = []
    for key, val in r["values"].items():
        if key in ("unit_mix", "space_mix"):
            continue
        label = mr.LABELS.get(key, key)
        out.append({"key": key, "label": label + (" (assumed)" if label in assumed else ""),
                    "value": val if not hasattr(val, "isoformat") else val.strftime("%b %Y"),
                    "type": "text" if isinstance(val, str) else "number", "options": None})
    for i, u in enumerate(r["values"].get("unit_mix") or [], 1):
        out.append({"key": f"unit_mix_{i}", "label": f"Flat type {i}",
                    "value": f"{u['name']}: {u['units']} flats × {u['size_sqft']:,.0f} sq ft "
                             f"@ ₹{u['price_per_sqft']:,.0f}/sq ft",
                    "type": "text", "options": None})
    for i, s in enumerate(r["values"].get("space_mix") or [], 1):
        out.append({"key": f"space_mix_{i}", "label": f"Space type {i}",
                    "value": f"{s['name']}: {s['area_sqft']:,.0f} sq ft @ "
                             f"₹{s['rent_per_sqft_month']:,.0f}/sq ft/month",
                    "type": "text", "options": None})
    return out


def review_fields(answers: dict, project) -> list:
    """The reconciled inputs, labelled, for the review screen (plain keys, not Sheet!Cell)."""
    if is_mixed(answers):
        return _mixed_review_fields(answers, project)
    if is_commercial(answers):
        return _commercial_review_fields(answers, project)
    r = rr.reconcile(answers, project)
    assumed = {lbl for lbl, _, _ in r["assumed"]}
    out = []
    for key, val in r["values"].items():
        if key == "unit_mix":
            continue
        label = rr.LABELS.get(key, key)
        out.append({"key": key, "label": label + (" (assumed)" if label in assumed else ""),
                    "value": val if not hasattr(val, "isoformat") else val.strftime("%b %Y"),
                    "type": "text" if isinstance(val, str) else "number", "options": None})
    for i, u in enumerate(r["values"].get("unit_mix") or [], 1):
        out.append({"key": f"unit_mix_{i}", "label": f"Unit type {i}",
                    "value": f"{u['name']}: {u['units']} units × {u['size_sqft']:,.0f} sq ft "
                             f"@ ₹{u['price_per_sqft']:,.0f}/sq ft",
                    "type": "text", "options": None})
    return out
