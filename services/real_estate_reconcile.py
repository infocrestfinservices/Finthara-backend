"""
real_estate_reconcile.py

Turns the Real Estate chat's answers (purpose_answers) into the Residential workbook's
inputs -- deterministically, with no LLM involved. REAL ESTATE ONLY: nothing outside
Real Estate imports this module, and it imports nothing from Bank Loan / Feasibility.

Unlike Feasibility, the AI never picks workbook cells here. The chat only collects plain
answers under fixed keys (see frontend/src/lib/realEstatePrompt.js); this module:
  1. reads every answer leniently: "15 crore", "₹45,000", "2.5 cr", "50 lakh", "10.5%", 25
     (taken as 25%) -- all become plain rupees / fractions;
  2. fills anything the client did not give from a documented default (Assumption Sheet
     India values where it has them, otherwise a stated Finthara default) and RECORDS it,
     so the report can say exactly which figures were assumed;
  3. derives the timing the client rarely knows (launch, sales period, velocity, loan
     drawdown / repayment) from the construction schedule;
  4. validates the result with real_estate_template_io.validate.

Money is in full RUPEES, area in SQ FT, months are month numbers 1..60.
"""

from __future__ import annotations

import datetime as _dt
import logging
import math
import re
from typing import List, Optional, Tuple

from services import real_estate_template_io as rio

logger = logging.getLogger("real_estate")

# answer key -> (default, where the default comes from). Shown in the report when used.
DEFAULTS = {
    "price_escalation":   (0.07,   "Assumption Sheet (India house-price growth)"),
    "tax_rate":           (0.2517, "Assumption Sheet (India corporate tax)"),
    "discount_rate":      (0.12,   "Finthara default"),
    "other_income_pct":   (0.0,    "Finthara default"),
    "design_fees_pct":    (0.05,   "Finthara default"),
    "contingency_pct":    (0.05,   "Finthara default"),
    "marketing_pct":      (0.03,   "Finthara default"),
    "brokerage_pct":      (0.02,   "Finthara default"),
    "admin_per_month":    (0.0,    "not provided"),
    "salaries_per_month": (0.0,    "not provided"),
    "interest_rate":      (0.105,  "Finthara default"),
    "collect_at_booking":          (0.10, "construction-linked plan default"),
    "collect_during_construction": (0.70, "construction-linked plan default"),
    "collect_at_possession":       (0.20, "construction-linked plan default"),
    "construction_start_month":    (4,    "Finthara default"),
}
APPROVALS_PCT_OF_CONSTRUCTION = 0.03     # approvals default when not given

# What the chat MUST collect; everything else has a default or is derived.
REQUIRED = ("land_cost", "construction_cost_per_sqft", "construction_months", "own_contribution")

LABELS = {
    "price_escalation": "Selling-price escalation a year",
    "tax_rate": "Corporate tax rate",
    "discount_rate": "Discount rate for NPV",
    "other_income_pct": "Other income (% of sales)",
    "design_fees_pct": "Design & professional fees (% of construction)",
    "contingency_pct": "Contingency (% of construction)",
    "marketing_pct": "Sales & marketing (% of sales)",
    "brokerage_pct": "Brokerage (% of sales)",
    "admin_per_month": "Admin & overheads (₹ a month)",
    "salaries_per_month": "Salaries (₹ a month)",
    "interest_rate": "Loan interest rate",
    "collect_at_booking": "Collected at booking",
    "collect_during_construction": "Collected during construction",
    "collect_at_possession": "Collected at possession",
    "construction_start_month": "Construction starts (month no.)",
    "approvals_cost": "Approvals & permits (₹)",
    "launch_month": "Sales launch (month no.)",
    "sales_period_months": "Sales period (months)",
    "sales_velocity_per_month": "Units sold a month",
    "loan_drawdown_month": "Loan drawn (month no.)",
    "loan_repayment_month": "Loan repaid (month no.)",
    "start_date": "Projection start",
    "project_name": "Project name",
    "location": "Location",
}

_MULT = (
    (r"(crores?|cr\.?)$", 1e7),
    (r"(lakhs?|lacs?|lac|l)$", 1e5),
    (r"(thousand|k)$", 1e3),
)
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


# ── lenient readers ─────────────────────────────────────────────────────────
def money(v) -> Optional[float]:
    """12000000 | "1.2 crore" | "₹ 45,000" | "50 lakh" | "2.5cr" -> rupees (float)."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) if v == v else None
    s = str(v).lower().replace("₹", "").replace("rs.", "").replace("rs", "")
    s = s.replace("inr", "").replace(",", "").replace("/-", "").strip()
    s = re.sub(r"\s*(per|a|/)\s*(month|sq\.?\s*ft|sqft).*$", "", s).strip()
    mult = 1.0
    for pat, m in _MULT:
        if re.search(pat, s):
            s, mult = re.sub(pat, "", s).strip(), m
            break
    try:
        return float(s) * mult
    except ValueError:
        return None


def fraction(v) -> Optional[float]:
    """0.25 | 25 | "25%" | "10.5 %" -> 0.25 / 0.105. A number above 1 is a whole percent."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, str):
        s = v.strip().replace("%", "").strip()
        try:
            f = float(s)
        except ValueError:
            return None
        return f / 100 if (f > 1 or "%" in v) else f
    if isinstance(v, (int, float)) and v == v:
        return v / 100 if v > 1 else float(v)
    return None


def whole(v) -> Optional[int]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return int(round(v)) if v == v else None
    m = re.search(r"\d+(\.\d+)?", str(v).replace(",", ""))
    if not m:
        return None
    n = float(m.group())
    if re.search(r"\b(years?|yrs?)\b", str(v).lower()):
        n *= 12                           # "3 years" of construction -> 36 months
    return int(round(n))


def start_date(v) -> Optional[_dt.datetime]:
    """date | "2027-01-01" | "Jan 2027" | "January 2027" -> first of that month."""
    if isinstance(v, _dt.datetime):
        return v.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if isinstance(v, _dt.date):
        return _dt.datetime(v.year, v.month, 1)
    if not isinstance(v, str):
        return None
    s = v.strip().lower()
    m = re.match(r"(\d{4})-(\d{1,2})", s)
    if m:
        return _dt.datetime(int(m.group(1)), int(m.group(2)), 1)
    m = re.match(r"([a-z]{3})[a-z]*[\s,-]+(\d{4})", s)
    if m and m.group(1) in _MONTHS:
        return _dt.datetime(int(m.group(2)), _MONTHS[m.group(1)], 1)
    return None


def _next_month_start(today: Optional[_dt.date] = None) -> _dt.datetime:
    d = today or _dt.date.today()
    return _dt.datetime(d.year + (d.month == 12), d.month % 12 + 1, 1)


def _unit_mix(raw) -> Optional[list]:
    if not isinstance(raw, list) or not raw:
        return None
    rows = []
    for r in raw:
        if not isinstance(r, dict):
            return None
        rows.append({"name": str(r.get("name") or r.get("type") or "").strip()[:60]
                     or f"Type {len(rows) + 1}",
                     "units": whole(r.get("units")),
                     "size_sqft": money(r.get("size_sqft")),
                     "price_per_sqft": money(r.get("price_per_sqft"))})
    return rows


# ── main entry ─────────────────────────────────────────────────────────────
def reconcile(answers: dict, project=None, today: Optional[_dt.date] = None) -> dict:
    """answers (purpose_answers) -> {"values", "assumed", "missing", "errors"}.

    values  -- workbook inputs ready for real_estate_template_io.fill_inputs (may hold a
               "unit_mix" list); only meaningful when missing and errors are empty.
    assumed -- [(label, shown value, source)] for every figure the client did not give.
    missing -- required answers that were not given (the chat must ask for them).
    errors  -- validation problems left after reconciling.
    """
    a = dict(answers or {})
    v: dict = {}
    assumed: List[Tuple[str, str, str]] = []

    def note(key, shown, source):
        assumed.append((LABELS.get(key, key), shown, source))

    # project identity
    name = (a.get("project_name") or getattr(project, "title", None) or "").strip()
    v["project_name"] = name or "Residential Project"
    if not name:
        note("project_name", v["project_name"], "not provided")
    loc = (a.get("location") or getattr(project, "location", None) or "").strip()
    v["location"] = loc or "India"
    if not loc:
        note("location", v["location"], "not provided")
    sd = start_date(a.get("start_date"))
    if sd is None:
        sd = _next_month_start(today)
        note("start_date", sd.strftime("%b %Y"), "next month (not provided)")
    v["start_date"] = sd

    # units, area, price: a unit mix wins; else the three totals
    mix = _unit_mix(a.get("unit_mix"))
    if mix:
        v["unit_mix"] = mix
    else:
        units, area, price = (whole(a.get("total_units")), money(a.get("saleable_area_sqft")),
                              money(a.get("price_per_sqft") or a.get("base_price_per_sqft")))
        size = money(a.get("avg_unit_size_sqft"))
        if area is None and units and size:
            area = units * size
        for k, x in (("total_units", units), ("saleable_area_sqft", area),
                     ("base_price_per_sqft", price)):
            if x is not None:
                v[k] = x
    land_area = money(a.get("land_area_sqft"))
    if land_area is not None:
        v["land_area_sqft"] = land_area

    # money the client gives
    for k in ("land_cost", "construction_cost_per_sqft"):
        x = money(a.get(k))
        if x is not None:
            v[k] = x
    cm = whole(a.get("construction_months"))
    if cm is not None:
        v["construction_months"] = cm
    # loan / own money: the answer, else the project's own column (the chat puts both there)
    debt = money(a.get("loan_amount") if "loan_amount" in a else a.get("debt"))
    if debt is None:
        debt = money(getattr(project, "loan_amount", None))
    v["debt"] = debt or 0.0
    eq = money(a.get("own_contribution") if "own_contribution" in a else a.get("equity"))
    if eq is None:
        eq = money(getattr(project, "own_contribution", None))
    if eq is not None:
        v["equity"] = eq

    # percentages & monthly costs: given, else default (recorded)
    pct_keys = ("price_escalation", "tax_rate", "discount_rate", "other_income_pct",
                "design_fees_pct", "contingency_pct", "marketing_pct", "brokerage_pct",
                "interest_rate", "collect_at_booking", "collect_during_construction",
                "collect_at_possession")
    given_collect = [fraction(a.get(k)) for k in
                     ("collect_at_booking", "collect_during_construction", "collect_at_possession")]
    use_default_collect = (any(x is None for x in given_collect)
                           or abs(sum(given_collect) - 1) > 1e-6)
    for k in pct_keys:
        if k.startswith("collect_") and use_default_collect:
            v[k] = DEFAULTS[k][0]
            note(k, f"{v[k] * 100:.0f}%", DEFAULTS[k][1])
            continue
        if k == "interest_rate" and not v["debt"]:
            v[k] = 0.0
            continue
        x = fraction(a.get(k))
        if x is None:
            x = DEFAULTS[k][0]
            note(k, f"{x * 100:.2f}%", DEFAULTS[k][1])
        v[k] = x
    for k in ("admin_per_month", "salaries_per_month"):
        x = money(a.get(k))
        if x is None:
            x = DEFAULTS[k][0]
            note(k, f"₹{x:,.0f}", DEFAULTS[k][1])
        v[k] = x

    # timing: construction start, then everything derived from it
    cs = whole(a.get("construction_start_month"))
    if cs is None or cs < 1:
        cs = DEFAULTS["construction_start_month"][0]
        note("construction_start_month", str(cs), DEFAULTS["construction_start_month"][1])
    v["construction_start_month"] = cs
    possession = cs + (v.get("construction_months") or 0)

    lm = whole(a.get("launch_month"))
    if lm is None or lm < 1:
        lm = cs
        note("launch_month", str(lm), "same month as construction start")
    v["launch_month"] = lm

    sp = whole(a.get("sales_period_months"))
    if sp is None or sp < 1:
        sp = max(1, min((v.get("construction_months") or 24) + 12,
                        rio.HORIZON_MONTHS + 1 - lm))
        note("sales_period_months", str(sp), "construction period + 12 months")
    v["sales_period_months"] = sp

    units_total = (sum(r["units"] or 0 for r in mix) if mix else v.get("total_units")) or 0
    vel = money(a.get("sales_velocity_per_month"))
    if vel is None or vel <= 0:
        vel = math.ceil(units_total / sp) if units_total else 0
        note("sales_velocity_per_month", str(vel), "all units sold within the sales period")
    elif units_total and vel * sp < units_total:
        logger.info("real_estate: velocity %s x %s months sells fewer than %s units",
                    vel, sp, units_total)
    v["sales_velocity_per_month"] = vel

    ap = money(a.get("approvals_cost"))
    if ap is None:
        area = (sum((r["units"] or 0) * (r["size_sqft"] or 0) for r in mix) if mix
                else v.get("saleable_area_sqft")) or 0
        ap = round(area * (v.get("construction_cost_per_sqft") or 0)
                   * APPROVALS_PCT_OF_CONSTRUCTION)
        note("approvals_cost", f"₹{ap:,.0f}", "3% of construction cost (Finthara default)")
    v["approvals_cost"] = ap

    if v["debt"]:
        dd = whole(a.get("loan_drawdown_month"))
        if dd is None or dd < 1:
            dd = cs
            note("loan_drawdown_month", str(dd), "drawn when construction starts")
        rp = whole(a.get("loan_repayment_month"))
        if rp is None or rp <= dd:
            rp = min(max(possession + 6, dd + 1), rio.HORIZON_MONTHS)
            note("loan_repayment_month", str(rp), "6 months after possession")
        v["loan_drawdown_month"], v["loan_repayment_month"] = dd, rp
    else:
        v["loan_drawdown_month"] = v["loan_repayment_month"] = 0

    missing = [k for k in REQUIRED
               if k not in v and not (k == "own_contribution" and "equity" in v)]
    if not mix and not all(k in v for k in ("total_units", "saleable_area_sqft",
                                            "base_price_per_sqft")):
        missing.append("unit_mix (or total_units + saleable_area_sqft + price_per_sqft)")

    errors: List[str] = []
    if not missing:
        try:
            check = dict(v)
            if mix:
                check.update(rio.unit_mix_to_inputs(mix))   # raises on a bad mix
            rio.validate(check)
        except ValueError as exc:
            errors = [e.strip() for e in str(exc).split(";")]
    if is_contractor(a):
        errors.append(CONTRACTOR_MESSAGE)
    return {"values": v, "assumed": assumed, "missing": missing, "errors": errors}



# ── developer or contractor? ─────────────────────────────────────────────────
# The Residential model is for a DEVELOPER who builds and sells units. A construction
# CONTRACTOR (paid by others to build) earns contract income and needs a different model,
# so such a project must not be filled into this workbook. The chat asks the question and
# stores the answer under "business_model".
CONTRACTOR_MESSAGE = ("This project is construction work on contract, not a develop-and-"
                      "sell project; the Real Estate model does not apply")
_CONTRACTOR_WORDS = ("contractor", "contract", "theka", "theke", "epc", "civil work",
                     "construction services", "builds for others", "for clients")


def is_contractor(answers: dict) -> bool:
    """True when the chat recorded that the client builds for others on contract."""
    bm = str((answers or {}).get("business_model") or "").casefold()
    if not bm or "develop" in bm or "sell" in bm:
        return False
    return any(w in bm for w in _CONTRACTOR_WORDS)
