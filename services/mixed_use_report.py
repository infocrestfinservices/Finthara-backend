"""
mixed_use_report.py

Reads the recalculated RESIDENTIAL-CUM-COMMERCIAL workbook into what the Bank Loan report
needs: headline KPIs, the bank verdict, the covenant tests, the workbook's integrity
checks, year-wise tables, a 60-month cash table, key assumptions and limitations.
REAL ESTATE ONLY.

The bank verdict is the workbook's OWN (Bank Verdict!B58), in the workbook's own words
(SUPPORTABLE / SUPPORTABLE WITH REVIEW / NOT SUPPORTABLE AS STRUCTURED / NO BANK LOAN
ENTERED -- agreed 25 Nov 2026), so the Excel and the report never give two answers. This
module only explains it: which covenant tests failed or need review, actual vs required.

Shapes match commercial_report.py: year-wise tables are (label, [Year1..Year5], is_heading)
rows -- at most 5 values, because the Word builder prints Year 1..5 columns.
"""

from __future__ import annotations

import logging
from io import BytesIO
from typing import List, Optional

from openpyxl import load_workbook

from services import mixed_use_template_io as mio

logger = logging.getLogger("real_estate")

YEARS = 5
MONTHS = mio.HORIZON_MONTHS
NEED = {"Assumptions", "Residential", "Commercial", "Construction", "Loan", "P&L",
        "CashFlow", "BalanceSheet", "Annual Summary", "Returns", "Bank Verdict", "Checks"}
TIERS = ("NO BANK LOAN ENTERED", "NOT SUPPORTABLE AS STRUCTURED", "SUPPORTABLE WITH REVIEW",
         "SUPPORTABLE")
MONTHLY_BASIS_NOTE = (
    "This residential-cum-commercial project is analysed month by month over 60 months: "
    "flats are booked and paid for in instalments while the building goes up, and the "
    "commercial space earns rent only once it is complete and let. Year-wise figures are "
    "totals of those months. DSCR and interest cover are tested only for years in which "
    "loan principal is being repaid.")


def _num(v) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _open(data):
    try:
        wb = load_workbook(BytesIO(data) if isinstance(data, (bytes, bytearray)) else data,
                           data_only=True)
    except Exception:
        logger.warning("mixed_use_report: could not open the workbook", exc_info=True)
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


def _yearly(ws, row, sign=1.0):
    """Annual Summary / Bank Verdict keep Year 1..5 in columns C..G already."""
    out = []
    for c in "CDEFG":
        x = ws[f"{c}{row}"].value
        out.append(x * sign if _num(x) is not None else None)
    return out


def _r(label, vals):
    return (label, vals, False)


def fmt_cover(v, bar: float = 1.20) -> str:
    """A cover ratio as text, e.g. "1.32x". When two decimals would show it EQUAL to the bar
    while it is really below it (1.198 against 1.20), three decimals are shown, so the
    reader never sees "1.20x ... required 1.20x ... FAIL". Used everywhere the figure is
    printed, so it reads the same in every place."""
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return "n/a"
    if v < bar and f"{v:.2f}" == f"{bar:.2f}":
        return f"{v:.3f}x"
    return f"{v:.2f}x"


def tier_of(text) -> Optional[str]:
    """The workbook's verdict line -> one of TIERS (the text before the dash)."""
    t = str(text or "").strip().upper()
    for tier in TIERS:                       # longest first: SUPPORTABLE is a prefix of two
        if t.startswith(tier):
            return tier
    return None


# ── KPIs, covenants & verdict ─────────────────────────────────────────────────
def headline_kpis(data) -> dict:
    wb = _open(data)
    if wb is None:
        return {}
    out = {}
    for k, v in mio.read_outputs(wb).items():
        out[k] = v if isinstance(v, str) else _num(v)
    out["bank_verdict"] = tier_of(out.get("bank_verdict_text"))
    cash = [x for x in _monthly(wb["CashFlow"], 33) if x is not None]
    out["closing_cash_month_60"] = cash[-1] if cash else None
    b = wb["Bank Verdict"]
    out["dscr_by_year"] = [x if isinstance(x, (int, float)) else None
                           for x in (b[f"{c}32"].value for c in "CDEFG")]
    out["interest_cover_by_year"] = [x if isinstance(x, (int, float)) else None
                                     for x in (b[f"{c}35"].value for c in "CDEFG")]
    return out


def covenant_tests(data) -> list:
    """Bank Verdict rows 49-55: [{test, actual, required, result}]."""
    wb = _open(data)
    if wb is None:
        return []
    ws = wb["Bank Verdict"]
    out = []
    for r in mio.COVENANT_ROWS:
        name = ws[f"B{r}"].value
        if not name:
            continue
        actual, req = ws[f"C{r}"].value, ws[f"D{r}"].value
        out.append({"test": str(name), "actual": _num(actual) if _num(actual) is not None
                    else actual, "required": _num(req) if _num(req) is not None else req,
                    "result": str(ws[f"E{r}"].value or "").strip().upper() or None})
    return out


def _show(test: str, x) -> str:
    if not isinstance(x, (int, float)):
        return str(x)
    t = test.lower()
    if "loan-to-cost" in t:
        return f"{x:.0%}"
    if "dscr" in t or "cover" in t or "debt : equity" in t:
        return f"{x:.2f}x"
    return f"₹{x:,.0f}"


def verdict(k: dict, tests: Optional[list] = None):
    """(tier, reason) or None. tier is the workbook's own; reason names the failed / review
    tests with actual vs required."""
    tier = (k or {}).get("bank_verdict")
    if not tier:
        return None
    tests = tests or []
    failed = [t for t in tests if t["result"] == "FAIL"]
    review = [t for t in tests if t["result"] == "REVIEW"]

    def why(t):
        if "funding gap" in t["test"].lower():
            return f"funding gap of {_show('', t['actual'])} must be covered by extra own money"
        if "repaid" in t["test"].lower():
            return f"₹{t['actual']:,.0f} of the loan is still outstanding at month 60" \
                if isinstance(t["actual"], (int, float)) else "the loan is not repaid by month 60"
        if "integrity" in t["test"].lower():
            return "a model integrity check failed"
        a, r = t["actual"], t["required"]
        if (isinstance(a, float) and isinstance(r, (int, float)) and a != r
                and f"{a:.2f}" == f"{r:.2f}"):           # 1.198 vs 1.20: show 3 places
            shown = (f"{a:.3f}x", f"{r:.3f}x") if "loan-to-cost" not in t["test"].lower() \
                else (_show(t["test"], a), _show(t["test"], r))
        else:
            shown = (_show(t["test"], a), _show(t["test"], r))
        name = t["test"][0].lower() + t["test"][1:]
        return f"{name} {shown[0]} (required {shown[1]})"

    if tier == "NO BANK LOAN ENTERED":
        reason = "no bank loan was entered, so no lending test applies"
    elif failed:
        reason = "; ".join(why(t) for t in failed)
        if review:
            reason += "; also to review: " + "; ".join(why(t) for t in review)
    elif review:
        reason = "all lending tests passed; to review: " + "; ".join(why(t) for t in review)
    else:
        reason = "all lending tests passed"
    d, m = k.get("avg_dscr"), k.get("min_dscr")
    if tier != "NO BANK LOAN ENTERED" and isinstance(m, float):
        reason = (f"weakest repayment-year DSCR {fmt_cover(m)}"
                  + (f", average {fmt_cover(d)}" if isinstance(d, float) else "")
                  + f" — {reason}")
    if not isinstance(k.get("project_irr"), float) or not isinstance(k.get("equity_irr"), float):
        reason += "; IRR could not be calculated and is shown as n/a"
    return (tier, reason)


def consistency_checks(data) -> list:
    """The workbook's 18 integrity checks. ok = PASS or NA; REVIEW and FAIL are not ok."""
    wb = _open(data)
    if wb is None:
        return []
    ws = wb["Checks"]
    out = []
    for r in mio.CHECK_ROWS:
        name, res = ws[f"B{r}"].value, ws[f"D{r}"].value
        if not name:
            continue
        res = str(res or "").strip().upper()
        out.append({"name": str(name), "sheet": "Checks", "cell": f"D{r}",
                    "value": res or None, "ok": res in ("PASS", "NA"), "tolerance": None})
    return out


def limitations(data) -> list:
    """The model's stated simplifications plus the fixed choices this report makes."""
    wb = _open(data)
    notes = []
    if wb is not None:
        t = wb["Overview"]["B25"].value if "Overview" in wb.sheetnames else None
        if isinstance(t, str) and t.strip():
            notes.append(t.strip())
    notes += [
        "DSCR is tested on each year's own cash flow (the strict basis); cash saved from "
        "earlier flat sales is not counted towards the instalments.",
        "Customer balances still unpaid at month 60 are not counted as received.",
        "Surplus cash stays in the project until month 60 (no distribution to the promoter), "
        "and no separate minimum cash buffer is held.",
        "Land and construction cost is split between the flats and the commercial space by "
        "area (flat saleable area vs commercial leasable area).",
        "The commercial building's value at month 60 is an estimate from its rent and the exit "
        "cap rate, not a sale that has been agreed.",
    ]
    return notes


# ── tables ────────────────────────────────────────────────────────────────────
def statement_tables(data) -> list:
    """Year-wise tables (each row at most 5 values)."""
    wb = _open(data)
    if wb is None:
        return []
    s, b, ln = wb["Annual Summary"], wb["Bank Verdict"], wb["Loan"]

    def lsum(row):
        return _sum_y(_monthly(ln, row))

    tables = [
        {"key": "mx_bank", "title": "Bank Loan Cover Ratios",
         "subtitle": "DSCR and interest cover count only years with principal repayment",
         "rows": [
            _r("Cash flow available for debt service", _yearly(b, 24)),
            _r("Interest paid in cash", _yearly(b, 25)),
            _r("Principal repaid", _yearly(b, 26)),
            _r("Total debt service", _yearly(b, 27)),
            _r("DSCR (x)", _yearly(b, 32)),
            _r("EBIT", _yearly(b, 33)),
            _r("Interest expense", _yearly(b, 34)),
            _r("Interest cover (x)", _yearly(b, 35)),
            _r("Loan outstanding at year end", _yearly(b, 36)),
        ]},
        {"key": "mx_loan", "title": "Bank Loan Schedule", "subtitle": "Year-wise", "rows": [
            _r("Loan drawn", lsum(13)),
            _r("Interest added to the loan", lsum(14)),
            _r("Interest charged", lsum(20)),
            _r("Interest paid in cash", lsum(21)),
            _r("Principal repaid", lsum(15)),
            _r("Processing fee", lsum(22)),
            _r("Loan outstanding at year end", _end_y(_monthly(ln, 16))),
        ]},
        {"key": "mx_sales", "title": "Flat Sales & Rent", "subtitle": "Year-wise", "rows": [
            _r("Flat sales booked", _yearly(s, 7)),
            _r("Cash collected from buyers", _yearly(s, 8)),
            _r("Balance still due from buyers (year end)", _yearly(s, 9)),
            _r("Commercial rental income", _yearly(s, 13)),
        ]},
        {"key": "mx_pnl", "title": "Profit & Loss", "subtitle": "Year-wise", "rows": [
            _r("Flat revenue recognised (by construction progress)", _yearly(s, 12)),
            _r("Commercial rental income", _yearly(s, 13)),
            _r("Total revenue", _yearly(s, 14)),
            _r("Cost of flats sold", _yearly(s, 15, -1.0)),
            _r("Operating expenses", _yearly(s, 16, -1.0)),
            _r("EBITDA", _yearly(s, 17)),
            _r("Depreciation", _yearly(s, 18, -1.0)),
            _r("Interest expense", _yearly(s, 20, -1.0)),
            _r("Loan processing fee", _yearly(s, 21, -1.0)),
            _r("Profit before tax", _yearly(s, 22)),
            _r("Income tax (after loss set-off)", _yearly(s, 30, -1.0)),
            _r("Profit after tax", _yearly(s, 31)),
        ]},
        {"key": "mx_cash_flow", "title": "Cash Flow", "subtitle": "Year-wise", "rows": [
            _r("Net project cash flow (before loan and tax)", _yearly(s, 34)),
            _r("Income tax paid", _yearly(s, 35, -1.0)),
            _r("Debt service (interest + principal)", _yearly(s, 36, -1.0)),
            _r("Own money in (incl. any top-up)", _yearly(s, 37)),
            _r("Closing cash", _yearly(s, 39)),
        ]},
        {"key": "mx_balance_sheet", "title": "Balance Sheet", "subtitle": "At each year end",
         "rows": [
            _r("Cash", _yearly(s, 42)),
            _r("Receivables from buyers", _yearly(s, 43)),
            _r("Flats under construction (inventory)", _yearly(s, 44)),
            _r("Commercial property (net)", _yearly(s, 45)),
            _r("Total assets", _yearly(s, 46)),
            _r("Advances from buyers", _yearly(s, 47)),
            _r("Bank loan", _yearly(s, 48)),
            _r("Total equity", _yearly(s, 49)),
            _r("Balance check (must be 0)", _yearly(s, 51)),
        ]},
    ]
    return [t for t in tables
            if sum(1 for _, v, h in t["rows"] if not h and any(x for x in v if x)) >= 2]


def monthly_cash_table(data) -> dict:
    """60 rows + Total: the month-by-month view a lender reads."""
    wb = _open(data)
    if wb is None:
        return {}
    cf, ln = wb["CashFlow"], wb["Loan"]
    dates = [c.value for c in cf["C3:BJ3"][0]]
    cols = {"Buyer collections": _monthly(cf, 7), "Rent": _monthly(cf, 8),
            "Land & construction": _monthly(cf, 11), "Operating costs": _monthly(cf, 12),
            "Own money in": _monthly(cf, 22), "Loan drawn": _monthly(cf, 23),
            "Interest paid": _monthly(cf, 24), "Principal repaid": _monthly(cf, 26),
            "Tax paid": _monthly(cf, 27), "Funding gap": _monthly(cf, 31),
            "Closing cash": _monthly(cf, 33), "Loan outstanding": _monthly(ln, 16)}
    columns = list(cols)
    flows = columns[:10]
    rows, totals = [], {c: 0.0 for c in flows}
    for i in range(MONTHS):
        when = dates[i] if i < len(dates) else None
        try:
            label = f"M{i + 1} ({when:%b %Y})"
        except (TypeError, ValueError):
            label = f"M{i + 1}"
        for c in flows:
            totals[c] += cols[c][i] or 0.0
        rows.append((label, [cols[c][i] for c in columns], False))
    rows.append(("Total (60 months)", [totals[c] for c in flows]
                 + [cols["Closing cash"][-1], cols["Loan outstanding"][-1]], True))
    gap = cols["Funding gap"]
    first_gap = next((i for i, g in enumerate(gap) if g and g > 0.5), None)
    return {"key": "mx_monthly_cash", "title": "Monthly Cash Flow (60 months)",
            "subtitle": "Flat collections, rent, construction and the loan, month by month",
            "columns": columns, "rows": rows, "first_gap_row": first_gap}


def financial_summary(data) -> dict:
    wb = _open(data)
    if wb is None:
        return {}
    s = wb["Annual Summary"]
    rev, ebitda, pat = _yearly(s, 14), _yearly(s, 17), _yearly(s, 31)
    k = headline_kpis(data)
    return {
        "years": [f"Year {i + 1}" for i in range(YEARS)],
        "series": {"Revenue": rev, "EBITDA": ebitda, "Profit After Tax": pat,
                   "Closing Cash": _yearly(s, 39)},
        "ratios": {"EBITDA Margin": [e / r if e is not None and r else None
                                     for e, r in zip(ebitda, rev)],
                   "DSCR": k.get("dscr_by_year")},
        "cards": {"total_development_cost": k.get("total_development_cost"),
                  "net_profit": k.get("net_profit"), "project_irr": k.get("project_irr"),
                  "min_dscr": k.get("min_dscr"), "funding_gap": k.get("funding_gap"),
                  "bank_verdict": k.get("bank_verdict")},
    }


def _money(v):
    return None if v is None else f"₹{v:,.0f}"


def _pct(v):
    return None if v is None else f"{v * 100:.2f}%"


def _plain(v):
    if v is None:
        return None
    return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"


def key_assumptions(data, assumed: Optional[list] = None, unit_mix: Optional[list] = None,
                    space_mix: Optional[list] = None) -> list:
    """(label, shown) pairs; headings have None. Defaulted rows get "(assumed: source)".
    Every flat / space type is listed, even those folded into an "Others" row."""
    wb = _open(data)
    if wb is None:
        return []
    a = wb["Assumptions"]
    g = lambda n: _num(a[mio.INPUTS[n][1]].value)              # noqa: E731
    src = {lbl: s for lbl, _, s in (assumed or [])}
    from services.mixed_use_reconcile import LABELS

    def row(key, shown):
        lbl = LABELS.get(key, key)
        return (f"{lbl} (assumed: {src[lbl]})" if lbl in src else lbl, shown)

    def assumed_row(key):
        lbl = LABELS.get(key, key)
        return (f"{lbl} (assumed: {src[lbl]})", next(s for x, s, _ in assumed if x == lbl)) \
            if lbl in src else None

    units = [(f"{u['name']} — {u['units']:,.0f} flats × {u['size_sqft']:,.0f} sq ft",
              f"₹{u['price_per_sqft']:,.0f}/sq ft, sold from month {u['sales_start']} over "
              f"{u['sales_months']} months") for u in (unit_mix or [])]
    spaces = [(f"{s['name']} — {s['area_sqft']:,.0f} sq ft",
               f"₹{s['rent_per_sqft_month']:,.0f}/sq ft/month, {s['occupancy']:.0%} let, "
               f"lease-up from month {s['leaseup_start']} over {s['leaseup_months']} months")
              for s in (space_mix or [])]
    rows = [("A. PROJECT", None),
            row("buildable_area_sqft", _plain(g("buildable_area_sqft"))),
            ("Flat saleable area (sq ft)", _plain(_num(a["C28"].value))),
            ("Commercial leasable area (sq ft)", _plain(_num(a["C37"].value))),
            ("Cost share of the flats (by area)", _pct(_num(a["C55"].value))),
            ("B. TIMELINE", None),
            row("construction_start_month", _plain(g("construction_start_month"))),
            row("construction_months", _plain(g("construction_months"))),
            row("land_payment_month", _plain(g("land_payment_month"))),
            ("C. FLATS FOR SALE", None),
            *units,
            *[x for x in (assumed_row("sales_start_month"),
                          assumed_row("sales_period_months")) if x],
            row("price_escalation", _pct(g("price_escalation"))),
            row("down_payment_pct", _pct(g("down_payment_pct"))),
            row("balance_collection_months", _plain(g("balance_collection_months"))),
            row("marketing_pct", _pct(g("marketing_pct"))),
            ("D. COMMERCIAL SPACE FOR LEASE", None),
            *spaces,
            *[x for x in (assumed_row("stabilised_occupancy"), assumed_row("leaseup_start_month"),
                          assumed_row("leaseup_months")) if x],
            row("rent_escalation", _pct(g("rent_escalation"))),
            row("exit_cap_rate", _pct(g("exit_cap_rate"))),
            row("selling_cost_pct", _pct(g("selling_cost_pct"))),
            row("exit_tax_rate", _pct(g("exit_tax_rate"))),
            ("E. COST & RUNNING COSTS", None),
            row("land_cost", _money(g("land_cost"))),
            row("construction_cost_per_sqft", _plain(g("construction_cost_per_sqft"))),
            row("soft_cost_pct", _pct(g("soft_cost_pct"))),
            row("contingency_pct", _pct(g("contingency_pct"))),
            row("property_management_pct", _pct(g("property_management_pct"))),
            row("maintenance_per_sqft_month", _plain(g("maintenance_per_sqft_month"))),
            row("property_tax_per_year", _money(g("property_tax_per_year"))),
            row("insurance_per_year", _money(g("insurance_per_year"))),
            row("admin_per_month", _money(g("admin_per_month"))),
            row("depreciation_rate", _pct(g("depreciation_rate"))),
            ("F. FUNDING & LOAN", None),
            row("equity", _money(g("equity"))),
            row("loan_amount", _money(g("loan_amount"))),
            row("loan_construction_pct", _pct(g("loan_construction_pct"))),
            row("loan_land_pct", _pct(g("loan_land_pct"))),
            row("interest_rate", _pct(g("interest_rate"))),
            row("processing_fee_pct", _pct(g("processing_fee_pct"))),
            row("moratorium_months", _plain(g("moratorium_months"))),
            row("repayment_months", _plain(g("repayment_months"))),
            row("capitalise_interest", "yes" if g("capitalise_interest") else "no"),
            ("G. TAX & BANK TESTS", None),
            row("tax_rate", _pct(g("tax_rate"))),
            row("discount_rate", _pct(g("discount_rate"))),
            ("Minimum DSCR required", f"{mio.COVENANTS['min_dscr']:.2f}x"),
            ("Minimum interest cover required", f"{mio.COVENANTS['min_interest_cover']:.2f}x"),
            ("Maximum loan-to-cost", f"{mio.COVENANTS['max_loan_to_cost']:.0%}"),
            ("Maximum debt : equity", f"{mio.COVENANTS['max_debt_equity']:.2f}x")]
    return [(k, v) for k, v in rows if v is not None or (k[:2].rstrip(".").isalpha()
                                                         and k.isupper())]


def bank_loan_view(data) -> dict:
    k = headline_kpis(data)
    tests = covenant_tests(data)
    checks = consistency_checks(data)
    tables = [t for t in (monthly_cash_table(data),) if t]
    return {"note": MONTHLY_BASIS_NOTE, "kpis": k, "checks": checks, "covenants": tests,
            "verdict": verdict(k, tests), "tables": tables + statement_tables(data),
            "limitations": limitations(data)}
