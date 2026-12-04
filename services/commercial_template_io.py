"""
commercial_template_io.py

Inputs and outputs of the COMMERCIAL real estate workbook (build -> lease -> stabilise ->
exit; office / retail / warehouse). REAL ESTATE ONLY: nothing outside Real Estate imports
this, and it never touches the Residential workbook or any Bank Loan / Feasibility file.

Template: templates/real_estate/Commercial_Real_Estate_Model.xlsx -- the user's corrected
model (COMMERCIAL_REAL_ESTATE_MODEL_CORRECTED.xlsx), copied unchanged. A filled copy is
written for every project; the template itself is never modified.

Layout (Assumptions sheet): label in column B, VALUE in column C, unit in column D. The
space mix is rows 32-35: name B, share of leasable area C, base rent D, CAM E.

UNITS (same as the workbook): money in full RUPEES, area in SQ FT, rent and CAM in
RUPEES PER SQ FT PER MONTH, month numbers 1..60, every percentage a FRACTION (0.75, never 75).

Minimum Cash Buffer (C59) is ALWAYS written as 0. In this template a buffer above zero is
injected as a "sponsor top-up" in month 1 and turns the bank verdict into FUNDING GAP even
when no money is short (checked: buffer 0 -> BANKABLE, buffer 50 lakh -> FUNDING GAP).
Decided 25 Nov 2026: do not ask for it, keep it 0.
"""

from __future__ import annotations

import datetime as _dt
import os
from typing import Dict, Iterable, List, Optional

from openpyxl import load_workbook

TEMPLATE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "templates", "real_estate", "Commercial_Real_Estate_Model.xlsx")

HORIZON_MONTHS = 60
SPACE_ROWS = (32, 33, 34, 35)            # Office / Retail / Warehouse / Other in the template
MAX_SPACE_TYPES = 20                     # sanity cap; more than 4 fold into the last row

# key -> (sheet, cell, kind).  kind: text | date | number | percent | month | integer | ratio
INPUTS: Dict[str, tuple] = {
    # 1. Project & leasable area
    "start_date":                 ("Assumptions", "C5", "date"),
    "built_up_area_sqft":         ("Assumptions", "C6", "number"),
    "leasable_efficiency":        ("Assumptions", "C7", "percent"),
    "phases":                     ("Assumptions", "C9", "integer"),
    # 2. Timeline
    "construction_months":        ("Assumptions", "C13", "month"),
    "leaseup_months":             ("Assumptions", "C14", "month"),
    # 3. Development costs
    "land_cost":                  ("Assumptions", "C18", "number"),
    "hard_cost_per_sqft":         ("Assumptions", "C19", "number"),
    "soft_cost_pct":              ("Assumptions", "C21", "percent"),
    "contingency_pct":            ("Assumptions", "C22", "percent"),
    # 4. Revenue & leasing (the space mix is written separately)
    "rent_escalation":            ("Assumptions", "C40", "percent"),
    "stabilised_occupancy":       ("Assumptions", "C41", "percent"),
    "security_deposit_months":    ("Assumptions", "C42", "number"),
    # 5. Operating expenses
    "property_management_pct":    ("Assumptions", "C45", "percent"),
    "repairs_per_sqft_month":     ("Assumptions", "C46", "number"),
    "property_tax_per_sqft_year": ("Assumptions", "C47", "number"),
    "insurance_per_sqft_year":    ("Assumptions", "C48", "number"),
    "utilities_per_sqft_month":   ("Assumptions", "C49", "number"),
    "other_opex_pct":             ("Assumptions", "C50", "percent"),
    # 6. Financing
    "loan_to_cost":               ("Assumptions", "C53", "percent"),
    "interest_rate":              ("Assumptions", "C54", "percent"),
    "loan_tenure_months":         ("Assumptions", "C55", "integer"),
    "moratorium_months":          ("Assumptions", "C56", "integer"),
    "interest_reserve_months":    ("Assumptions", "C57", "integer"),
    "min_cash_buffer":            ("Assumptions", "C59", "number"),
    # 7. Tax & depreciation
    "depreciable_life_years":     ("Assumptions", "C67", "integer"),
    "tax_rate":                   ("Assumptions", "C68", "percent"),
    # 8. Exit
    "exit_cap_rate":              ("Assumptions", "C71", "percent"),
    "selling_cost_pct":           ("Assumptions", "C72", "percent"),
    "exit_month":                 ("Assumptions", "C73", "month"),
    "exit_cap_step":              ("Assumptions", "C75", "percent"),
    # 9. Bank verdict thresholds (Bank Loan CMA standard)
    "dscr_strong_avg":            ("Assumptions", "C78", "ratio"),
    "dscr_strong_min":            ("Assumptions", "C79", "ratio"),
    "dscr_bankable_avg":          ("Assumptions", "C80", "ratio"),
    "dscr_bankable_min":          ("Assumptions", "C81", "ratio"),
}
OPTIONAL = {"start_date", "exit_month"}            # blank -> the workbook's own default
FIXED = {"min_cash_buffer": 0.0}                   # see the module note
DSCR_STANDARD = {"dscr_strong_avg": 1.5, "dscr_strong_min": 1.25,
                 "dscr_bankable_avg": 1.2, "dscr_bankable_min": 1.0}

# name -> (sheet, cell)
OUTPUTS = {
    "base_development_cost":   ("Valuation & ROI", "C5"),
    "capitalised_interest":    ("Valuation & ROI", "C6"),
    "total_project_cost":      ("Valuation & ROI", "C7"),
    "total_debt":              ("Valuation & ROI", "C8"),
    "planned_equity":          ("Valuation & ROI", "C9"),
    "sponsor_top_up":          ("Valuation & ROI", "C10"),
    "total_equity":            ("Valuation & ROI", "C11"),
    "peak_equity_outlay":      ("Valuation & ROI", "C12"),
    "stabilised_noi":          ("Valuation & ROI", "C14"),
    "yield_on_cost":           ("Valuation & ROI", "C15"),
    "operating_profit_pre_tax": ("Valuation & ROI", "C16"),
    "gain_on_sale":            ("Valuation & ROI", "C17"),
    "net_profit":              ("Valuation & ROI", "C18"),
    "sale_share_of_profit":    ("Valuation & ROI", "C19"),
    "roi_on_equity":           ("Valuation & ROI", "C20"),
    "project_irr":             ("Valuation & ROI", "C22"),
    "equity_irr":              ("Valuation & ROI", "C23"),
    "equity_irr_cap_lower":    ("Valuation & ROI", "C24"),
    "equity_irr_cap_higher":   ("Valuation & ROI", "C25"),
    "equity_irr_cap_higher2":  ("Valuation & ROI", "C26"),
    "equity_multiple":         ("Valuation & ROI", "C27"),
    "cash_on_cash":            ("Valuation & ROI", "C28"),
    "equity_payback_month":    ("Valuation & ROI", "C29"),
    "exit_month_used":         ("Valuation & ROI", "C31"),
    "gross_exit_value":        ("Valuation & ROI", "C32"),
    "net_exit_to_equity":      ("Valuation & ROI", "C36"),
    "leasable_area_sqft":      ("Assumptions", "C8"),
    "blended_rent":            ("Assumptions", "C37"),
    "blended_cam":             ("Assumptions", "C38"),
    "mix_status":              ("Assumptions", "D36"),
    "dscr_years_counted":      ("Bank Loan & DSCR", "C16"),
    "avg_dscr":                ("Bank Loan & DSCR", "C17"),
    "min_dscr":                ("Bank Loan & DSCR", "C18"),
    "funding_gap":             ("Bank Loan & DSCR", "C19"),
    "funding_status":          ("Bank Loan & DSCR", "C20"),
    "dscr_verdict":            ("Bank Loan & DSCR", "C21"),
    "bank_verdict":            ("Bank Loan & DSCR", "C22"),
    "bank_what_to_do":         ("Bank Loan & DSCR", "C23"),
    "bank_evidence_note":      ("Bank Loan & DSCR", "C24"),
    "checks_overall":          ("Checks & Notes", "C15"),
}
CHECK_ROWS = range(5, 15)              # Checks & Notes: name B, result C, detail D
SIMPLIFICATION_ROWS = range(29, 37)    # Checks & Notes: stated simplifications (column B)


# ── validation ────────────────────────────────────────────────────────────────
def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def missing_inputs(values: dict) -> List[str]:
    return [k for k in INPUTS if k not in OPTIONAL and k not in FIXED
            and values.get(k) is None]


def validate(values: dict, allow_missing: bool = False) -> None:
    """Raise ValueError listing every problem (not just the first)."""
    errors: List[str] = []
    unknown = [k for k in values if k not in INPUTS and k != "space_mix"]
    if unknown:
        errors.append("unknown inputs: " + ", ".join(sorted(unknown)))
    if not allow_missing:
        miss = missing_inputs(values)
        if miss:
            errors.append("missing inputs: " + ", ".join(miss))
    for k, v in values.items():
        if k not in INPUTS or v is None:
            continue
        kind = INPUTS[k][2]
        if kind == "text":
            continue
        if kind == "date":
            if not isinstance(v, (_dt.date, _dt.datetime)):
                errors.append(f"{k} must be a date")
            continue
        if not _is_num(v):
            errors.append(f"{k} must be a number")
            continue
        if kind == "percent" and not 0 <= v <= 1:
            errors.append(f"{k} must be a fraction between 0 and 1 (got {v})")
        if kind == "month" and not (1 <= v <= HORIZON_MONTHS and int(v) == v):
            errors.append(f"{k} must be a whole month number 1..{HORIZON_MONTHS}")
        if kind == "integer" and (v < 0 or int(v) != v):
            errors.append(f"{k} must be a whole number of 0 or more")
        if kind in ("number", "ratio") and v < 0:
            errors.append(f"{k} cannot be negative")
    g = values.get
    if _is_num(g("built_up_area_sqft")) and g("built_up_area_sqft") <= 0:
        errors.append("built_up_area_sqft must be more than 0")
    if _is_num(g("leasable_efficiency")) and g("leasable_efficiency") <= 0:
        errors.append("leasable_efficiency must be more than 0")
    if _is_num(g("loan_to_cost")) and g("loan_to_cost") >= 1:
        errors.append("the loan cannot be the whole project cost (loan_to_cost must be below 100%)")
    c, lu = g("construction_months"), g("leaseup_months")
    if _is_num(c) and c >= HORIZON_MONTHS:
        errors.append("construction must finish before month 60")
    if _is_num(c) and _is_num(lu) and c + lu > HORIZON_MONTHS:
        errors.append("construction + lease-up must fit inside the 60-month model")
    ex = g("exit_month")
    if _is_num(ex) and _is_num(c) and ex <= c:
        errors.append("exit_month must come after construction ends")
    if _is_num(g("phases")) and g("phases") < 1:
        errors.append("phases must be at least 1")
    mix = values.get("space_mix")
    if mix is not None:
        try:
            space_mix_totals(mix)
        except ValueError as e:
            errors.append(str(e))
    if errors:
        raise ValueError("; ".join(errors))


# ── space mix ─────────────────────────────────────────────────────────────────
def space_mix_totals(space_mix: list) -> dict:
    """[{name, share, rent, cam}] -> {"share": sum, "rent": area-weighted, "cam": ...}.
    share is a fraction of leasable area; rent and cam are ₹ per sq ft per month."""
    if not isinstance(space_mix, list) or not 1 <= len(space_mix) <= MAX_SPACE_TYPES:
        raise ValueError(f"space_mix must list 1..{MAX_SPACE_TYPES} space types")
    tot = rent = cam = 0.0
    for i, row in enumerate(space_mix, 1):
        try:
            s, r, cm = row["share"], row["rent"], row.get("cam", 0) or 0
        except (KeyError, TypeError):
            raise ValueError(f"space type {i} needs a share of area and a rent")
        if not (_is_num(s) and s > 0 and _is_num(r) and r > 0 and _is_num(cm) and cm >= 0):
            raise ValueError(f"space type {i} needs a positive share and rent (and CAM of 0 or more)")
        tot += s
        rent += s * r
        cam += s * cm
    if abs(tot - 1) > 0.0001:
        raise ValueError(f"space shares must add up to 100% (they add up to {tot:.1%})")
    return {"share": tot, "rent": rent / tot, "cam": cam / tot}


def display_space_mix(space_mix: list) -> list:
    """The rows written to the 4-row table: up to 4 as given; more -> first 3 + one
    "Others (n types)" row with their total share and area-weighted rent and CAM, so the
    workbook's own SUMPRODUCT averages come out exactly the same."""
    space_mix_totals(space_mix)
    if len(space_mix) <= len(SPACE_ROWS):
        return list(space_mix)
    head, rest = space_mix[:len(SPACE_ROWS) - 1], space_mix[len(SPACE_ROWS) - 1:]
    s = sum(x["share"] for x in rest)
    return head + [{"name": f"Others ({len(rest)} types)", "share": s,
                    "rent": sum(x["share"] * x["rent"] for x in rest) / s,
                    "cam": sum(x["share"] * (x.get("cam") or 0) for x in rest) / s}]


# ── workbook I/O ──────────────────────────────────────────────────────────────
def fill_inputs(values: dict, out_path: str, template_path: str = TEMPLATE_PATH,
                allow_missing: bool = False) -> str:
    """Copy the template to out_path with the inputs written in. Formulas are untouched.
    `values` must carry a `space_mix` list. The cash buffer is always written as 0."""
    values = dict(values)
    mix = values.pop("space_mix", None)
    values.update(FIXED)
    if mix is None and not allow_missing:
        raise ValueError("space_mix is required")
    validate({**values, **({"space_mix": mix} if mix is not None else {})}, allow_missing)
    wb = load_workbook(template_path)
    for k, v in values.items():
        sheet, cell, _ = INPUTS[k]
        wb[sheet][cell].value = v
    if mix is not None:
        ws = wb["Assumptions"]
        rows = display_space_mix(mix)
        for i, row in enumerate(SPACE_ROWS):
            item = rows[i] if i < len(rows) else None
            if item is None:                       # unused type: leave its name, clear numbers
                for col in "CDE":
                    ws[f"{col}{row}"].value = None
                continue
            ws[f"B{row}"].value = str(item.get("name") or f"Space type {i + 1}")[:60]
            ws[f"C{row}"].value = item["share"]
            ws[f"D{row}"].value = item["rent"]
            ws[f"E{row}"].value = item.get("cam") or 0
    wb.save(out_path)
    return out_path


def read_outputs(path_or_wb, names: Optional[Iterable[str]] = None) -> dict:
    wb = (load_workbook(path_or_wb, data_only=True) if isinstance(path_or_wb, str)
          else path_or_wb)
    out = {}
    for n in (names or OUTPUTS):
        sheet, cell = OUTPUTS[n]
        out[n] = wb[sheet][cell].value
    return out
