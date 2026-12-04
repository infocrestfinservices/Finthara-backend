"""
commercial_report.py

Reads the recalculated COMMERCIAL workbook into what the Bank Loan report needs: headline
KPIs, the bank verdict, the workbook's own integrity checks, year-wise tables, a 60-month
cash table, key assumptions and the model's stated simplifications. REAL ESTATE ONLY.

The bank verdict is the workbook's OWN (Bank Loan & DSCR!C22 -- DSCR over operating years
only, FUNDING GAP when the sponsor must add money, thresholds from Assumptions section 9),
so the Excel and the report can never give two answers. On top of it this module only
adds REVIEW REQUIRED when the numbers are outside a believable range or a check FAILED.

Shapes match real_estate_report.py: year-wise tables are (label, [Year1..Year5], is_heading)
rows -- at most 5 values, because the Word builder prints Year 1..5 columns.
"""

from __future__ import annotations

import logging
from io import BytesIO
from typing import List, Optional

from openpyxl import load_workbook

from services import commercial_template_io as cio

logger = logging.getLogger("real_estate")

YEARS = 5
MONTHS = cio.HORIZON_MONTHS
NEED = {"Assumptions", "P&L", "Cash Flow", "Balance Sheet", "Bank Loan & DSCR",
        "Valuation & ROI", "Checks & Notes", "Development Costs"}
MONTHLY_BASIS_NOTE = (
    "This commercial property is analysed month by month over 60 months — construction, "
    "lease-up and stabilised operation — because rent starts only as space is let. "
    "Year-wise figures are totals of those months. The bank verdict counts DSCR only for "
    "years in which the building is operating and loan instalments are due.")


def _num(v) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _open(data):
    try:
        wb = load_workbook(BytesIO(data) if isinstance(data, (bytes, bytearray)) else data,
                           data_only=True)
    except Exception:
        logger.warning("commercial_report: could not open the workbook", exc_info=True)
        return None
    return wb if NEED <= set(wb.sheetnames) else None


def _monthly(ws, row) -> List[Optional[float]]:
    return [_num(c.value) for c in ws[f"C{row}:BJ{row}"][0]]


def _sum_y(vals):
    out = []
    for y in range(YEARS):
        chunk = [v for v in vals[y * 12:(y + 1) * 12] if v is not None]
        out.append(sum(chunk) if chunk else None)
    return out


def _end_y(vals):
    return [vals[(y + 1) * 12 - 1] if len(vals) >= (y + 1) * 12 else None for y in range(YEARS)]


def _flow(ws, row, sign=1.0):
    return [None if v is None else v * sign for v in _sum_y(_monthly(ws, row))]


def _pos(ws, row):
    return _end_y(_monthly(ws, row))


def _r(label, vals):
    return (label, vals, False)


def _yearly_row(ws, row):
    """Bank Loan & DSCR keeps Year 1..5 in C..G already."""
    return [_num(ws[f"{c}{row}"].value) for c in "CDEFG"]


# ── KPIs & verdict ────────────────────────────────────────────────────────────
def headline_kpis(data) -> dict:
    wb = _open(data)
    if wb is None:
        return {}
    out = {}
    for k, v in cio.read_outputs(wb).items():
        out[k] = v if isinstance(v, str) else _num(v)
    cash = [x for x in _monthly(wb["Cash Flow"], 39) if x is not None]
    out["lowest_cash_balance"] = min(cash) if cash else None
    out["lowest_cash_month"] = cash.index(min(cash)) + 1 if cash else None
    b = wb["Bank Loan & DSCR"]
    out["dscr_by_year"] = [x if isinstance(x, (int, float)) else None
                           for x in (b[f"{c}10"].value for c in "CDEFG")]
    rev = _flow(wb["P&L"], 9)
    out["total_revenue"] = sum(x for x in rev if x) if any(rev) else None
    return out


def _irr_ok(k) -> bool:
    return isinstance(k.get("project_irr"), float) and isinstance(k.get("equity_irr"), float)


def verdict(k: dict, checks: Optional[list] = None):
    """(tier, reason) or None.
       REVIEW REQUIRED  a workbook check FAILED, or yield on cost outside 2%..30%, or an
                        average DSCR above 10 (numbers not believable)
       otherwise        the workbook's own Bank Loan & DSCR!C22: STRONG / BANKABLE /
                        NOT BANKABLE / FUNDING GAP / NO DEBT / NO DATA, with its own advice."""
    if not k or k.get("bank_verdict") is None:
        return None
    failed = [c["name"] for c in (checks or []) if c.get("value") == "FAIL"]
    if failed:
        return ("REVIEW REQUIRED", "a model check failed: " + "; ".join(failed))
    y = k.get("yield_on_cost")
    if y is not None and not 0.02 <= y <= 0.30:
        return ("REVIEW REQUIRED", f"yield on cost of {y:.1%} is outside the normal range for "
                "a commercial property and needs manual verification")
    d = k.get("avg_dscr")
    if isinstance(d, float) and d > 10:
        return ("REVIEW REQUIRED", f"an average DSCR of {d:.1f}x is not believable")
    tier = str(k["bank_verdict"]).strip()
    why = str(k.get("bank_what_to_do") or "").strip().rstrip(".")
    # The workbook's advice points at its own input section; a report reader has no such
    # section, so name what it means instead.
    why = why.replace("the thresholds set in Assumptions section 9", "the lender's DSCR bars")
    if tier in ("STRONG", "BANKABLE", "NOT BANKABLE") and isinstance(d, float):
        m = k.get("min_dscr")
        why = (f"average DSCR {d:.2f}x, weakest operating year "
               f"{m:.2f}x" if isinstance(m, float) else f"average DSCR {d:.2f}x") + \
              (f" — {why}" if why else "")
    note = str(k.get("bank_evidence_note") or "").strip()
    if note:
        why = f"{why} ({note})" if why else note
    if not _irr_ok(k):
        why = (why + "; " if why else "") + "IRR could not be calculated and is shown as n/a"
    return (tier, why)


def consistency_checks(data) -> list:
    """The workbook's 10 integrity checks. ok = PASS or INFO; WARN and FAIL are not ok."""
    wb = _open(data)
    if wb is None:
        return []
    ws = wb["Checks & Notes"]
    out = []
    for r in cio.CHECK_ROWS:
        name, res = ws[f"B{r}"].value, ws[f"C{r}"].value
        if not name:
            continue
        res = str(res or "").strip().upper()
        out.append({"name": str(name), "sheet": "Checks & Notes", "cell": f"C{r}",
                    "value": res or None, "ok": res in ("PASS", "INFO"), "tolerance": None})
    return out


def limitations(data) -> list:
    """The model's own stated simplifications (Checks & Notes), plus the buffer note."""
    wb = _open(data)
    notes = []
    if wb is not None:
        ws = wb["Checks & Notes"]
        for r in cio.SIMPLIFICATION_ROWS:
            t = ws[f"B{r}"].value
            if isinstance(t, str) and t.strip():
                notes.append(t.strip().lstrip("•").strip())
    notes.append("No minimum cash buffer is held (it is set to zero), so a funding gap is "
                 "shown only when cash would actually run short.")
    return notes


# ── tables ────────────────────────────────────────────────────────────────────
def statement_tables(data) -> list:
    """Year-wise tables (each row at most 5 values)."""
    wb = _open(data)
    if wb is None:
        return []
    pl, cf, bs, b = wb["P&L"], wb["Cash Flow"], wb["Balance Sheet"], wb["Bank Loan & DSCR"]
    ar, dc = wb["Area & Occupancy"], wb["Development Costs"]
    occ = [None if x is None else x / 12 for x in _flow(ar, 19)]
    tables = [
        {"key": "co_loan_dscr", "title": "Bank Loan & DSCR",
         "subtitle": "DSCR counts only operating years with instalments due", "rows": [
            _r("Operating months in year", _yearly_row(b, 5)),
            _r("Net operating income", _yearly_row(b, 6)),
            _r("Interest paid", _yearly_row(b, 7)),
            _r("Principal repaid", _yearly_row(b, 8)),
            _r("Total debt service", _yearly_row(b, 9)),
            _r("DSCR (x)", _yearly_row(b, 10)),
            _r("Interest cover (x)", _yearly_row(b, 11)),
            _r("Loan outstanding at year end", _yearly_row(b, 12)),
            _r("Sponsor top-up needed", _yearly_row(b, 13)),
        ]},
        {"key": "co_revenue", "title": "Leasing & Revenue",
         "subtitle": "Occupancy, rent and CAM income each year", "rows": [
            _r("Average occupancy", occ),
            _r("Gross rental income", _flow(wb["Rental Income & Revenue"], 17)),
            _r("CAM / maintenance income", _flow(wb["Rental Income & Revenue"], 18)),
            _r("Total revenue", _flow(pl, 9)),
            _r("Operating expenses", _flow(pl, 10, -1.0)),
            _r("Net operating income (NOI)", _flow(pl, 11)),
        ]},
        {"key": "co_pnl", "title": "Profit & Loss", "subtitle": "Year-wise", "rows": [
            _r("Total revenue", _flow(pl, 9)),
            _r("Operating expenses", _flow(pl, 10, -1.0)),
            _r("Net operating income", _flow(pl, 11)),
            _r("Depreciation", _flow(pl, 13, -1.0)),
            _r("Interest expense", _flow(pl, 15, -1.0)),
            _r("Gain on sale of property", _flow(pl, 16)),
            _r("Profit before tax", _flow(pl, 17)),
            _r("Tax (after loss set-off)", _flow(pl, 18, -1.0)),
            _r("Net profit after tax", _flow(pl, 19)),
        ]},
        {"key": "co_cash_flow", "title": "Cash Flow", "subtitle": "Year-wise", "rows": [
            _r("Cash flow from operations", _flow(cf, 17)),
            _r("Construction spend (incl. capitalised interest)", _flow(cf, 20)),
            _r("Net sale proceeds", _flow(cf, 21)),
            _r("Own money in (planned)", _flow(cf, 25)),
            _r("Loan drawn", _flow(cf, 26)),
            _r("Principal repaid", _flow(cf, 27)),
            _r("Loan repaid from sale", _flow(cf, 28)),
            _r("Sponsor top-up", _flow(cf, 29)),
            _r("Distribution to owners on exit", _flow(cf, 30)),
            _r("Closing cash", _pos(cf, 39)),
        ]},
        {"key": "co_balance_sheet", "title": "Balance Sheet", "subtitle": "At each year end",
         "rows": [
            _r("Cash", _pos(bs, 10)),
            _r("Net property", _pos(bs, 13)),
            _r("Total assets", _pos(bs, 14)),
            _r("Loan outstanding", _pos(bs, 17)),
            _r("Refundable security deposits", _pos(bs, 18)),
            _r("Total equity", _pos(bs, 25)),
            _r("Balance check (must be 0)", _pos(bs, 27)),
        ]},
        {"key": "co_development", "title": "Development Cost & Funding", "subtitle":
         "Year-wise spend and how it was funded", "rows": [
            _r("Base development spend", _flow(dc, 16)),
            _r("Capitalised interest", _flow(dc, 17)),
            _r("Total development spend", _flow(dc, 18)),
            _r("Loan drawn", _flow(dc, 22)),
            _r("Own money (planned)", _flow(dc, 23)),
        ]},
    ]
    return [t for t in tables
            if sum(1 for _, v, h in t["rows"] if not h and any(x for x in v if x)) >= 2]


def monthly_cash_table(data) -> dict:
    """60 rows + Total: the month-by-month view a lender reads."""
    wb = _open(data)
    if wb is None:
        return {}
    pl, cf, dc, ar = wb["P&L"], wb["Cash Flow"], wb["Development Costs"], wb["Area & Occupancy"]
    dates = [c.value for c in wb["Timeline & Construction"]["C6:BJ6"][0]]
    cols = {"Occupancy": _monthly(ar, 19), "Revenue": _monthly(pl, 9),
            "Operating costs": _monthly(pl, 10), "NOI": _monthly(pl, 11),
            "Construction spend": _monthly(dc, 18), "Loan drawn": _monthly(dc, 22),
            "Interest paid": _monthly(dc, 32), "Principal repaid": _monthly(dc, 33),
            "Sponsor top-up": _monthly(cf, 36), "Closing cash": _monthly(cf, 39),
            "Loan outstanding": _monthly(dc, 35)}
    columns = list(cols)
    flows = columns[1:9]
    rows, totals = [], {c: 0.0 for c in flows}
    for i in range(MONTHS):
        when = dates[i] if i < len(dates) else None
        try:
            label = f"M{i + 1} ({when:%b %Y})"
        except (TypeError, ValueError):
            label = f"M{i + 1}"
        vals = [cols[c][i] for c in columns]
        for c in flows:
            totals[c] += cols[c][i] or 0.0
        rows.append((label, vals, False))
    rows.append(("Total (60 months)", [None] + [totals[c] for c in flows]
                 + [cols["Closing cash"][-1], cols["Loan outstanding"][-1]], True))
    cash = [r[1][columns.index("Closing cash")] for r in rows[:MONTHS]]
    known = [c for c in cash if c is not None]
    return {"key": "co_monthly_cash", "title": "Monthly Cash Flow (60 months)",
            "subtitle": "Construction, lease-up and operation, month by month",
            "columns": columns, "rows": rows,
            "lowest_cash_row": cash.index(min(known)) if known else None}


def financial_summary(data) -> dict:
    wb = _open(data)
    if wb is None:
        return {}
    pl, cf = wb["P&L"], wb["Cash Flow"]
    rev, noi, pat = _flow(pl, 9), _flow(pl, 11), _flow(pl, 19)
    k = headline_kpis(data)
    return {
        "years": [f"Year {i + 1}" for i in range(YEARS)],
        "series": {"Revenue": rev, "Net Operating Income": noi, "Profit After Tax": pat,
                   "Closing Cash": _pos(cf, 39)},
        "ratios": {"NOI Margin": [n / r if n is not None and r else None
                                  for n, r in zip(noi, rev)],
                   "DSCR": k.get("dscr_by_year")},
        "cards": {"total_project_cost": k.get("total_project_cost"),
                  "stabilised_noi": k.get("stabilised_noi"),
                  "yield_on_cost": k.get("yield_on_cost"), "avg_dscr": k.get("avg_dscr"),
                  "equity_irr": k.get("equity_irr"), "bank_verdict": k.get("bank_verdict")},
    }


def _money(v):
    return None if v is None else f"₹{v:,.0f}"


def _pct(v):
    return None if v is None else f"{v * 100:.2f}%"


def _plain(v):
    if v is None:
        return None
    return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"


def key_assumptions(data, assumed: Optional[list] = None,
                    space_mix: Optional[list] = None) -> list:
    """(label, shown) pairs; headings have None. Defaulted rows get "(assumed: source)"."""
    wb = _open(data)
    if wb is None:
        return []
    a = wb["Assumptions"]
    g = lambda n: _num(a[cio.INPUTS[n][1]].value)              # noqa: E731
    src = {lbl: s for lbl, _, s in (assumed or [])}
    from services.commercial_reconcile import LABELS

    def row(key, shown):
        lbl = LABELS.get(key, key)
        return (f"{lbl} (assumed: {src[lbl]})" if lbl in src else lbl, shown)

    mix = []
    for item in (space_mix or []):
        mix.append((f"{item['name']} — {item['share']:.0%} of leasable area",
                    f"₹{item['rent']:,.0f}/sq ft/month rent, ₹{item.get('cam') or 0:,.0f} CAM"))
    rows = [("A. PROPERTY", None),
            row("built_up_area_sqft", _plain(g("built_up_area_sqft"))),
            row("leasable_efficiency", _pct(g("leasable_efficiency"))),
            ("Leasable area (sq ft)", _plain(_num(a["C8"].value))),
            *mix,
            ("Blended rent (₹/sq ft/month)", _plain(_num(a["C37"].value))),
            ("Blended CAM (₹/sq ft/month)", _plain(_num(a["C38"].value))),
            ("B. TIMELINE", None),
            row("construction_months", _plain(g("construction_months"))),
            row("leaseup_months", _plain(g("leaseup_months"))),
            ("C. DEVELOPMENT COST", None),
            row("land_cost", _money(g("land_cost"))),
            row("hard_cost_per_sqft", _plain(g("hard_cost_per_sqft"))),
            row("soft_cost_pct", _pct(g("soft_cost_pct"))),
            row("contingency_pct", _pct(g("contingency_pct"))),
            ("D. LEASING & RUNNING COSTS", None),
            row("rent_escalation", _pct(g("rent_escalation"))),
            row("stabilised_occupancy", _pct(g("stabilised_occupancy"))),
            row("security_deposit_months", _plain(g("security_deposit_months"))),
            row("property_management_pct", _pct(g("property_management_pct"))),
            row("repairs_per_sqft_month", _plain(g("repairs_per_sqft_month"))),
            row("property_tax_per_sqft_year", _plain(g("property_tax_per_sqft_year"))),
            row("insurance_per_sqft_year", _plain(g("insurance_per_sqft_year"))),
            row("utilities_per_sqft_month", _plain(g("utilities_per_sqft_month"))),
            row("other_opex_pct", _pct(g("other_opex_pct"))),
            ("E. LOAN", None),
            row("loan_to_cost", _pct(g("loan_to_cost"))),
            row("interest_rate", _pct(g("interest_rate"))),
            row("loan_tenure_months", _plain(g("loan_tenure_months"))),
            row("moratorium_months", _plain(g("moratorium_months"))),
            row("interest_reserve_months", _plain(g("interest_reserve_months"))),
            ("F. TAX & EXIT", None),
            row("depreciable_life_years", _plain(g("depreciable_life_years"))),
            row("tax_rate", _pct(g("tax_rate"))),
            row("exit_cap_rate", _pct(g("exit_cap_rate"))),
            row("selling_cost_pct", _pct(g("selling_cost_pct")))]
    return [(k, v) for k, v in rows if v is not None or (k[:2].rstrip(".").isalpha()
                                                         and k.isupper())]


def bank_loan_view(data) -> dict:
    k = headline_kpis(data)
    checks = consistency_checks(data)
    tables = [t for t in (monthly_cash_table(data),) if t]
    return {"note": MONTHLY_BASIS_NOTE, "kpis": k, "checks": checks,
            "verdict": verdict(k, checks), "tables": tables + statement_tables(data),
            "limitations": limitations(data)}
