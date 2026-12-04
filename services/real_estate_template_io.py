"""
real_estate_template_io.py

Fill the Residential Real Estate workbook with inputs and read the results back.

REAL ESTATE ONLY. Nothing here imports or touches Bank Loan / CMA / Feasibility code, and
nothing outside Real Estate imports this module. It is not wired into any router yet.

The workbook does all the maths (~7,000 live formulas over a fixed 60-month timeline):
Assumptions -> Timeline -> Sales -> Revenue -> Construction -> OpEx -> P&L -> CashFlow
-> BalanceSheet -> Valuation -> Scenario -> Dashboard. This module only:
  1. knows WHICH cells are inputs (INPUTS) and which are results (OUTPUTS),
  2. validates the values before they are written,
  3. writes them into a COPY of the template, optionally recalculates, reads results.

UNITS (same as the workbook): money in full RUPEES (not lakh), area in SQ FT, month
numbers 1..60, every percentage a FRACTION (0.25 = 25 percent, never 25).

What the workbook actually uses (checked formula by formula): price is ONE blended
rate per sq ft (C25) and the average unit size is saleable area / units. The Unit Mix
table (rows 18-21) and land area (C11) are display only. When a unit mix is supplied,
`unit_mix_to_inputs` derives units, saleable area and the blended rate from it so the
model and the table can never disagree.

Any number of unit types is accepted (up to MAX_UNIT_TYPES, a sanity cap). The table has
only 4 rows, so `display_unit_mix` shows the first 3 types as they are and folds the rest
into one "Others" row whose units, size and rate are chosen so that row's value
(units x size x rate) is exactly the sum of the folded types. The template is unchanged.
"""

from __future__ import annotations

import datetime as _dt
import os
import shutil
from typing import Dict, Iterable, List, Optional

from openpyxl import load_workbook

TEMPLATE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "templates", "real_estate", "Residential_Real_Estate_Model.xlsx")

HORIZON_MONTHS = 60          # the workbook's timeline is fixed at 60 columns (C..BJ)
MAX_UNIT_TYPES = 50          # sanity cap; any count is fine, the table folds extras
DISPLAY_ROWS = 4             # Unit Mix rows 18..21 in the template

# key -> (sheet, cell, kind).  kind: text | date | number | percent | month | integer
INPUTS: Dict[str, tuple] = {
    # 1. Project overview
    "project_name":              ("Assumptions", "C5", "text"),
    "location":                  ("Assumptions", "C6", "text"),
    "start_date":                ("Assumptions", "C7", "date"),
    # 2. Land & area
    "land_area_sqft":            ("Assumptions", "C11", "number"),   # display only
    "saleable_area_sqft":        ("Assumptions", "C12", "number"),
    "total_units":               ("Assumptions", "C13", "integer"),
    # 4. Pricing & revenue
    "base_price_per_sqft":       ("Assumptions", "C25", "number"),
    "price_escalation":          ("Assumptions", "C26", "percent"),
    "other_income_pct":          ("Assumptions", "C27", "percent"),
    # 5. Sales & launch
    "launch_month":              ("Assumptions", "C30", "month"),
    "sales_period_months":       ("Assumptions", "C31", "integer"),
    "sales_velocity_per_month":  ("Assumptions", "C32", "number"),
    # 6. Construction & development cost
    "land_cost":                 ("Assumptions", "C35", "number"),
    "construction_cost_per_sqft": ("Assumptions", "C36", "number"),
    "approvals_cost":            ("Assumptions", "C37", "number"),
    "design_fees_pct":           ("Assumptions", "C38", "percent"),
    "contingency_pct":           ("Assumptions", "C39", "percent"),
    "construction_start_month":  ("Assumptions", "C40", "month"),
    "construction_months":       ("Assumptions", "C41", "integer"),
    # 7. Operating expenses
    "marketing_pct":             ("Assumptions", "C44", "percent"),
    "brokerage_pct":             ("Assumptions", "C45", "percent"),
    "admin_per_month":           ("Assumptions", "C46", "number"),
    "salaries_per_month":        ("Assumptions", "C47", "number"),
    # 8. Collection schedule (must add up to 100%)
    "collect_at_booking":        ("Assumptions", "C50", "percent"),
    "collect_during_construction": ("Assumptions", "C51", "percent"),
    "collect_at_possession":     ("Assumptions", "C52", "percent"),
    # 9. Financing
    "debt":                      ("Assumptions", "C56", "number"),
    "interest_rate":             ("Assumptions", "C57", "percent"),
    "loan_drawdown_month":       ("Assumptions", "C58", "month"),
    "loan_repayment_month":      ("Assumptions", "C59", "month"),
    "equity":                    ("Assumptions", "C60", "number"),
    # 10. Tax & valuation
    "tax_rate":                  ("Assumptions", "C63", "percent"),
    "discount_rate":             ("Assumptions", "C64", "percent"),
    # Scenario sheet: % change vs base (may be negative)
    "upside_price_change":       ("Scenario", "C6", "change"),
    "upside_cost_change":        ("Scenario", "C7", "change"),
    "upside_volume_change":      ("Scenario", "C8", "change"),
    "downside_price_change":     ("Scenario", "D6", "change"),
    "downside_cost_change":      ("Scenario", "D7", "change"),
    "downside_volume_change":    ("Scenario", "D8", "change"),
}

# Display-only / defaulted inputs; every other key must be supplied.
OPTIONAL = {
    "land_area_sqft", "upside_price_change", "upside_cost_change", "upside_volume_change",
    "downside_price_change", "downside_cost_change", "downside_volume_change",
}
SCENARIO_DEFAULTS = {
    "upside_price_change": 0.10, "upside_cost_change": -0.05, "upside_volume_change": 0.0,
    "downside_price_change": -0.10, "downside_cost_change": 0.10, "downside_volume_change": 0.0,
}

# Unit Mix rows (display + cross-check only): name A, units C, size D, price E
UNIT_MIX_ROWS = (18, 19, 20, 21)

# name -> (sheet, cell)  single value   |   (sheet, row) 60 monthly values C..BJ
OUTPUTS = {
    "total_revenue":         ("Valuation", "B13"),
    "total_development_cost": ("Valuation", "B14"),
    "total_operating_expenses": ("Valuation", "B15"),
    "total_interest":        ("Valuation", "B16"),
    "net_profit":            ("Valuation", "B17"),
    "profit_margin":         ("Valuation", "B18"),
    "roe":                   ("Valuation", "B21"),
    "roi":                   ("Valuation", "B22"),
    "project_irr":           ("Valuation", "B25"),
    "equity_irr":            ("Valuation", "B27"),
    "npv":                   ("Valuation", "B28"),
    "equity_multiple":       ("Valuation", "B29"),
    "peak_funding":          ("Valuation", "B30"),
    "payback_months":        ("Valuation", "B31"),
    "units_sold":            ("Sales", "B10"),
    "total_collections":     ("Revenue", "B20"),
    "total_tax":             ("P&L", "B23"),
    "ebitda":                ("P&L", "B17"),
    "closing_cash":          ("CashFlow", "B28"),
    "closing_debt":          ("CashFlow", "B22"),
    "possession_month":      ("Assumptions", "C66"),
    "collection_check":      ("Assumptions", "C53"),
    # monthly rows
    "balance_check_monthly": ("BalanceSheet", 18),       # must be 0 every month
    "net_cash_flow_monthly": ("CashFlow", 26),
    "closing_cash_monthly":  ("CashFlow", 28),
    "revenue_monthly":       ("P&L", 8),
    "net_profit_monthly":    ("P&L", 24),
    "project_cash_flow_monthly": ("Valuation", 8),
    # scenario table (Base, Upside, Downside)
    "scenario_revenue":      ("Scenario", "B11:D11"),
    "scenario_cost":         ("Scenario", "B12:D12"),
    "scenario_profit":       ("Scenario", "B13:D13"),
    "scenario_margin":       ("Scenario", "B14:D14"),
}
YEARLY_DASHBOARD_ROWS = {   # Dashboard E..I = Year 1..5
    "bookings": 6, "collections": 7, "development_cost": 8, "operating_expenses": 9,
    "ebitda": 10, "net_profit": 11, "closing_cash": 12,
}


# ── validation ───────────────────────────────────────────────────────────────
def missing_inputs(values: dict) -> List[str]:
    return [k for k in INPUTS if k not in values and k not in OPTIONAL]


def _is_num(v) -> bool:
    return (not isinstance(v, bool) and isinstance(v, (int, float))
            and v == v and v not in (float("inf"), float("-inf")))


def validate(values: dict, allow_missing: bool = False) -> None:
    """Raise ValueError with every problem found, so one call reports them all."""
    errors: List[str] = []
    unknown = [k for k in values if k not in INPUTS and k != "unit_mix"]
    if unknown:
        errors.append(f"unknown input keys: {unknown}")
    if not allow_missing:
        miss = missing_inputs(values)
        if miss:
            errors.append(f"missing inputs: {miss}")

    for k, v in values.items():
        if k not in INPUTS:
            continue
        kind = INPUTS[k][2]
        if kind == "text":
            if not isinstance(v, str) or not v.strip():
                errors.append(f"{k} must be non-empty text")
            continue
        if kind == "date":
            if not isinstance(v, (_dt.date, _dt.datetime)):
                errors.append(f"{k} must be a date, got {v!r}")
            continue
        if not _is_num(v):
            errors.append(f"{k} must be a finite number, got {v!r}")
            continue
        if kind == "change":
            if not -1 < v <= 1:
                errors.append(f"{k}={v} must be a fraction between -1 and 1 (0.10 = +10%)")
            continue
        if v < 0:
            errors.append(f"{k} cannot be negative ({v})")
        if kind == "percent" and v > 1:
            errors.append(f"{k}={v} looks like a whole percent; give a fraction (0.25 for 25%)")
        if kind in ("integer", "month") and int(v) != v:
            errors.append(f"{k} must be a whole number, got {v}")
        if kind == "month" and v != 0 and not 1 <= v <= HORIZON_MONTHS:
            errors.append(f"{k}={v} must be a month number 1..{HORIZON_MONTHS}")

    g = values.get
    # cross-field rules (only when the fields involved are present and numeric)
    if all(_is_num(g(k)) for k in ("collect_at_booking", "collect_during_construction",
                                   "collect_at_possession")):
        s = g("collect_at_booking") + g("collect_during_construction") + g("collect_at_possession")
        if abs(s - 1) > 1e-6:
            errors.append(f"collection percentages add up to {s:.4f}, must be 1 (100%)")
    if _is_num(g("construction_start_month")) and _is_num(g("construction_months")):
        if g("construction_months") < 1:
            errors.append("construction_months must be at least 1")
        elif g("construction_start_month") < 1:
            errors.append("construction_start_month must be 1..60")
        elif g("construction_start_month") + g("construction_months") > HORIZON_MONTHS:
            errors.append(
                f"construction ends after month {HORIZON_MONTHS} "
                f"(start {g('construction_start_month')} + {g('construction_months')} months); "
                "possession would fall outside the model")
    if _is_num(g("launch_month")) and _is_num(g("sales_period_months")):
        if g("launch_month") < 1:
            errors.append("launch_month must be 1..60")
        if g("sales_period_months") < 1:
            errors.append("sales_period_months must be at least 1")
    if _is_num(g("debt")) and g("debt") > 0:
        dd, rp = g("loan_drawdown_month"), g("loan_repayment_month")
        if _is_num(dd) and _is_num(rp):
            if dd < 1:
                errors.append("a loan needs loan_drawdown_month 1..60")
            if rp <= dd:
                errors.append("loan_repayment_month must come after loan_drawdown_month")
    if _is_num(g("total_units")) and g("total_units") < 1:
        errors.append("total_units must be at least 1")
    if _is_num(g("saleable_area_sqft")) and g("saleable_area_sqft") <= 0:
        errors.append("saleable_area_sqft must be more than 0")

    mix = values.get("unit_mix")
    if mix is not None:
        try:
            unit_mix_to_inputs(mix)
        except ValueError as e:
            errors.append(str(e))

    if errors:
        raise ValueError("; ".join(errors))


def unit_mix_to_inputs(unit_mix: list) -> dict:
    """[{name, units, size_sqft, price_per_sqft}, ...] (1..MAX_UNIT_TYPES rows) ->
    {total_units, saleable_area_sqft, base_price_per_sqft} (price weighted by AREA,
    because revenue = area x rate)."""
    if not isinstance(unit_mix, list) or not 1 <= len(unit_mix) <= MAX_UNIT_TYPES:
        raise ValueError(f"unit_mix must be a list of 1..{MAX_UNIT_TYPES} unit types")
    units = area = value = 0.0
    for i, row in enumerate(unit_mix, 1):
        try:
            n, s, p = row["units"], row["size_sqft"], row["price_per_sqft"]
        except (KeyError, TypeError):
            raise ValueError(f"unit_mix row {i} needs units, size_sqft and price_per_sqft")
        if not all(_is_num(x) and x > 0 for x in (n, s, p)) or int(n) != n:
            raise ValueError(f"unit_mix row {i} needs positive numbers (whole units)")
        units += n
        area += n * s
        value += n * s * p
    return {"total_units": int(units), "saleable_area_sqft": area,
            "base_price_per_sqft": value / area}


def display_unit_mix(unit_mix: list) -> list:
    """The rows written to the 4-row Unit Mix table. Up to 4 types: as given. More: the
    first 3 as given plus one "Others (n types)" row -- total units, area-weighted size and
    value-weighted rate of the rest, so units x size x rate equals their combined value."""
    unit_mix_to_inputs(unit_mix)                      # same checks as the model inputs
    if len(unit_mix) <= DISPLAY_ROWS:
        return list(unit_mix)
    head, rest = unit_mix[:DISPLAY_ROWS - 1], unit_mix[DISPLAY_ROWS - 1:]
    t = unit_mix_to_inputs(rest)
    return head + [{"name": f"Others ({len(rest)} types)",
                    "units": t["total_units"],
                    "size_sqft": t["saleable_area_sqft"] / t["total_units"],
                    "price_per_sqft": t["base_price_per_sqft"]}]


# ── workbook I/O ─────────────────────────────────────────────────────────────
def fill_inputs(values: dict, out_path: str, template_path: str = TEMPLATE_PATH,
                allow_missing: bool = False) -> str:
    """Copy the template to out_path and write the inputs. Formulas are untouched.
    `values` may carry a `unit_mix` list; it fills the Unit Mix table and, for any of
    total_units / saleable_area_sqft / base_price_per_sqft not given, derives them."""
    values = dict(values)
    mix = values.pop("unit_mix", None)
    if mix is not None:
        for k, v in unit_mix_to_inputs(mix).items():
            values.setdefault(k, v)
    for k, v in SCENARIO_DEFAULTS.items():
        values.setdefault(k, v)
    validate({**values, **({"unit_mix": mix} if mix is not None else {})}, allow_missing)

    wb = load_workbook(template_path)
    for k, v in values.items():
        sheet, cell, _ = INPUTS[k]
        wb[sheet][cell].value = v
    if mix is not None:
        ws = wb["Assumptions"]
        for row, item in zip(UNIT_MIX_ROWS, display_unit_mix(mix)):
            ws[f"A{row}"].value = str(item.get("name") or f"Type {row - 17}")[:60]
            ws[f"C{row}"].value = item["units"]
            ws[f"D{row}"].value = item["size_sqft"]
            ws[f"E{row}"].value = item["price_per_sqft"]
    wb.save(out_path)
    return out_path


def recalculate(path: str) -> str:
    """Recalculate with headless LibreOffice (the server's existing recalc service) and
    overwrite `path` with cached values. Raises RuntimeError if LibreOffice is missing."""
    from services import recalc_service   # read-only use of the shared recalc helper
    if not recalc_service.libreoffice_available():
        raise RuntimeError("LibreOffice not found; open the file in Excel to recalculate")
    with open(path, "rb") as f:
        data = recalc_service.recalculate_xlsx(f.read())
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    shutil.move(tmp, path)
    return path


def read_outputs(path: str, names: Optional[Iterable[str]] = None) -> dict:
    """Read results from a recalculated file. Cell -> value, row -> 60 monthly values,
    range -> list, plus `yearly` (Dashboard Year 1..5 roll-up) when names is None."""
    wb = load_workbook(path, data_only=True)
    out = {}
    for name in (names or OUTPUTS):
        sheet, where = OUTPUTS[name]
        ws = wb[sheet]
        if isinstance(where, int):
            out[name] = [c.value for c in ws[f"C{where}:BJ{where}"][0]]
        elif ":" in where:
            out[name] = [c.value for c in ws[where][0]]
        else:
            out[name] = ws[where].value
    if names is None:
        ws = wb["Dashboard"]
        out["yearly"] = {k: [c.value for c in ws[f"E{r}:I{r}"][0]]
                         for k, r in YEARLY_DASHBOARD_ROWS.items()}
    return out


def sanity_problems(outputs: dict) -> List[str]:
    """Checks every filled model must pass before a report is written from it."""
    p = []
    bc = outputs.get("balance_check_monthly") or []
    if any(not _is_num(x) or abs(x) > 1 for x in bc):
        p.append("balance sheet does not balance in every month")
    if _is_num(outputs.get("collection_check")) and abs(outputs["collection_check"] - 1) > 1e-6:
        p.append("collection percentages do not add up to 100%")
    if _is_num(outputs.get("total_revenue")) and outputs["total_revenue"] <= 0:
        p.append("no revenue: check launch month, sales period and velocity")
    return p
