"""
real_estate_report.py

Reads the recalculated Residential Real Estate workbook into the pieces a report is
written from: headline KPIs, a verdict, consistency checks, year-wise statement tables
and the key assumptions. REAL ESTATE ONLY -- nothing outside Real Estate imports this.

The workbook runs month by month (60 columns, C..BJ). Reports read better by year, so
flows (revenue, cost, cash) are SUMMED per 12 months and positions (cash, debt, balance
sheet) are taken at each year's LAST month. Money is already in rupees; nothing is
scaled. The output shapes match the ones feasibility_report.py returns
(financial_summary / statement_tables / key_assumptions / consistency_checks), so the
same report builders can later print them -- but this module does not call them.

Why a verdict of its own: the shared verdict_tier() judges a bank loan by DSCR. A
develop-and-sell project repays its loan in one go from sales and has no DSCR, so it is
judged on what a developer and a lender look at: profit margin, project IRR and whether
the cash ever runs out.
"""

from __future__ import annotations

import logging
from io import BytesIO
from typing import List, Optional

from openpyxl import load_workbook

from services import real_estate_template_io as rio

logger = logging.getLogger("real_estate")

YEARS = 5
MONTHS = rio.HORIZON_MONTHS


def _num(v) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _open(data):
    try:
        wb = load_workbook(BytesIO(data) if isinstance(data, (bytes, bytearray)) else data,
                           data_only=True)
    except Exception:
        logger.warning("real_estate_report: could not open the workbook", exc_info=True)
        return None
    need = {"Assumptions", "P&L", "CashFlow", "BalanceSheet", "Valuation"}
    return wb if need <= set(wb.sheetnames) else None


def _monthly(ws, row) -> List[Optional[float]]:
    return [_num(c.value) for c in ws[f"C{row}:BJ{row}"][0]]


def _by_year_sum(vals):
    out = []
    for y in range(YEARS):
        chunk = [v for v in vals[y * 12:(y + 1) * 12] if v is not None]
        out.append(sum(chunk) if chunk else None)
    return out


def _by_year_end(vals):
    return [vals[(y + 1) * 12 - 1] if len(vals) >= (y + 1) * 12 else None for y in range(YEARS)]


def _flow(ws, row, sign=1.0):
    return [None if v is None else v * sign for v in _by_year_sum(_monthly(ws, row))]


def _pos(ws, row):
    return _by_year_end(_monthly(ws, row))


def _cell(wb, sheet, cell):
    return _num(wb[sheet][cell].value)


# ── headline KPIs & verdict ────────────────────────────────────────────────────
def _irr_cell(wb, cell) -> Optional[float]:
    """An IRR from the Valuation sheet, or None when it could not be calculated.

    The template writes =IFERROR(IRR(...),0), so a cash flow with no IRR (for example one
    that never turns positive, or never needs money) shows as exactly 0 -- which must not
    be read as a real 0% return. A real IRR is never exactly 0.0, so 0.0 means "none"."""
    x = _cell(wb, "Valuation", cell)
    return None if x is None or x == 0.0 else x


def headline_kpis(data) -> dict:
    wb = _open(data)
    if wb is None:
        return {}
    v = lambda c: _cell(wb, "Valuation", c)          # noqa: E731
    cash = pre_payout_cash(wb)
    irr_p, irr_e = _irr_cell(wb, "B25"), _irr_cell(wb, "B27")
    return {
        "project_irr_unavailable": irr_p is None,
        "equity_irr_unavailable": irr_e is None,
        "total_revenue": v("B13"), "total_development_cost": v("B14"),
        "total_operating_expenses": v("B15"), "total_interest": v("B16"),
        "net_profit": v("B17"), "profit_margin": v("B18"),
        "roe": v("B21"), "roi": v("B22"),
        "project_irr": irr_p, "equity_irr": irr_e, "npv": v("B28"),
        "equity_multiple": v("B29"), "peak_funding": v("B30"),
        "payback_months": wb["Valuation"]["B31"].value,
        "lowest_cash_balance": min(cash) if cash else None,
        "lowest_cash_month": cash.index(min(cash)) + 1 if cash else None,
        "distributions": _cell(wb, "CashFlow", "B30"),
        "loan_headroom": loan_headroom(wb),
        "possession_month": _cell(wb, "Assumptions", "C66"),
        "units_sold": _cell(wb, "Sales", "B10"),
        "total_units": _cell(wb, "Assumptions", "C13"),
    }


def verdict(k: dict):
    """(tier, reason) or None. Thresholds are deliberately plain and written down here so
    they can be tuned in one place:
       REVIEW REQUIRED  numbers outside a believable range (margin > 60%, or revenue less
                        than half / more than five times the development cost)
       NOT VIABLE       the project loses money
       FUNDING GAP      cash goes below zero in some month (more equity / loan needed)
       STRONG           project IRR >= 18% and margin >= 15%
       VIABLE           project IRR >= 12% and margin >= 8%
       MARGINAL         profitable, but below those bars
    """
    if not k:
        return None
    rev, cost = k.get("total_revenue"), k.get("total_development_cost")
    margin, irr, profit = k.get("profit_margin"), k.get("project_irr"), k.get("net_profit")
    if rev is None or profit is None:
        return None
    if (margin is not None and margin > 0.6) or (cost and not 0.5 <= rev / cost <= 5):
        return ("REVIEW REQUIRED", "the revenue, cost or margin is outside the normal range "
                "for a residential project and needs manual verification")
    if profit <= 0:
        return ("NOT VIABLE", f"the project makes a net loss of ₹{abs(profit):,.0f}")
    low = k.get("lowest_cash_balance")
    if low is not None and low < 0:
        return ("FUNDING GAP", f"cash runs short by ₹{abs(low):,.0f} in month "
                f"{k.get('lowest_cash_month')}; more equity or loan is needed before launch")
    m = margin or 0
    if irr is None:
        # IRR could not be calculated (see _irr_cell): judge on the margin alone and say so,
        # rather than reading the workbook's 0 as a 0% return.
        tail = "; project IRR could not be calculated for this cash flow, so the verdict " \
               "rests on the net margin alone"
        if m >= 0.15:
            return ("STRONG", f"net margin {m:.1%} is healthy{tail}")
        if m >= 0.08:
            return ("VIABLE", f"net margin {m:.1%} clears the 8% bar{tail}")
        return ("MARGINAL", f"the project is profitable but net margin {m:.1%} falls short "
                f"of the 8% bar{tail}")
    i = irr
    if i >= 0.18 and m >= 0.15:
        return ("STRONG", f"project IRR {i:.1%} and net margin {m:.1%} are both healthy")
    if i >= 0.12 and m >= 0.08:
        return ("VIABLE", f"project IRR {i:.1%} and net margin {m:.1%} clear the minimum bars "
                "(12% IRR, 8% margin)")
    return ("MARGINAL", f"the project is profitable but project IRR {i:.1%} / net margin "
            f"{m:.1%} fall short of the 12% / 8% bars")


def consistency_checks(data) -> list:
    """The workbook's own tie-outs, in the [{name, sheet, cell, value, ok, tolerance}] shape."""
    wb = _open(data)
    if wb is None:
        return []
    out = []

    def add(name, sheet, cell, value, ok, tol=1.0):
        out.append({"name": name, "sheet": sheet, "cell": cell, "value": value,
                    "ok": bool(ok), "tolerance": tol})

    bal = [x for x in _monthly(wb["BalanceSheet"], 18) if x is not None]
    worst = max((abs(x) for x in bal), default=None)
    add("Balance sheet tallies every month", "BalanceSheet", "C18:BJ18", worst,
        bool(bal) and worst <= 1)
    col = _cell(wb, "Assumptions", "C53")
    add("Collection plan adds up to 100%", "Assumptions", "C53", col,
        col is not None and abs(col - 1) < 1e-6, 1e-6)
    sold, units = _cell(wb, "Sales", "B10"), _cell(wb, "Assumptions", "C13")
    add("All units sold within 60 months", "Sales", "B10", sold,
        sold is not None and units is not None and sold >= units - 1e-6, 0)
    debt = _cell(wb, "CashFlow", "B22")
    add("Loan fully repaid within 60 months", "CashFlow", "B22", debt,
        debt is not None and abs(debt) <= 1)
    cash = [x for x in _monthly(wb["CashFlow"], 28) if x is not None]
    low = min(cash) if cash else None
    add("Cash never goes negative", "CashFlow", "C28:BJ28", low,
        low is not None and low >= -1)
    return out


def pre_payout_cash(wb) -> List[float]:
    """Closing cash for the months before any payout to the promoter starts (CashFlow row
    30). Once payouts start the surplus is paid out each month, so a zero balance then is
    by design, not a shortage."""
    cash = _monthly(wb["CashFlow"], 28)
    pay = _monthly(wb["CashFlow"], 30)
    out = []
    for c, p in zip(cash, pay):
        if p:
            break
        if c is not None:
            out.append(c)
    return out


def loan_headroom(wb) -> Optional[float]:
    """The least cash the project holds while the loan is outstanding (from the drawdown
    month to the month before repayment). Above zero means the project never needed all of
    the loan at once; None when there is no loan."""
    a = wb["Assumptions"]
    loan, dd, rp = _num(a["C56"].value), _num(a["C58"].value), _num(a["C59"].value)
    if not loan or not dd or not rp or rp <= dd:
        return None
    cash = _monthly(wb["CashFlow"], 28)
    window = [c for c in cash[int(dd) - 1:int(rp) - 1] if c is not None]
    return min(window) if window else None


def loan_note(k: dict, cover: dict) -> Optional[str]:
    """Plain note when the project holds spare cash all through the loan period."""
    h, loan = k.get("loan_headroom"), (cover or {}).get("loan_amount")
    if not loan or h is None or h <= max(0.05 * loan, 1e5):
        return None
    return (f"At its tightest point while the loan is outstanding the project still holds "
            f"{_money(h)} in cash, so a loan about {_money(h)} smaller (a little more, counting "
            "the interest saved) would have been enough. The loan amount is the promoter's "
            "choice and is kept as given.")


# ── statement tables ────────────────────────────────────────────────────────────
def _h(label):
    return (label, [None] * YEARS, True)


def _r(label, vals):
    return (label, vals, False)


def statement_tables(data) -> list:
    """[{key, title, subtitle, rows}] -- rows are (label, [Year1..Year5], is_heading)."""
    wb = _open(data)
    if wb is None:
        return []
    pl, cf, bs, rv, cn, sa = (wb["P&L"], wb["CashFlow"], wb["BalanceSheet"],
                              wb["Revenue"], wb["Construction"], wb["Sales"])
    tables = []

    tables.append({"key": "re_sales", "title": "Sales & Collections",
                   "subtitle": "Units sold, bookings and cash collected each year", "rows": [
        _r("Units sold", _flow(sa, 10)),
        _r("Units unsold at year end", _pos(sa, 12)),
        _r("Gross booking value", _flow(rv, 12)),
        _r("Other income (PLC, parking, amenities)", _flow(rv, 13)),
        _r("Total booking value", _flow(rv, 14)),
        _r("Collected at booking", _flow(rv, 17)),
        _r("Collected during construction", _flow(rv, 18)),
        _r("Collected at possession", _flow(rv, 19)),
        _r("Total collections", _flow(rv, 20)),
    ]})

    tables.append({"key": "re_cost", "title": "Development Cost",
                   "subtitle": "Land, construction and related costs as they are spent",
                   "rows": [
        _r("Land", _flow(cn, 8)),
        _r("Construction", _flow(cn, 9)),
        _r("Approvals & permits", _flow(cn, 10)),
        _r("Design & professional fees", _flow(cn, 11)),
        _r("Contingency", _flow(cn, 12)),
        _r("Total development cost", _flow(cn, 13)),
    ]})

    tables.append({"key": "re_pnl", "title": "Projected Profit & Loss",
                   "subtitle": "Revenue and cost of units recognised at possession",
                   "rows": [
        _r("Revenue", _flow(pl, 8)),
        _r("Cost of units sold", _flow(pl, 9)),
        _r("Gross profit", _flow(pl, 10)),
        _r("Sales & marketing", _flow(pl, 12)),
        _r("Brokerage / commission", _flow(pl, 13)),
        _r("Admin & overheads", _flow(pl, 14)),
        _r("Salaries", _flow(pl, 15)),
        _r("EBITDA", _flow(pl, 17)),
        _r("Interest", _flow(pl, 21)),
        _r("Profit before tax", _flow(pl, 22)),
        _r("Tax", _flow(pl, 23)),
        _r("Net profit", _flow(pl, 24)),
    ]})

    cash_rows = [
        _h("OPERATING"),
        _r("Customer collections", _flow(cf, 8)),
        _r("Land", _flow(cf, 9)),
        _r("Construction", _flow(cf, 10)),
        _r("Approvals, design & contingency",
           [sum(x for x in t if x is not None) if any(x is not None for x in t) else None
            for t in zip(_flow(cf, 11), _flow(cf, 12), _flow(cf, 13))]),
        _r("Operating expenses", _flow(cf, 14)),
        _r("Tax paid", _flow(cf, 15)),
        _r("Net operating cash flow", _flow(cf, 16)),
        _h("FINANCING"),
        _r("Equity brought in", _flow(cf, 18)),
        _r("Loan drawn", _flow(cf, 19)),
        _r("Loan repaid", _flow(cf, 20)),
        _r("Interest paid", _flow(cf, 24)),
        _r("Distribution to promoter", _flow(cf, 30, -1.0)),
        _r("Net financing cash flow", _flow(cf, 25)),
        _h("POSITION"),
        _r("Net cash flow for the year", _flow(cf, 26)),
        _r("Closing cash balance", _pos(cf, 28)),
        _r("Loan outstanding", _pos(cf, 22)),
    ]
    tables.append({"key": "re_cash_flow", "title": "Projected Cash Flow",
                   "subtitle": "Where the money comes from and goes, year by year",
                   "rows": cash_rows})

    tables.append({"key": "re_balance_sheet", "title": "Projected Balance Sheet",
                   "subtitle": "Position at the close of each year", "rows": [
        _h("ASSETS"),
        _r("Cash & bank", _pos(bs, 8)),
        _r("Receivables from customers", _pos(bs, 9)),
        _r("Inventory / work in progress", _pos(bs, 10)),
        _r("Total assets", _pos(bs, 11)),
        _h("LIABILITIES & EQUITY"),
        _r("Loan outstanding", _pos(bs, 13)),
        _r("Customer advances", _pos(bs, 14)),
        _r("Equity", _pos(bs, 15)),
        _r("Retained earnings (after distributions)", _pos(bs, 16)),
        _r("Total liabilities & equity", _pos(bs, 17)),
    ]})

    sc = wb["Scenario"] if "Scenario" in wb.sheetnames else None
    if sc is not None:
        row = lambda r: [_num(sc[f"{c}{r}"].value) for c in "BCD"]   # noqa: E731
        tables.append({"key": "re_scenario", "title": "Scenario Analysis",
                       "subtitle": "Base case against an upside and a downside",
                       "columns": ["Base", "Upside", "Downside"], "rows": [
            _r("Selling price change", [0.0] + [_num(sc[f"{c}6"].value) for c in "CD"]),
            _r("Development cost change", [0.0] + [_num(sc[f"{c}7"].value) for c in "CD"]),
            _r("Total revenue", row(11)),
            _r("Total cost", row(12)),
            _r("Operating profit (pre-tax, pre-interest)", row(13)),
            _r("Profit margin", row(14)),
            _r("Profit after interest & tax (estimate)", row(16)),
            _r("Return on equity (after interest & tax)", row(17)),
        ]})

    return [t for t in tables
            if sum(1 for _, v, h in t["rows"] if not h and any(x for x in v if x)) >= 2]


def financial_summary(data) -> dict:
    """{years, series, ratios, cards} -- the shape feasibility_report.financial_summary uses."""
    wb = _open(data)
    if wb is None:
        return {}
    pl, cf, cn = wb["P&L"], wb["CashFlow"], wb["Construction"]
    rev, ebitda, pat = _flow(pl, 8), _flow(pl, 17), _flow(pl, 24)
    series = {"Revenue": rev, "Collections": _flow(cf, 8),
              "Development Cost": _flow(cn, 13), "EBITDA": ebitda,
              "Profit After Tax": pat, "Closing Cash": _pos(cf, 28)}
    margin = lambda num: [n / r if n is not None and r else None    # noqa: E731
                          for n, r in zip(num, rev)]
    k = headline_kpis(data)
    return {
        "years": [f"Year {i + 1}" for i in range(YEARS)],
        "series": series,
        "ratios": {"EBITDA Margin": margin(ebitda), "Net Profit Margin": margin(pat)},
        "cards": {"total_revenue": k.get("total_revenue"), "net_profit": k.get("net_profit"),
                  "profit_margin": k.get("profit_margin"), "project_irr": k.get("project_irr"),
                  "npv": k.get("npv"), "peak_funding": k.get("peak_funding")},
    }


# ── key assumptions ─────────────────────────────────────────────────────────────
def _money(v):
    return None if v is None else f"₹{v:,.0f}"


def _pct(v):
    return None if v is None else f"{v * 100:.2f}%"


def _plain(v):
    if v is None:
        return None
    return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"


def key_assumptions(data, assumed: Optional[list] = None,
                    unit_mix: Optional[list] = None) -> list:
    """(label, shown value) pairs; a row whose value is None is a heading. `assumed` is
    real_estate_reconcile's list -- those rows get "(assumed: <source>)" appended.
    `unit_mix` (reconcile's values["unit_mix"]) lists EVERY unit type; without it the
    workbook's 4-row table is used, where extra types sit in one "Others" row."""
    wb = _open(data)
    if wb is None:
        return []
    g = lambda n: _num(wb[rio.INPUTS[n][0]][rio.INPUTS[n][1]].value)   # noqa: E731
    a = wb["Assumptions"]
    src = {label: source for label, _, source in (assumed or [])}

    def row(label, shown):
        return (f"{label} (assumed: {src[label]})" if label in src else label, shown)

    mix = []
    for item in (unit_mix or []):
        n, s, p = (_num(item.get(c)) for c in ("units", "size_sqft", "price_per_sqft"))
        if n:
            mix.append((f"{item.get('name') or 'Unit type'} — {n:,.0f} units × {s or 0:,.0f} sq ft",
                        f"₹{p or 0:,.0f}/sq ft"))
    for r in (() if mix else rio.UNIT_MIX_ROWS):
        n, s, p = (_num(a[f"{c}{r}"].value) for c in "CDE")
        if n:
            mix.append((f"{a[f'A{r}'].value} — {n:,.0f} units × {s or 0:,.0f} sq ft",
                        f"₹{p or 0:,.0f}/sq ft"))
    rows = [("A. PROJECT", None),
            ("Project name", a["C5"].value), ("Location", a["C6"].value),
            ("Total units", _plain(g("total_units"))),
            ("Saleable area (sq ft)", _plain(g("saleable_area_sqft"))),
            ("Land area (sq ft)", _plain(g("land_area_sqft"))),
            *mix,
            ("B. PRICING & SALES", None),
            ("Blended selling price (₹/sq ft)", _plain(g("base_price_per_sqft"))),
            row("Selling-price escalation a year", _pct(g("price_escalation"))),
            row("Other income (% of sales)", _pct(g("other_income_pct"))),
            row("Sales launch (month no.)", _plain(g("launch_month"))),
            row("Sales period (months)", _plain(g("sales_period_months"))),
            row("Units sold a month", _plain(g("sales_velocity_per_month"))),
            ("C. DEVELOPMENT COST", None),
            ("Land cost", _money(g("land_cost"))),
            ("Construction cost (₹/sq ft)", _plain(g("construction_cost_per_sqft"))),
            row("Approvals & permits (₹)", _money(g("approvals_cost"))),
            row("Design & professional fees (% of construction)", _pct(g("design_fees_pct"))),
            row("Contingency (% of construction)", _pct(g("contingency_pct"))),
            row("Construction starts (month no.)", _plain(g("construction_start_month"))),
            ("Construction period (months)", _plain(g("construction_months"))),
            ("D. OPERATING COSTS & COLLECTIONS", None),
            row("Sales & marketing (% of sales)", _pct(g("marketing_pct"))),
            row("Brokerage (% of sales)", _pct(g("brokerage_pct"))),
            row("Admin & overheads (₹ a month)", _money(g("admin_per_month"))),
            row("Salaries (₹ a month)", _money(g("salaries_per_month"))),
            row("Collected at booking", _pct(g("collect_at_booking"))),
            row("Collected during construction", _pct(g("collect_during_construction"))),
            row("Collected at possession", _pct(g("collect_at_possession"))),
            ("E. FINANCE & TAX", None),
            ("Promoter equity", _money(g("equity"))),
            ("Loan", _money(g("debt")))]
    if g("debt"):
        rows += [row("Loan interest rate", _pct(g("interest_rate"))),
                 row("Loan drawn (month no.)", _plain(g("loan_drawdown_month"))),
                 row("Loan repaid (month no.)", _plain(g("loan_repayment_month")))]
    rows += [row("Corporate tax rate", _pct(g("tax_rate"))),
             row("Discount rate for NPV", _pct(g("discount_rate")))]
    return [(k, v) for k, v in rows if v is not None or (k[:2].rstrip(".").isalpha()
                                                         and k.isupper())]


# ── notes / limitations of the Residential model ──────────────────────────────
# The template was corrected on 28 Nov 2026 (user's list of 12 points): revenue at
# possession, yearly tax with loss set-off, overheads ending with the project, payouts after
# the loan is repaid, FCFF taxed on EBIT. These are the simplifications that remain, in the
# order the Word report gives them their bold lead-ins.
def limitations(data=None) -> list:
    """Plain-language notes for the report. With a workbook, the possession and overhead-end
    months are named."""
    poss = end = None
    wb = _open(data) if data is not None else None
    if wb is not None:
        poss, end = _cell(wb, "Assumptions", "C66"), _cell(wb, "Assumptions", "C67")
    at = f" (month {int(poss)} here)" if poss else ""
    till = f", month {int(end)} here" if end else ""
    return [
        f"Revenue and the cost of the units sold are recognised when the flats are handed "
        f"over at possession{at}; units sold after possession are recognised in the month "
        f"they are sold. Money received from buyers before that is shown as customer "
        f"advances, so the years before possession show little or no profit.",
        "Tax is worked out once a year on the profit to date, after setting off earlier "
        "losses; a later loss is not carried back to recover tax already paid.",
        f"Office, admin and salary costs run until the later of possession and the month the "
        f"last unit is sold{till}, and stop after that.",
        "Surplus cash is paid to the promoter only after possession, the end of overheads "
        "and full repayment of the loan, as a lender would require; cash still held at month "
        "60 is treated as returned then.",
        "Construction cost is taken per sq ft of SALEABLE area, as entered. If the actual "
        "rate is per sq ft of built-up area (including parking, basements and common "
        "areas), the cost should be converted to a saleable-area rate first.",
    ]


# ── Bank Loan view (Real Estate as a Bank Loan industry) ──────────────────────
# Added 20 Nov 2026 for Real Estate inside Bank Loan CMA. Nothing here changes what the
# functions above return; it only adds the pieces a LENDER reads. Not yet called by any
# shared code -- wiring is a later, separate step.
#
# How the loan works in this model (read from the CashFlow sheet): the whole loan is
# drawn in ONE month (Assumptions C58), interest runs monthly on the balance, and the
# whole loan is repaid in ONE month (C59) out of the project's cash. There is no EMI, so
# a year-by-year DSCR has no meaning here; a lender instead asks:
#   repayment cover  cash in hand in the repayment month, before repaying / loan repaid
#   interest cover   EBITDA over the project / total interest
#   loan to cost     loan / total development cost (land + construction + fees)
MONTHLY_BASIS_NOTE = (
    "This project is analysed month by month over 60 months, because in residential real "
    "estate money comes in and goes out with bookings and construction stages, not evenly "
    "through the year. Year-wise figures are totals of those months and are shown only as "
    "a summary.")

# Bank verdict bars -- written down here so they can be tuned in one place.
BANK_STRONG = {"repayment_cover": 1.5, "interest_cover": 3.0, "loan_to_cost": 0.60}
BANK_ACCEPTABLE = {"repayment_cover": 1.2, "interest_cover": 2.0, "loan_to_cost": 0.70}

# CashFlow rows used below
_CF = {"collections": 8, "land": 9, "construction": 10, "approvals": 11, "design": 12,
       "contingency": 13, "opex": 14, "tax": 15, "net_operating": 16, "equity": 18,
       "drawn": 19, "repaid": 20, "closing_debt": 22, "interest_paid": 24, "net": 26,
       "closing_cash": 28}


def loan_cover(data) -> dict:
    """The lender's figures. {} if the workbook cannot be read; loan_amount 0 when the
    project takes no loan (the cover ratios are then None)."""
    wb = _open(data)
    if wb is None:
        return {}
    cf, pl = wb["CashFlow"], wb["P&L"]
    m = {k: _monthly(cf, r) for k, r in _CF.items()}
    z = lambda xs: [x or 0.0 for x in xs]                        # noqa: E731
    drawn, repaid, cash = z(m["drawn"]), z(m["repaid"]), m["closing_cash"]
    loan = sum(drawn)
    out = {"loan_amount": loan, "drawdown_month": None, "repayment_month": None,
           "loan_repaid": -sum(repaid), "total_interest": -sum(z(m["interest_paid"])),
           "cash_before_repayment": None, "repayment_cover": None,
           "interest_cover": None, "loan_to_cost": None,
           "closing_loan": m["closing_debt"][-1] if m["closing_debt"] else None}
    if loan <= 0:
        return out
    out["drawdown_month"] = next(i + 1 for i, x in enumerate(drawn) if x)
    rp = next((i + 1 for i, x in enumerate(repaid) if x), None)
    out["repayment_month"] = rp
    if rp is not None and cash[rp - 1] is not None:
        # cash in hand before repaying -- and before any payout to the promoter, which the
        # model only starts once the loan is repaid (it can fall in the same month)
        payout = _monthly(cf, 30)[rp - 1] or 0.0
        before = cash[rp - 1] + payout - repaid[rp - 1]          # repaid is negative
        out["cash_before_repayment"] = before
        out["repayment_cover"] = before / -repaid[rp - 1]
    ebitda = sum(z(_monthly(pl, 17)))
    if out["total_interest"] > 0:
        out["interest_cover"] = ebitda / out["total_interest"]
    cost = _cell(wb, "Valuation", "B14")
    if cost:
        out["loan_to_cost"] = loan / cost
    return out


def bank_verdict(k: dict, cover: dict):
    """(tier, reason) for a lender, or None. k = headline_kpis, cover = loan_cover.
       NO LOAN          the project takes no bank loan
       REVIEW REQUIRED  the project numbers themselves need checking (see verdict())
       NOT BANKABLE     a loss, cash below zero in some month, or not enough cash to
                        repay the loan when it falls due (repayment cover < 1)
       STRONG           repayment cover >= 1.5, interest cover >= 3, loan <= 60% of cost
       ACCEPTABLE       repayment cover >= 1.2, interest cover >= 2, loan <= 70% of cost
       WEAK             the loan can be repaid, but with a thin margin of safety"""
    if not k or not cover:
        return None
    if not cover.get("loan_amount"):
        return ("NO LOAN", "the project takes no bank loan; the project verdict applies")
    pv = verdict(k)
    if pv and pv[0] == "REVIEW REQUIRED":
        return pv
    if (k.get("net_profit") or 0) <= 0:
        return ("NOT BANKABLE", "the project makes a loss, so the loan is not covered")
    low = k.get("lowest_cash_balance")
    if low is not None and low < 0:
        return ("NOT BANKABLE", f"cash runs short by ₹{abs(low):,.0f} in month "
                f"{k.get('lowest_cash_month')}; the funding plan must be fixed first")
    rc, ic, ltc = (cover.get("repayment_cover"), cover.get("interest_cover"),
                   cover.get("loan_to_cost"))
    if rc is None or rc < 1:
        return ("NOT BANKABLE", "the project does not have enough cash to repay the loan "
                f"in month {cover.get('repayment_month')}")

    def meets(bar):
        return (rc >= bar["repayment_cover"]
                and (ic is None or ic >= bar["interest_cover"])
                and (ltc is None or ltc <= bar["loan_to_cost"]))

    detail = (f"repayment cover {rc:.2f}x"
              + (f", interest cover {ic:.2f}x" if ic is not None else "")
              + (f", loan {ltc:.0%} of development cost" if ltc is not None else ""))
    if meets(BANK_STRONG):
        return ("STRONG", f"{detail} — the loan is well covered")
    if meets(BANK_ACCEPTABLE):
        return ("ACCEPTABLE", f"{detail} — the loan is covered with a reasonable cushion")
    return ("WEAK", f"{detail} — the loan can be repaid but the safety margin is thin "
            "(bars: 1.2x repayment cover, 2x interest cover, loan up to 70% of cost)")


def _month_label(i, when):
    try:
        return f"M{i} ({when:%b %Y})"
    except (TypeError, ValueError):
        return f"M{i}"


def monthly_cash_table(data) -> dict:
    """The 60-month cash flow a lender reads: one row per month, plus a Total row.
    {key, title, subtitle, columns, rows, lowest_cash_row} -- rows are
    (label, [values per column], is_heading); lowest_cash_row is the 0-based index of the
    month with the least cash, for highlighting."""
    wb = _open(data)
    if wb is None:
        return {}
    cf, sa, tl = wb["CashFlow"], wb["Sales"], wb["Timeline"]
    m = {k: _monthly(cf, r) for k, r in _CF.items()}
    units = _monthly(sa, 10)
    dates = [c.value for c in tl["C5:BJ5"][0]]
    z = lambda x: x or 0.0                                        # noqa: E731
    columns = ["Units sold", "Collections", "Land & construction", "Operating costs",
               "Tax", "Own money in", "Loan drawn", "Loan repaid", "Interest paid",
               "Net cash flow", "Closing cash", "Loan outstanding"]
    rows, totals = [], [0.0] * 10
    for i in range(MONTHS):
        build = sum(z(m[k][i]) for k in ("land", "construction", "approvals", "design",
                                          "contingency"))
        flows = [z(units[i]), z(m["collections"][i]), build, z(m["opex"][i]),
                 z(m["tax"][i]), z(m["equity"][i]), z(m["drawn"][i]), z(m["repaid"][i]),
                 z(m["interest_paid"][i]), z(m["net"][i])]
        totals = [a + b for a, b in zip(totals, flows)]
        rows.append((_month_label(i + 1, dates[i] if i < len(dates) else None),
                     flows + [m["closing_cash"][i], m["closing_debt"][i]], False))
    rows.append(("Total (60 months)", totals + [m["closing_cash"][-1],
                                                m["closing_debt"][-1]], True))
    cash = [r[1][10] for r in rows[:MONTHS]]
    known = [c for c in cash if c is not None]
    return {"key": "re_monthly_cash", "title": "Monthly Cash Flow (60 months)",
            "subtitle": "Money in, money out and cash in hand, month by month",
            "columns": columns, "rows": rows,
            "lowest_cash_row": cash.index(min(known)) if known else None}


def loan_schedule_table(data) -> dict:
    """Year-wise loan summary (a lender's at-a-glance view of the monthly schedule)."""
    wb = _open(data)
    if wb is None:
        return {}
    cf = wb["CashFlow"]
    closing = _pos(cf, _CF["closing_debt"])
    opening = [0.0] + closing[:-1]
    return {"key": "re_loan", "title": "Loan Schedule (year-wise summary)",
            "subtitle": "Built from the monthly schedule", "rows": [
        _r("Opening loan", opening),
        _r("Loan drawn", _flow(cf, _CF["drawn"])),
        _r("Loan repaid", _flow(cf, _CF["repaid"], -1.0)),
        _r("Closing loan", closing),
        _r("Interest paid", _flow(cf, _CF["interest_paid"], -1.0)),
        _r("Closing cash", _pos(cf, _CF["closing_cash"])),
    ]}


def bank_loan_view(data) -> dict:
    """Everything the Bank Loan report needs for a Real Estate project, in one call:
    {note, kpis, cover, verdict, project_verdict, tables, limitations}."""
    k = headline_kpis(data)
    cover = loan_cover(data)
    tables = [t for t in (monthly_cash_table(data), loan_schedule_table(data)) if t]
    return {"note": MONTHLY_BASIS_NOTE, "kpis": k, "cover": cover,
            "verdict": bank_verdict(k, cover), "project_verdict": verdict(k),
            "tables": tables + statement_tables(data), "limitations": limitations(data)}
