"""
mixed_use_template_io.py

Inputs and outputs of the RESIDENTIAL-CUM-COMMERCIAL (mixed-use) real estate workbook:
flats built and SOLD plus commercial space built and LEASED, in one project, 60 months.
REAL ESTATE ONLY: nothing outside Real Estate imports this, and it never touches the
Residential or Commercial workbooks or any Bank Loan / Feasibility file.

Template: templates/real_estate/Mixed_Use_Real_Estate_Model.xlsx -- the user's corrected
model (Residential-cum-Commercial_feasibility_model_CORRECTED.xlsx) with ONE cell changed,
agreed 25 Nov 2026 (option A): Checks!D23 (funding gap) says REVIEW instead of FAIL. The
funding gap is still a FAILED covenant test on the Bank Verdict sheet (row 53); without
the change it was counted a second time as "Model integrity checks" FAILED (row 55).
A filled copy is written for every project; the template itself is never modified.

Layout (Assumptions sheet): label in column B, VALUE in column C. Unit types are rows
20-23 (name C, units D, size E, price per sq ft F, sales start G, selling months H); space
types are rows 32-35 (name C, leasable area D, occupancy E, rent per sq ft per month F,
lease-up start G, lease-up ramp months H).

UNITS (same as the workbook): money in full RUPEES, area in SQ FT, rent in RUPEES PER SQ
FT PER MONTH, month numbers 1..60, every percentage a FRACTION (0.75, never 75).

FIXED choices (never asked, always written): currency INR; no cash buffer; surplus cash
is kept in the project (not distributed); customer balances still unpaid at month 60 are
NOT counted as realised; DSCR basis 1 (annual cash flow only -- the template's strict
basis); covenant thresholds = the template's own examples (min DSCR 1.20, min interest
cover 1.50, max loan-to-cost 60%, max debt:equity 2.0) -- agreed 25 Nov 2026.
"""

from __future__ import annotations

import datetime as _dt
import os
from typing import Dict, Iterable, List, Optional

from openpyxl import load_workbook

TEMPLATE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "templates", "real_estate", "Mixed_Use_Real_Estate_Model.xlsx")

HORIZON_MONTHS = 60
UNIT_ROWS = (20, 21, 22, 23)
SPACE_ROWS = (32, 33, 34, 35)
MAX_TYPES = 50                       # sanity cap; more than 4 fold into an "Others" row

# key -> (sheet, cell, kind).  kind: text | date | number | percent | month | integer |
# ratio | flag (0 / 1)
INPUTS: Dict[str, tuple] = {
    # 1. Project information
    "project_name":                ("Assumptions", "C6", "text"),
    "location":                    ("Assumptions", "C7", "text"),
    "currency":                    ("Assumptions", "C8", "text"),
    "start_date":                  ("Assumptions", "C9", "date"),
    # 2. Timeline
    "construction_start_month":    ("Assumptions", "C12", "month"),
    "construction_months":         ("Assumptions", "C13", "month"),
    "land_payment_month":          ("Assumptions", "C14", "month"),
    "admin_first_month":           ("Assumptions", "C15", "month"),
    "admin_last_month":            ("Assumptions", "C16", "month"),
    # 3. Residential (unit rows written separately)
    "price_escalation":            ("Assumptions", "C24", "percent"),
    "down_payment_pct":            ("Assumptions", "C25", "percent"),
    "balance_collection_months":   ("Assumptions", "C26", "integer"),
    # 4. Commercial (space rows written separately)
    "rent_escalation":             ("Assumptions", "C36", "percent"),
    "exit_cap_rate":               ("Assumptions", "C38", "percent"),
    "selling_cost_pct":            ("Assumptions", "C39", "percent"),
    "exit_tax_rate":               ("Assumptions", "C40", "percent"),
    # 5. Land & construction
    "land_cost":                   ("Assumptions", "C43", "number"),
    "buildable_area_sqft":         ("Assumptions", "C44", "number"),
    "construction_cost_per_sqft":  ("Assumptions", "C45", "number"),
    "soft_cost_pct":               ("Assumptions", "C46", "percent"),
    "contingency_pct":             ("Assumptions", "C47", "percent"),
    # 6. Operating expenses
    "property_management_pct":     ("Assumptions", "C58", "percent"),
    "maintenance_per_sqft_month":  ("Assumptions", "C59", "number"),
    "property_tax_per_year":       ("Assumptions", "C60", "number"),
    "insurance_per_year":          ("Assumptions", "C61", "number"),
    "admin_per_month":             ("Assumptions", "C62", "number"),
    "marketing_pct":               ("Assumptions", "C63", "percent"),
    "depreciation_rate":           ("Assumptions", "C64", "percent"),
    # 7. Financing
    "equity":                      ("Assumptions", "C68", "number"),
    "equity_first_month":          ("Assumptions", "C69", "month"),
    "equity_months":               ("Assumptions", "C70", "month"),
    "loan_amount":                 ("Assumptions", "C71", "number"),
    "loan_land_pct":               ("Assumptions", "C72", "percent"),
    "loan_construction_pct":       ("Assumptions", "C73", "percent"),
    "interest_rate":               ("Assumptions", "C74", "percent"),
    "processing_fee_pct":          ("Assumptions", "C75", "percent"),
    "processing_fee_month":        ("Assumptions", "C76", "month"),
    "moratorium_months":           ("Assumptions", "C77", "integer"),
    "repayment_months":            ("Assumptions", "C78", "integer"),
    "capitalise_interest":         ("Assumptions", "C79", "flag"),
    # 8. Financial parameters
    "discount_rate":               ("Assumptions", "C84", "percent"),
    "tax_rate":                    ("Assumptions", "C85", "percent"),
    "distribute_surplus":          ("Assumptions", "C86", "flag"),
    "min_cash_buffer":             ("Assumptions", "C87", "number"),
    "count_unpaid_balance":        ("Assumptions", "C88", "flag"),
    # 9. Bank covenants
    "dscr_basis":                  ("Assumptions", "C91", "integer"),
    "min_dscr":                    ("Assumptions", "C92", "ratio"),
    "min_interest_cover":          ("Assumptions", "C93", "ratio"),
    "max_loan_to_cost":            ("Assumptions", "C94", "percent"),
    "max_debt_equity":             ("Assumptions", "C95", "ratio"),
}
OPTIONAL = {"admin_first_month", "admin_last_month"}     # blank -> month 1 / month 60
FIXED = {"currency": "INR", "min_cash_buffer": 0.0, "distribute_surplus": 0,
         "count_unpaid_balance": 0, "dscr_basis": 1}
COVENANTS = {"min_dscr": 1.20, "min_interest_cover": 1.50, "max_loan_to_cost": 0.60,
             "max_debt_equity": 2.0}

# name -> (sheet, cell)
OUTPUTS = {
    # Bank Verdict
    "loan_sanctioned":         ("Bank Verdict", "C4"),
    "loan_drawn":              ("Bank Verdict", "C5"),
    "peak_loan":               ("Bank Verdict", "C6"),
    "interest_accrued":        ("Bank Verdict", "C7"),
    "interest_capitalised":    ("Bank Verdict", "C8"),
    "processing_fee":          ("Bank Verdict", "C9"),
    "repayment_start_month":   ("Bank Verdict", "C10"),
    "repayment_end_month":     ("Bank Verdict", "C11"),
    "loan_at_month_60":        ("Bank Verdict", "C12"),
    "loan_repaid_month":       ("Bank Verdict", "C13"),
    "land_and_construction":   ("Bank Verdict", "C16"),
    "funded_by_loan":          ("Bank Verdict", "C17"),
    "funded_by_equity":        ("Bank Verdict", "C18"),
    "funding_gap":             ("Bank Verdict", "C19"),
    "funded_by_collections":   ("Bank Verdict", "C20"),
    "min_dscr":                ("Bank Verdict", "C40"),
    "avg_dscr":                ("Bank Verdict", "C41"),
    "min_interest_cover":      ("Bank Verdict", "C42"),
    "loan_to_cost":            ("Bank Verdict", "C43"),
    "debt_equity":             ("Bank Verdict", "C44"),
    "asset_cover":             ("Bank Verdict", "C45"),
    "bank_verdict_text":       ("Bank Verdict", "B58"),
    # Returns
    "sales_booked":            ("Returns", "C4"),
    "residential_revenue":     ("Returns", "C5"),
    "rental_income":           ("Returns", "C6"),
    "total_revenue":           ("Returns", "C7"),
    "collections":             ("Returns", "C8"),
    "development_cost":        ("Returns", "C9"),
    "operating_expenses":      ("Returns", "C10"),
    "finance_costs":           ("Returns", "C11"),
    "profit_before_tax":       ("Returns", "C14"),
    "income_tax":              ("Returns", "C15"),
    "net_profit":              ("Returns", "C16"),
    "profit_margin":           ("Returns", "C17"),
    "residential_margin":      ("Returns", "C18"),
    "roi_on_cost":             ("Returns", "C19"),
    "net_exit_value":          ("Returns", "C22"),
    "project_irr":             ("Returns", "C23"),
    "project_npv":             ("Returns", "C24"),
    "payback_month":           ("Returns", "C25"),
    "peak_funding":            ("Returns", "C26"),
    "equity_invested":         ("Returns", "C29"),
    "equity_irr":              ("Returns", "C31"),
    "equity_multiple":         ("Returns", "C33"),
    "equity_payback_month":    ("Returns", "C34"),
    "commercial_noi_run_rate": ("Returns", "C52"),
    "commercial_cost":         ("Returns", "C53"),
    "yield_on_cost":           ("Returns", "C54"),
    "gross_exit_value":        ("Returns", "C55"),
    "breakeven_occupancy":     ("Returns", "C63"),
    # Assumptions (calculated)
    "total_units":             ("Assumptions", "C27"),
    "saleable_area_sqft":      ("Assumptions", "C28"),
    "leasable_area_sqft":      ("Assumptions", "C37"),
    "total_development_cost":  ("Assumptions", "C52"),
    "residential_share":       ("Assumptions", "C55"),
    "operations_start_month":  ("Assumptions", "C65"),
    # Checks
    "checks_overall":          ("Checks", "C4"),
}
CHECK_ROWS = range(7, 25)            # Checks: name B, value C, status D
COVENANT_ROWS = range(49, 56)        # Bank Verdict: test B, actual C, required D, result E


# ── validation ────────────────────────────────────────────────────────────────
def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def missing_inputs(values: dict) -> List[str]:
    return [k for k in INPUTS if k not in OPTIONAL and k not in FIXED and k not in COVENANTS
            and values.get(k) is None]


def unit_mix_totals(unit_mix: list) -> dict:
    """[{name, units, size_sqft, price_per_sqft, sales_start, sales_months}] -> totals."""
    if not isinstance(unit_mix, list) or not 1 <= len(unit_mix) <= MAX_TYPES:
        raise ValueError(f"unit_mix must list 1..{MAX_TYPES} unit types")
    units = area = value = 0.0
    for i, u in enumerate(unit_mix, 1):
        try:
            n, s, p = u["units"], u["size_sqft"], u["price_per_sqft"]
            st, sm = u["sales_start"], u["sales_months"]
        except (KeyError, TypeError):
            raise ValueError(f"unit type {i} needs units, size, price and a sales window")
        if not all(_is_num(x) and x > 0 for x in (n, s, p)):
            raise ValueError(f"unit type {i} needs a positive number of units, size and price")
        if not (_is_num(st) and 1 <= st <= HORIZON_MONTHS and int(st) == st):
            raise ValueError(f"unit type {i}: sales must start in a month 1..{HORIZON_MONTHS}")
        if not (_is_num(sm) and sm >= 1 and int(sm) == sm):
            raise ValueError(f"unit type {i}: the selling period must be at least 1 month")
        units += n
        area += n * s
        value += n * s * p
    return {"units": units, "area": area, "value": value}


def space_mix_totals(space_mix: list) -> dict:
    """[{name, area_sqft, occupancy, rent_per_sqft_month, leaseup_start, leaseup_months}]."""
    if not isinstance(space_mix, list) or not 1 <= len(space_mix) <= MAX_TYPES:
        raise ValueError(f"space_mix must list 1..{MAX_TYPES} space types")
    area = rent = 0.0
    for i, s in enumerate(space_mix, 1):
        try:
            a, o, r = s["area_sqft"], s["occupancy"], s["rent_per_sqft_month"]
            st, rm = s["leaseup_start"], s["leaseup_months"]
        except (KeyError, TypeError):
            raise ValueError(f"space type {i} needs an area, occupancy, rent and lease-up timing")
        if not (_is_num(a) and a > 0 and _is_num(r) and r > 0):
            raise ValueError(f"space type {i} needs a positive leasable area and rent")
        if not (_is_num(o) and 0 < o <= 1):
            raise ValueError(f"space type {i}: occupancy must be a fraction above 0 and up to 1")
        if not (_is_num(st) and 1 <= st <= HORIZON_MONTHS and int(st) == st):
            raise ValueError(f"space type {i}: lease-up must start in a month 1..{HORIZON_MONTHS}")
        if not (_is_num(rm) and rm >= 0 and int(rm) == rm):
            raise ValueError(f"space type {i}: the lease-up ramp must be 0 or more whole months")
        area += a
        rent += a * o * r
    return {"area": area, "monthly_rent": rent}


def validate(values: dict, allow_missing: bool = False) -> None:
    """Raise ValueError listing every problem (not just the first)."""
    errors: List[str] = []
    unknown = [k for k in values if k not in INPUTS and k not in ("unit_mix", "space_mix")]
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
        if kind == "flag" and v not in (0, 1):
            errors.append(f"{k} must be 0 or 1")
        if kind in ("number", "ratio") and v < 0:
            errors.append(f"{k} cannot be negative")
    g = values.get
    cs, cm = g("construction_start_month"), g("construction_months")
    if _is_num(cs) and _is_num(cm) and cs + cm - 1 > HORIZON_MONTHS:
        errors.append("construction must finish inside the 60-month model")
    if _is_num(g("buildable_area_sqft")) and g("buildable_area_sqft") <= 0:
        errors.append("buildable_area_sqft must be more than 0")
    um, sm = g("unit_mix"), g("space_mix")
    ut = st = None
    for mix, fn in ((um, unit_mix_totals), (sm, space_mix_totals)):
        if mix is None:
            continue
        try:
            if fn is unit_mix_totals:
                ut = fn(mix)
            else:
                st = fn(mix)
        except ValueError as e:
            errors.append(str(e))
    if ut and st and _is_num(g("buildable_area_sqft")) and \
            g("buildable_area_sqft") + 0.5 < ut["area"] + st["area"]:
        errors.append(f"the built-up area ({g('buildable_area_sqft'):,.0f} sq ft) is smaller "
                      f"than the flats ({ut['area']:,.0f}) plus the commercial space "
                      f"({st['area']:,.0f}) put together")
    if errors:
        raise ValueError("; ".join(errors))


# ── more than 4 types -> "Others" ─────────────────────────────────────────────
def display_unit_mix(unit_mix: list) -> list:
    """Up to 4 as given; more -> first 3 + "Others (n types)" with the same total units,
    area and sales value (size = area / units, price = value / area) and the widest sales
    window of the folded types."""
    unit_mix_totals(unit_mix)
    if len(unit_mix) <= len(UNIT_ROWS):
        return list(unit_mix)
    head, rest = unit_mix[:len(UNIT_ROWS) - 1], unit_mix[len(UNIT_ROWS) - 1:]
    t = unit_mix_totals(rest)
    start = min(u["sales_start"] for u in rest)
    end = max(u["sales_start"] + u["sales_months"] - 1 for u in rest)
    return head + [{"name": f"Others ({len(rest)} types)", "units": t["units"],
                    "size_sqft": t["area"] / t["units"], "price_per_sqft": t["value"] / t["area"],
                    "sales_start": start, "sales_months": end - start + 1}]


def display_space_mix(space_mix: list) -> list:
    """Up to 4 as given; more -> first 3 + "Others (n types)" with the same total area and
    stabilised rent (occupancy area-weighted, rent per occupied sq ft) and the earliest
    lease-up start / longest ramp of the folded types."""
    space_mix_totals(space_mix)
    if len(space_mix) <= len(SPACE_ROWS):
        return list(space_mix)
    head, rest = space_mix[:len(SPACE_ROWS) - 1], space_mix[len(SPACE_ROWS) - 1:]
    area = sum(s["area_sqft"] for s in rest)
    occupied = sum(s["area_sqft"] * s["occupancy"] for s in rest)
    rent = sum(s["area_sqft"] * s["occupancy"] * s["rent_per_sqft_month"] for s in rest)
    return head + [{"name": f"Others ({len(rest)} types)", "area_sqft": area,
                    "occupancy": occupied / area, "rent_per_sqft_month": rent / occupied,
                    "leaseup_start": min(s["leaseup_start"] for s in rest),
                    "leaseup_months": max(s["leaseup_months"] for s in rest)}]


def folded_timing_differs(mix: list, start_key: str, len_key: str, rows: int = 4) -> bool:
    """True when types folded into "Others" had different timing (the fold is then an
    approximation of their timing; totals stay exact)."""
    rest = mix[rows - 1:] if len(mix) > rows else []
    return len({(x[start_key], x[len_key]) for x in rest}) > 1


# ── workbook I/O ──────────────────────────────────────────────────────────────
def fill_inputs(values: dict, out_path: str, template_path: str = TEMPLATE_PATH,
                allow_missing: bool = False) -> str:
    """Copy the template to out_path with the inputs written in. Formulas are untouched.
    `values` must carry `unit_mix` and `space_mix` lists. FIXED and COVENANTS are always
    written."""
    values = dict(values)
    units = values.pop("unit_mix", None)
    spaces = values.pop("space_mix", None)
    values.update(FIXED)
    values.update(COVENANTS)
    if (units is None or spaces is None) and not allow_missing:
        raise ValueError("unit_mix and space_mix are required")
    validate({**values, **({"unit_mix": units} if units is not None else {}),
              **({"space_mix": spaces} if spaces is not None else {})}, allow_missing)
    wb = load_workbook(template_path)
    for k, v in values.items():
        sheet, cell, _ = INPUTS[k]
        wb[sheet][cell].value = v
    ws = wb["Assumptions"]
    if units is not None:
        rows = display_unit_mix(units)
        for i, r in enumerate(UNIT_ROWS):
            item = rows[i] if i < len(rows) else None
            if item is None:
                continue                                 # unused row stays blank
            ws[f"C{r}"].value = str(item.get("name") or f"Unit type {i + 1}")[:60]
            ws[f"D{r}"].value = item["units"]
            ws[f"E{r}"].value = item["size_sqft"]
            ws[f"F{r}"].value = item["price_per_sqft"]
            ws[f"G{r}"].value = int(item["sales_start"])
            ws[f"H{r}"].value = int(item["sales_months"])
    if spaces is not None:
        rows = display_space_mix(spaces)
        for i, r in enumerate(SPACE_ROWS):
            item = rows[i] if i < len(rows) else None
            if item is None:
                continue
            ws[f"C{r}"].value = str(item.get("name") or f"Space type {i + 1}")[:60]
            ws[f"D{r}"].value = item["area_sqft"]
            ws[f"E{r}"].value = item["occupancy"]
            ws[f"F{r}"].value = item["rent_per_sqft_month"]
            ws[f"G{r}"].value = int(item["leaseup_start"])
            ws[f"H{r}"].value = int(item["leaseup_months"])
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
