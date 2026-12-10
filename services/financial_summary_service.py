"""
financial_summary_service.py

Reads the ONE set of numbers the whole report must agree on straight out of the
recalculated workbook, so the Word report can never quote a figure the Excel model
contradicts.

Template-AGNOSTIC by design. The CMA workbooks carry Annual_Summary / DSCR / Ratios,
but the grant, VC and angel workbooks have entirely different sheets ("Annual P&L",
"Returns & Ratios", "Socio-Economic Impact" …). Hard-coding sheet+row therefore
produced an EMPTY summary for those templates — which is why their Word reports came
out with no charts and no tables. So instead of fixed addresses this scans the
workbook for LABELLED rows ("Net Sales", "EBITDA", "Profit after tax", "DSCR" …) and
reads the annual figures beside them.

Returns 5-year series + headline cards; anything not found is simply absent.
"""

from __future__ import annotations

import logging
import re
from io import BytesIO

from openpyxl import load_workbook

logger = logging.getLogger("financial_summary")

YEARS = 5
# The CMA statements put Year 1..5 in columns C..G.
_YEAR_COLS = ["C", "D", "E", "F", "G"]

# concept -> ordered label patterns (first match wins, so put the precise ones first)
_CONCEPTS = {
    "Net Sales / Revenue": [r"net\s*sales", r"\brevenue\b", r"total\s+revenue", r"turnover",
                            r"gross\s+merchandise", r"\bsales\b"],
    # "\bebitda\b" alone also matches "EBITDA margin" — which is a RATIO row, and
    # matching it first put a percentage where the money series belongs.
    "EBITDA": [r"\bebitda\b(?!\s*margin)"],
    "EBIT (Operating Profit)": [r"\bebit\b(?!da)", r"operating\s+profit"],
    "Profit Before Tax": [r"profit\s+before\s+tax", r"\bpbt\b", r"pre-?tax\s+profit"],
    "Profit After Tax": [r"profit\s+after\s+tax", r"\bpat\b", r"net\s+profit(?!\s*margin)",
                         r"net\s+income"],
    "Cash Accrual": [r"cash\s+accrual", r"net\s+cash\s+flow", r"cash\s+profit"],
}

_RATIO_CONCEPTS = {
    "DSCR": [r"\bdscr\b", r"debt\s+service\s+coverage"],
    "Current Ratio": [r"current\s+ratio"],
    "Debt–Equity Ratio": [r"debt[\s\-–]*equity", r"\bd\s*/\s*e\b"],
    "EBITDA Margin": [r"ebitda\s+margin"],
    "Net Profit Margin": [r"net\s+profit\s+margin", r"net\s+margin", r"pat\s+margin"],
}

# sheets that hold ANNUAL figures; monthly/60-column sheets are skipped so we never
# mistake twelve monthly cells for five yearly ones.
# "Dashboard" is skipped too: it holds scattered chart-helper cells, not clean annual
# series, and matched stray rows ahead of the real statements.
_SKIP_SHEET = re.compile(r"month|assumption|cover|source|instruction|index|dashboard", re.I)


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _norm(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


def _row_label(ws, row, max_col=4):
    """The first text cell on the row (labels sit in column A or B)."""
    for c in range(1, max_col + 1):
        v = ws.cell(row=row, column=c).value
        if isinstance(v, str) and len(v.strip()) > 1 and not v.startswith("="):
            return v
    return ""


def _row_numbers(ws, row, start_col, limit=YEARS):
    """Up to `limit` annual numbers to the right of the label."""
    out = []
    for c in range(start_col, min(ws.max_column, start_col + 40) + 1):
        n = _num(ws.cell(row=row, column=c).value)
        if n is not None:
            out.append(n)
            if len(out) >= limit:
                break
    return out


def _scan(wb, concepts):
    """{concept: [5 annual values]} found by label anywhere in the workbook."""
    found = {}
    for ws in wb.worksheets:
        if _SKIP_SHEET.search(ws.title) or ws.max_row > 400:
            continue
        # a 60-month sheet has far more numeric columns than an annual one
        if ws.max_column > 24:
            continue
        for row in range(1, min(ws.max_row, 200) + 1):
            label = _norm(_row_label(ws, row))
            if not label:
                continue
            for concept, patterns in concepts.items():
                if concept in found:
                    continue
                if any(re.search(p, label) for p in patterns):
                    vals = _row_numbers(ws, row, 2)
                    # A real series, not a stray cell, and not a mostly-zero row. A
                    # grant-funded project has no term loan, so its DSCR row is zeros
                    # (bar a stray first year); surfacing "0.07×" reads as broken
                    # rather than "not applicable", so such rows are left out.
                    nonzero = [v for v in vals if v not in (0, None)]
                    if len(vals) >= 2 and len(nonzero) * 2 > len(vals):
                        found[concept] = (vals + [None] * YEARS)[:YEARS]
    return found


def _first(series):
    return next((v for v in series if v is not None), None)


def _last(series):
    return next((v for v in reversed(series) if v is not None), None)


def _avg(series):
    vals = [v for v in series if v is not None]
    return sum(vals) / len(vals) if vals else None


# The statutory / analytical statements the workbook already computes. Rendering them
# in the Word report is what makes it a full appraisal document rather than a summary,
# and every figure is read from the recalculated workbook so the two always agree.
_STATEMENT_SHEETS = [
    ("Annual_Summary", "Consolidated Five-Year Summary",
     "Production, sales, cost structure and profitability rolled up by year"),
    ("Form_II_Operating", "Operating Statement (Form II)",
     "Projected profitability in the format required for credit appraisal"),
    ("Form_III_BalanceSheet", "Projected Balance Sheet (Form III)",
     "Assets and liabilities at the close of each year"),
    ("Form_IV_CA_CL", "Current Assets & Current Liabilities (Form IV)",
     "The working-capital position year by year"),
    ("Form_V_MPBF", "Maximum Permissible Bank Finance (Form V)",
     "Working-capital gap and the limit the model supports"),
    ("Form_VI_FundFlow", "Fund Flow Statement (Form VI)",
     "Sources and uses of funds through the projection"),
    ("Repayment", "Term Loan Repayment Schedule",
     "Opening balance, interest, principal and closing balance"),
    ("DSCR", "Debt Service Coverage",
     "Cash available for debt service against the obligation"),
    ("Depreciation", "Depreciation Schedule", "Block-wise depreciation"),
    ("Ratios", "Financial Viability Ratios",
     "Liquidity, leverage, profitability and coverage, year by year"),
]


def extract_wc_seed(recalc_bytes: bytes) -> dict:
    """DEPRECATED — DO NOT CALL. "WC & CC-OD Limit" C5/C6/C8/C12/C13 are live formulas in
    every current template (=Form_IV_CA_CL!C14, =MAX(0,C6*(1-C9)-C7), ...). Writing this
    function's static values into the persisted answers clobbered those formulas on every
    generation (see generation_router.py). Kept only so the removal is greppable; wire it
    back only after confirming the sheet no longer links to Form_IV_CA_CL at those cells.

    Year-1 current assets & liabilities from Form IV, returned as "WC & CC-OD Limit"
    input-cell values."""
    try:
        wb = load_workbook(BytesIO(recalc_bytes), data_only=True)
    except Exception:
        return {}
    if "Form_IV_CA_CL" not in wb.sheetnames:
        return {}
    f = wb["Form_IV_CA_CL"]

    def _n(cell):
        v = f[cell].value
        return round(v) if isinstance(v, (int, float)) else 0

    return {
        "WC & CC-OD Limit!C5": _n("C10") + _n("C11"),   # inventory (RM + FG)
        "WC & CC-OD Limit!C6": _n("C12"),               # debtors / receivables
        "WC & CC-OD Limit!C8": _n("C13"),               # cash & bank
        "WC & CC-OD Limit!C12": _n("C16"),              # creditors / payables
        "WC & CC-OD Limit!C13": _n("C17"),              # other current liabilities
    }


# The template's guidance to the person filling it, not part of the assumption itself:
# "Installed Capacity (state your own unit -- tonnes/kg/pieces/sq.ft p.a. -- ...)".
_FILL_GUIDANCE = re.compile(r"\s*\((?:[^()]*\b(?:state|enter|e\.g\.|in\s+months|matching)\b[^()]*)\)", re.I)
# Optional monthly phasing (twelve weights): a workbook detail, not a lending assumption.
# The template's list of choices: "Constitution (Proprietor / Partnership / Pvt Ltd)".
_CHOICE_LIST = re.compile(r"\s*\([^()]*/[^()]*/[^()]*\)")
_PHASING = re.compile(r"phasing|relative\s+weight|\bweights?\b", re.I)


# Units printed beside a figure in column H that belong in the report too.
_SIDE_UNITS = {"days", "months", "years", "yrs"}


def _fmt_assumption(val, fmt: str) -> str:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        if "%" in (fmt or ""):
            return f"{val * 100:.2f}".rstrip("0").rstrip(".") + "%"
        if abs(val) >= 1000:
            return f"{val:,.0f}"
        return f"{val:,.2f}".rstrip("0").rstrip(".")
    return str(val)


def extract_key_assumptions(recalc_bytes: bytes) -> list:
    """The input assumptions the whole model is built on, as (label, value) pairs —
    a CA reads these first to judge whether the projections are reasonable.

    A row whose figures run ACROSS the sheet under a header row ("Yr 1 ... Yr 5" for
    utilisation, "Segment name | Share of revenue" for the market) is shown whole —
    reading column C alone printed Year 1 only and dropped every segment's share."""
    try:
        wb = load_workbook(BytesIO(recalc_bytes), data_only=True)
    except Exception:
        return []
    if "Assumptions" not in wb.sheetnames:
        return []
    ws = wb["Assumptions"]
    unit = ws["H16"].value if isinstance(ws["H16"].value, str) else ""
    unit = "" if unit.strip().lower().startswith("units") else unit.strip()
    unit_word = unit[:-5].strip() if unit.lower().endswith(" p.a.") else unit

    def across(row):
        vals = []
        for col in range(3, 8):                    # C..G: five years / name + share
            v = ws.cell(row=row, column=col).value
            if v is None or (isinstance(v, str) and not v.strip()):
                break
            vals.append((v, ws.cell(row=row, column=col).number_format or ""))
        return vals

    out = []
    header = None            # the column headers of the block being read, if any
    for row in range(1, min(ws.max_row, 70) + 1):
        label = ws.cell(row=row, column=2).value
        if not isinstance(label, str) or len(label.strip()) < 2 or label.startswith("="):
            continue
        label = _CHOICE_LIST.sub("", _FILL_GUIDANCE.sub("", label.strip())).strip()
        if _PHASING.search(label):
            continue
        vals = across(row)
        if not vals:
            header = None
            # section headers (A. FINANCING, B. CAPACITY …) keep the structure readable
            if label[:2].rstrip(".").isalpha() and label.isupper() or label.endswith(":"):
                out.append((label, None))
            continue
        if len(vals) > 1 and all(isinstance(v, str) for v, _ in vals):
            # a column-header row ("Yr 1 | Yr 2 | ..." / "Segment name | Share ...")
            header = [str(v).strip() for v, _ in vals]
            if label.isupper() or label[:2].rstrip(".").isalpha() and label[:3].strip().endswith("."):
                out.append((label, None))
            continue
        label = label.lstrip("→ ").strip()
        if header and len(vals) > 1 and all(isinstance(v, (int, float)) for v, _ in vals) \
                and re.match(r"(?i)yr|year", header[0]):
            # utilisation across five years: one readable line
            name = "Capacity utilisation" if re.search(r"(?i)enter\s+%|utili", label) else label
            shown = ", ".join(f"{h}: {_fmt_assumption(v, f)}"
                              for h, (v, f) in zip(header, vals))
            out.append((name, shown))
            continue
        if isinstance(vals[0][0], str) and len(vals) > 1:
            # a named row: "Segment 1 | Wholesalers | 60%"
            rest = " × ".join(_fmt_assumption(v, f) for v, f in vals[1:])
            out.append((label, f"{vals[0][0]} — {rest}"))
            continue
        if header and len(vals) > 1 and all(isinstance(v, (int, float)) and not v
                                            for v, _ in vals):
            out.append((label, "Nil"))
            continue
        if header and len(vals) > 1:
            # figures under named columns: "Volume / units (Yr 1): 15,000; ₹ / unit: 10"
            out.append((label, "; ".join(f"{h}: {_fmt_assumption(v, f)}"
                                         for h, (v, f) in zip(header, vals))))
            continue
        val, fmt = vals[0]
        shown = _fmt_assumption(val, fmt)
        side = ws.cell(row=row, column=8).value
        side = side.strip() if isinstance(side, str) else ""
        if unit_word and re.match(r"(?i)installed\s+capacity", label):
            shown = f"{shown} {unit}"
        elif side.lower() in _SIDE_UNITS and isinstance(val, (int, float)):
            shown = f"{shown} {side}"
        if unit_word:
            label = re.sub(r"(?i)\bper\s+unit\b", f"per {unit_word}", label)
        out.append((label, shown))
    # drop a trailing header with nothing under it
    while out and out[-1][1] is None:
        out.pop()
    return out


# A sheet's own column-header row, which is not part of the data.
_HEADER_LABEL = re.compile(r"^(particulars?|ratio|indicator|item|description|head)s?$", re.I)
_YEAR_HEADER = re.compile(r"^(yr|year)\s*\d", re.I)


def _sheet_table(ws, max_rows=60):
    """A sheet's labelled rows × five year columns, as display rows.

    Returns [(label, [v1..v5], is_heading)]. A row whose label has no numbers beside it
    is treated as a sub-heading (the CMA sheets use those to group lines)."""
    out = []
    for row in range(1, min(ws.max_row, max_rows) + 1):
        label = None
        for col in (2, 1):
            v = ws.cell(row=row, column=col).value
            if isinstance(v, str) and len(v.strip()) > 1 and not v.startswith("="):
                label = v.strip()
                break
        if not label:
            continue
        # The Repayment sheet carries a month-by-month schedule below its annual table.
        # That section's columns are MONTHS, so reading on would pull M2..M6 into the
        # report as if they were Year 1..Year 5. The banner marks where years stop.
        if label.upper().startswith("MONTH-BY-MONTH"):
            break
        vals = [_num(ws[f"{c}{row}"].value) for c in _YEAR_COLS]
        if all(v is None for v in vals):
            # skip the sheet's own title/subtitle rows, keep genuine group headings
            if row <= 3 or len(label) > 70:
                continue
            # ...and skip the sheet's COLUMN-header row ("Particulars | Year 1 | …"),
            # which otherwise came through as an empty group heading above the data.
            if _HEADER_LABEL.match(label):
                continue
            if any(isinstance(ws[f"{c}{row}"].value, str) and
                   _YEAR_HEADER.match(str(ws[f"{c}{row}"].value).strip())
                   for c in _YEAR_COLS):
                continue
            out.append((label, [None] * 5, True))
        else:
            out.append((label, vals, False))
    # drop a trailing heading with nothing under it
    while out and out[-1][2]:
        out.pop()
    return out


def extract_statement_tables(recalc_bytes: bytes) -> list:
    """[{key, title, subtitle, rows}] for each statutory statement present."""
    try:
        wb = load_workbook(BytesIO(recalc_bytes), data_only=True)
    except Exception:
        return []
    tables = []
    for sheet, title, subtitle in _STATEMENT_SHEETS:
        if sheet not in wb.sheetnames:
            continue
        rows = _sheet_table(wb[sheet])
        if len([r for r in rows if not r[2]]) >= 2:      # at least two real data rows
            tables.append({"key": sheet, "title": title, "subtitle": subtitle, "rows": rows})
    return tables


_SEGMENT_BLOCK = re.compile(r"revenue\s+by\s+target\s+market\s+segment", re.I)
_YEAR_TOTAL = re.compile(r"^\s*yr\s*(\d)\s*total\s*$", re.I)


def extract_market_segments(recalc_bytes: bytes) -> list:
    """The target-market revenue split read out of the recalculated workbook, so the
    Word report shows the same segments and the same rupees the workbook does.

    Every CMA workbook (the Bank Loan "Sales" sheet and the industry templates'
    "Revenue Build-Up") carries a block headed "REVENUE BY TARGET MARKET SEGMENT", one
    row per segment until its "Total" row, with each year's total in a column headed
    "Yr N Total". Both are FOUND by their labels, not assumed at fixed rows: the Bank
    Loan sheet once gained its ancillary-income rows above the block and the fixed
    offsets went on reading "By-product — units" as a market segment.

    The shares live on Assumptions D58:D62, in segment order.
    """
    try:
        wb = load_workbook(BytesIO(recalc_bytes), data_only=True)
    except Exception:
        return []
    a = wb["Assumptions"] if "Assumptions" in wb.sheetnames else None
    sheet = next((n for n in ("Revenue Build-Up", "Sales") if n in wb.sheetnames), None)
    if not sheet:
        return []
    s = wb[sheet]

    head = next((r for r in range(1, min(s.max_row, 120) + 1)
                 if isinstance(s.cell(row=r, column=1).value, str)
                 and _SEGMENT_BLOCK.search(s.cell(row=r, column=1).value)), None)
    if head is None:
        return []
    totals = {}
    for r in range(1, head):
        for c in range(2, s.max_column + 1):
            v = s.cell(row=r, column=c).value
            m = _YEAR_TOTAL.match(v) if isinstance(v, str) else None
            if m:
                totals.setdefault(int(m.group(1)), c)
        if 1 in totals and 5 in totals:
            break
    c1, c5 = totals.get(1), totals.get(5)

    out = []
    for i in range(5):                       # at most five segments (Assumptions 58:62)
        row = head + 1 + i
        name = s.cell(row=row, column=1).value
        if isinstance(name, str) and name.strip().lower().startswith("total"):
            break
        if not isinstance(name, str) or not name.strip():
            continue
        v1 = _num(s.cell(row=row, column=c1).value) if c1 else None
        v5 = _num(s.cell(row=row, column=c5).value) if c5 else None
        share = _num(a.cell(row=58 + i, column=4).value) if a else None
        if v1 is None and v5 is None and share is None:
            continue
        out.append({"name": name.strip(), "share": share, "y1": v1, "y5": v5})
    return out


def extract_financial_summary(recalc_bytes: bytes) -> dict:
    """Pull the shared 5-year figures out of ANY recalculated workbook."""
    try:
        wb = load_workbook(BytesIO(recalc_bytes), data_only=True)
    except Exception:
        logger.warning("financial_summary: could not open recalculated workbook", exc_info=True)
        return {}

    series = _scan(wb, _CONCEPTS)
    ratios = _scan(wb, _RATIO_CONCEPTS)

    if not series and not ratios:
        logger.warning("financial_summary: no labelled figures found in %s", wb.sheetnames)
        return {}

    revenue = series.get("Net Sales / Revenue", [None] * YEARS)
    ebitda = series.get("EBITDA", [None] * YEARS)
    pat = series.get("Profit After Tax", [None] * YEARS)
    dscr = ratios.get("DSCR", [None] * YEARS)

    return {
        "years": [f"Year {i + 1}" for i in range(YEARS)],
        "series": {k: v for k, v in series.items()},
        "ratios": {k: v for k, v in ratios.items()},
        "cards": {
            "revenue_y1": _first(revenue),
            "revenue_y5": _last(revenue),
            "ebitda_y5": _last(ebitda),
            "pat_y5": _last(pat),
            "avg_dscr": _avg(dscr),
            "net_margin_y5": _last(ratios.get("Net Profit Margin", [None] * YEARS)),
        },
    }
