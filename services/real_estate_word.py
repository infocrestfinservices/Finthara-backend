"""
real_estate_word.py

The Word report (long and short) for a REAL ESTATE project inside Bank Loan -> Real Estate:
Residential (build and sell), Commercial (build and lease) and Residential-cum-Commercial
(mixed-use). REAL ESTATE ONLY.

Why a separate builder: the Bank Loan CMA report (word_builder / short_report) is laid out
for an operating business -- working capital, MPBF, CMA forms -- and reads CMA labels that a
Real Estate model does not have. This module lays out the report a lender needs for a
property project and REUSES word_builder's look (cover, contents, headings, tables, KPI
tiles); it changes nothing in word_builder.py, short_report.py or report_charts.py, so the
CMA report is untouched.

Agreed 27 Nov 2026:
  * Part A (this file): every section is written from the recalculated workbook's own
    figures and the promoter's own answers -- no AI writes any of it. The only model-written
    prose is the Part B sections (Executive Summary, Business Model, Market and Demand,
    Feasibility Assessment, SWOT -- services/real_estate_ai.py, data-only and guarded) and
    the References; a Part B section that was not written is simply left out;
  * the Word report is YEAR-WISE only; the 60-month table stays in the Excel workbook;
  * the verdict is the Real Estate one (model["real_estate"]["verdict"]);
  * limitations are each segment's TRUE ones (Residential: the template's 4 quirks);
  * no figure is invented: what the promoter did not give reads "Not provided by the
    promoter"; derived figures (shares, ratios, totals) are computed from the tables.
"""

from __future__ import annotations

import logging
import re
from typing import List, Optional

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

from services import word_builder as wb

logger = logging.getLogger("real_estate")

COVER_LABEL = "Real Estate Project"
NOT_GIVEN = "Not provided by the promoter"
YEARS = ["Year 1", "Year 2", "Year 3", "Year 4", "Year 5"]

SEGMENT_NAMES = {"residential": "Residential project (homes built to sell)",
                 "commercial": "Commercial project (space built to lease)",
                 "mixed": "Residential-cum-commercial project (flats to sell + space to lease)"}

TIER_MEANING = {
    # Residential (loan cover)
    "STRONG": "The loan is well covered by the project's own cash.",
    "ACCEPTABLE": "The loan is covered with a reasonable cushion.",
    "WEAK": "The loan can be repaid, but with a thin margin of safety.",
    "NOT BANKABLE": "On these figures the loan is not covered; the plan has to change "
                    "before a lender can consider it.",
    "NO LOAN": "The project takes no bank loan, so no lending test applies.",
    "REVIEW REQUIRED": "Some figures are outside the normal range and must be checked "
                       "before the result can be relied on.",
    # Commercial (DSCR)
    "BANKABLE": "The rent covers the loan instalments by the margin lenders usually ask for.",
    "FUNDING GAP": "Cash runs short at some point; the promoter must bring in more money.",
    "NO DEBT": "The project takes no bank loan, so no lending test applies.",
    # Mixed-use (covenant tests)
    "SUPPORTABLE": "Every applicable lending test is met.",
    "SUPPORTABLE WITH REVIEW": "The lending tests are met, but some points need a "
                               "lender's attention.",
    "NOT SUPPORTABLE AS STRUCTURED": "One or more lending tests fail; the loan or the "
                                     "funding plan has to be restructured.",
    "NO BANK LOAN ENTERED": "The project takes no bank loan, so no lending test applies.",
}
GOOD = {"STRONG", "ACCEPTABLE", "BANKABLE", "SUPPORTABLE"}
AMBER = {"WEAK", "SUPPORTABLE WITH REVIEW", "REVIEW REQUIRED", "NO LOAN", "NO DEBT",
         "NO BANK LOAN ENTERED"}

# Rows printed bold on the sub-total shade.
_TOTAL_ROW = re.compile(r"^(total|net profit|profit after tax|closing|net operating income|"
                        r"net cash|net operating cash|net financing|gross profit|ebitda)", re.I)

# The bold lead-ins of the Residential template's four stated quirks (same order as
# real_estate_report.limitations()).
_RESIDENTIAL_LEADS = ["Revenue is recognised at possession",
                      "Tax is worked out yearly with losses set off",
                      "Overheads stop when the project is done",
                      "Payouts only after the loan is repaid",
                      "Construction cost is per sq ft of saleable area"]


# ── small helpers ─────────────────────────────────────────────────────────────
def _re(model: dict) -> dict:
    return model.get("real_estate") or {}


def segment(model: dict) -> str:
    return str(_re(model).get("segment") or "residential")


def _k(model: dict) -> dict:
    return _re(model).get("kpis") or {}


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _value(label: str, v) -> str:
    """One year-wise cell, formatted by what its row is."""
    if not _is_num(v):
        return "—"
    if abs(v) < 0.005:
        return "0"
    if v < 0:
        return "-" + _value(label, -v)
    low = label.lower()
    if "dscr" in low:
        from services.mixed_use_report import fmt_cover
        return fmt_cover(v).replace("x", "×")
    if "(x)" in low or " cover" in low or "debt to equity" in low:
        return wb._ratio(v)
    if any(w in low for w in ("occupancy", "margin", "change", "share")):
        return wb._pct(v)
    if "months" in low or low.startswith("units") or "(units)" in low:
        return f"{v:,.0f}"
    return wb._inr(v) if abs(v) >= 1000 else f"{v:,.2f}"


def money_words(v) -> str:
    """Narrative amount: ₹1.20 crore (₹11,999,988)."""
    if not _is_num(v):
        return "—"
    sign, a = ("-" if v < 0 else ""), abs(v)
    if a >= 1e7:
        return f"{sign}₹{a / 1e7:,.2f} crore (₹{a:,.0f})"
    if a >= 1e5:
        return f"{sign}₹{a / 1e5:,.2f} lakh (₹{a:,.0f})"
    return f"{sign}₹{a:,.0f}"


def _pct(v):
    return f"{v:.1%}" if _is_num(v) else "n/a"


def _x(v):
    return f"{v:.2f}x" if _is_num(v) else "n/a"


def _para(doc, text, *, size=10, bold=False, italic=False, after=6, color=None):
    p = doc.add_paragraph()
    r = p.add_run(text)
    r.font.size = Pt(size)
    r.bold = bold
    r.italic = italic
    if color is not None:
        r.font.color.rgb = color
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p.paragraph_format.space_after = Pt(after)
    return p


def _lead_split(text: str):
    """A bullet's bold lead-in: the text before the first ':' / ' — ', else the first
    clause (up to a comma or semicolon) when short, else none."""
    t = str(text).strip()
    for sep in (": ", " — "):
        i = t.find(sep)
        if 0 < i <= 70:
            return t[:i], t[i + len(sep):]
    m = re.match(r"^(.{12,70}?)[,;]\s+(.*)$", t)
    if m:
        return m.group(1), m.group(2)
    return None, t


def _bullets(doc, items):
    """items: str or (lead, text). Same List Bullet style as the reference; a bold lead-in
    phrase, then the explanation."""
    for it in items:
        lead, text = it if isinstance(it, tuple) else _lead_split(it)
        if not str(text or "").strip() and not lead:
            continue
        p = doc.add_paragraph(style="List Bullet") if "List Bullet" in doc.styles else \
            doc.add_paragraph()
        if lead:
            r = p.add_run(lead.rstrip(".") + ". ")
            r.bold = True
            r.font.size = Pt(10)
        r = p.add_run(str(text).strip()[0].upper() + str(text).strip()[1:] if text else "")
        r.font.size = Pt(10)
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.space_after = Pt(3)


def _repeat_header(table):
    """Header row repeats when a table runs onto the next page; rows never split."""
    try:
        rows = table.rows
        trPr = rows[0]._tr.get_or_add_trPr()
        h = OxmlElement("w:tblHeader")
        h.set(qn("w:val"), "true")
        trPr.append(h)
        for row in rows:
            pr = row._tr.get_or_add_trPr()
            c = OxmlElement("w:cantSplit")
            c.set(qn("w:val"), "true")
            pr.append(c)
    except Exception:
        logger.debug("repeat header failed", exc_info=True)


def _keep_together(table, max_rows=6):
    """A short table moves to the next page whole instead of leaving a row or two behind."""
    if len(table.rows) > max_rows:
        return
    for row in table.rows[:-1]:
        for cell in row.cells:
            for p in cell.paragraphs:
                p.paragraph_format.keep_with_next = True


def _table(doc, headers, rows, caption=None):
    if caption:
        wb._table_caption(doc, caption)
    t = wb._data_table(doc, headers, rows)
    _repeat_header(t)
    _keep_together(t)
    return t


def _verdict(model: dict):
    v = _re(model).get("verdict")
    if isinstance(v, (list, tuple)) and v:
        return str(v[0]), str(v[1] if len(v) > 1 else "")
    return None, None


def _sentence(s: str) -> str:
    s = str(s or "").strip()
    return (s[0].upper() + s[1:] + ("" if s.endswith(".") else ".")) if s else ""


def _verdict_box(doc, model: dict):
    tier, why = _verdict(model)
    if not tier:
        return
    fill = "DFF0E3" if tier in GOOD else "FFF3D6" if tier in AMBER else "F9DEDC"
    t = doc.add_table(rows=1, cols=1)
    wb._borders(t, hex_color="C9A96A", size=8)
    cell = t.cell(0, 0)
    wb._shade(cell, fill)
    wb._cell_text(cell, f"BANK VERDICT:  {tier}", bold=True, size=13, color=wb.INDIGO_DEEP)
    if why:
        p = cell.add_paragraph()
        r = p.add_run(_sentence(why))
        r.font.size = Pt(10)
    meaning = TIER_MEANING.get(tier)
    if meaning:
        p = cell.add_paragraph()
        r = p.add_run(meaning)
        r.italic = True
        r.font.size = Pt(9.5)
    doc.add_paragraph()


def _kpi_strip(doc, model: dict):
    """Four big-number tiles, as under the reference's Executive Summary."""
    k, seg = _k(model), segment(model)
    cover = _re(model).get("cover") or {}
    if seg == "residential":
        items = [("Total sales value", wb._inr(k.get("total_revenue"))),
                 ("Net profit", wb._inr(k.get("net_profit"))),
                 ("Project IRR", _pct(k.get("project_irr"))),
                 ("Repayment cover", wb._ratio(cover.get("repayment_cover")))]
    elif seg == "commercial":
        items = [("Total project cost", wb._inr(k.get("total_project_cost"))),
                 ("Stabilised annual NOI", wb._inr(k.get("stabilised_noi"))),
                 ("Average DSCR", wb._ratio(k.get("avg_dscr"))),
                 ("Equity IRR", _pct(k.get("equity_irr")))]
    else:
        items = [("Flat sales booked", wb._inr(k.get("sales_booked"))),
                 ("Net profit after tax", wb._inr(k.get("net_profit"))),
                 ("Weakest-year DSCR", _value("DSCR", k.get("min_dscr"))),
                 ("Project IRR", _pct(k.get("project_irr")))]
    items = [(lbl, v) for lbl, v in items if v not in ("—", "n/a")]
    if not items:
        return
    table = doc.add_table(rows=2, cols=len(items))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    wb._borders(table, hex_color="FFFFFF", size=14)
    for i, (label, value) in enumerate(items):
        top, bot = table.cell(0, i), table.cell(1, i)
        wb._shade(top, wb.INDIGO_HEX)
        wb._shade(bot, wb.LAVENDER)
        wb._cell_text(top, value, bold=True, size=19, align=WD_ALIGN_PARAGRAPH.CENTER,
                      white=True, space=9)
        wb._cell_text(bot, label.upper(), size=8, align=WD_ALIGN_PARAGRAPH.CENTER,
                      color=wb.INDIGO_DEEP, space=5)
    doc.add_paragraph()


# ── the project's own inputs (deterministic; the same reconcile the model used) ──
def _inputs(model: dict, project: dict) -> dict:
    stored = _re(model).get("inputs")
    if isinstance(stored, dict):
        return stored
    try:
        from services import real_estate_bank_loan as rebl
        return rebl._reconcile(project.get("purpose_answers") or {}, None).get("values") or {}
    except Exception:
        logger.debug("real estate word: could not re-read the inputs", exc_info=True)
        return {}


def _answers(project: dict) -> dict:
    return project.get("purpose_answers") or {}


def _location(project: dict) -> str:
    return str(project.get("location") or _answers(project).get("location")
               or NOT_GIVEN).strip()


def _construction_months(model, inp) -> Optional[int]:
    x = inp.get("construction_months")
    return int(x) if _is_num(x) else None


def _mix_text(model: dict, project: dict) -> str:
    inp, seg, k = _inputs(model, project), segment(model), _k(model)
    parts = []
    units = inp.get("unit_mix") or []
    if units:
        n = sum(u.get("units") or 0 for u in units)
        parts.append(f"{n:,.0f} flats (" + ", ".join(
            f"{u.get('name')} × {u.get('units'):,.0f}" for u in units) + ")")
    elif _is_num(inp.get("total_units")):
        parts.append(f"{inp['total_units']:,.0f} flats")
    spaces = inp.get("space_mix") or []
    if seg == "commercial" and spaces:
        la = k.get("leasable_area_sqft")
        parts.append((f"{la:,.0f} sq ft of leasable space (" if _is_num(la) else
                      "leasable space (") + ", ".join(
            f"{s.get('name')} {s.get('share', 0):.0%}" for s in spaces) + ")")
    elif spaces:
        parts.append(f"{sum(s.get('area_sqft') or 0 for s in spaces):,.0f} sq ft of commercial "
                     "space for lease (" + ", ".join(
                         f"{s.get('name')} {s.get('area_sqft'):,.0f} sq ft" for s in spaces) + ")")
    return " and ".join(parts)


# ── tables built from the model ───────────────────────────────────────────────
def _tables_by_key(model: dict) -> dict:
    out = {t.get("key"): t for t in (model.get("statement_tables") or []) if t.get("key")}
    sc = _re(model).get("scenario")
    if sc:
        out[sc.get("key", "re_scenario")] = sc
    return out


def _row(t: Optional[dict], *labels) -> Optional[list]:
    """The values of the first row whose label starts with one of `labels`."""
    if not t:
        return None
    for label in labels:
        for lbl, vals, is_heading in t.get("rows") or []:
            if not is_heading and str(lbl).lower().startswith(label.lower()):
                return list(vals or [])
    return None


def _total(vals) -> Optional[float]:
    nums = [v for v in (vals or []) if _is_num(v)]
    return sum(nums) if nums else None


def _last(vals):
    nums = [v for v in (vals or []) if _is_num(v)]
    return nums[-1] if nums else None


def cost_and_means(model: dict, project: dict) -> list:
    """[(label, amount, is_total)] -- cost of the project, then the means of finance."""
    seg, k, inp, by = segment(model), _k(model), _inputs(model, project), _tables_by_key(model)
    rows: list = []
    if seg == "residential":
        cost = by.get("re_cost")
        for label in ("Land", "Construction", "Approvals & permits",
                      "Design & professional fees", "Contingency"):
            v = _total(_row(cost, label))
            if v:
                rows.append((label, v, False))
        total = _total(_row(cost, "Total development cost")) or k.get("total_development_cost")
        rows.append(("Total cost of the project", total, True))
        eq = _total(_row(by.get("re_cash_flow"), "Equity brought in"))
        loan = (_re(model).get("cover") or {}).get("loan_amount")
        means = [("Own money (promoter's equity)", eq), ("Bank loan", loan)]
        rest = (total or 0) - (eq or 0) - (loan or 0)
        if total and rest > 0.5:
            means.append(("Balance funded from buyers' payments during construction", rest))
    elif seg == "commercial":
        land = inp.get("land_cost")
        base, cap = k.get("base_development_cost"), k.get("capitalised_interest")
        total = k.get("total_project_cost")
        if _is_num(land) and _is_num(base):
            rows.append(("Land", land, False))
            rows.append(("Construction, soft costs and contingency", base - land, False))
        elif _is_num(base):
            rows.append(("Land, construction and fees", base, False))
        if cap:
            rows.append(("Interest capitalised during construction", cap, False))
        rows.append(("Total cost of the project", total, True))
        means = [("Own money (promoter's equity)", k.get("planned_equity")),
                 ("Bank loan", k.get("total_debt"))]
        if k.get("sponsor_top_up"):
            means.append(("Additional own money needed (funding gap)", k["sponsor_top_up"]))
    else:
        land, total = inp.get("land_cost"), k.get("land_and_construction")
        if _is_num(land) and _is_num(total):
            rows.append(("Land", land, False))
            rows.append(("Construction, soft costs and contingency", total - land, False))
        rows.append(("Total cost of the project", total, True))
        means = [("Own money (promoter's equity)", k.get("funded_by_equity")),
                 ("Bank loan", k.get("funded_by_loan"))]
        if k.get("funding_gap"):
            means.append(("Additional own money needed (funding gap)", k["funding_gap"]))
        if k.get("funded_by_collections"):
            means.append(("Balance funded from buyers' payments and rent",
                          k["funded_by_collections"]))
    rows.append(("MEANS OF FINANCE", None, True))
    rows += [(lbl, v, False) for lbl, v in means if _is_num(v) and v]
    rows.append(("Total means of finance", sum(v for _, v in means if _is_num(v)), True))
    return rows


def _cost_means_table(doc, model, project):
    rows = cost_and_means(model, project)
    total = next((v for lbl, v, _ in rows if lbl == "Total cost of the project"), None)
    body = []
    for lbl, v, is_total in rows:
        if v is None:
            body.append([lbl, "", ""])
            continue
        share = wb._pct(v / total) if _is_num(total) and total else "—"
        body.append([lbl, wb._inr(v), share])
    t = _table(doc, ["Particulars", "Amount", "Share of project cost"], body,
               caption="Cost of the Project and Means of Finance (₹)")
    for i, (lbl, v, is_total) in enumerate(rows, start=1):
        if is_total:
            for c in t.rows[i].cells:
                wb._shade(c, "DCE3EB")
                for p in c.paragraphs:
                    for r in p.runs:
                        r.bold = True


def revenue_mix(model: dict, project: dict):
    """(unit rows, space rows): base-price sales value / stabilised rent by type."""
    inp, seg, k = _inputs(model, project), segment(model), _k(model)
    units = []
    for u in inp.get("unit_mix") or []:
        n, s, p = u.get("units"), u.get("size_sqft"), u.get("price_per_sqft")
        if _is_num(n) and _is_num(s) and _is_num(p):
            units.append((u.get("name"), n, s, p, n * s * p))
    spaces = []
    for s in inp.get("space_mix") or []:
        if seg == "commercial":
            la = k.get("leasable_area_sqft")
            area = (s.get("share") or 0) * la if _is_num(la) else None
            occ = inp.get("stabilised_occupancy")
            rent = s.get("rent")
        else:
            area, occ, rent = s.get("area_sqft"), s.get("occupancy"), s.get("rent_per_sqft_month")
        if _is_num(area) and _is_num(rent):
            spaces.append((s.get("name"), area, rent, occ,
                           area * rent * 12 * (occ if _is_num(occ) else 1)))
    return units, spaces


# ── deterministic commentary ──────────────────────────────────────────────────
# key -> (what the table shows, what it means for the lender, [(row label, kind)])
# kind: flow (total over 5 years + peak year) | position (Year 1 -> Year 5) | ratio
COMMENTARY = {
    "re_sales": ("Units booked each year, the value of those bookings and the cash collected "
                 "from buyers under the payment plan.",
                 "Collections, not bookings, are what repay the loan; the difference between "
                 "the two is money still due from buyers.",
                 [("Units sold", "count"), ("Total booking value", "flow"),
                  ("Total collections", "flow"), ("Units unsold at year end", "position")]),
    "re_cost": ("Land, construction and the other development costs, by the year they are "
                "spent.",
                "The spend is heaviest in the construction years, which is when own money and "
                "the loan are drawn.",
                [("Land", "flow"), ("Construction", "flow"), ("Approvals", "flow"),
                 ("Total development cost", "flow")]),
    "re_loan": ("How the loan is drawn, the interest it carries and when it is repaid.",
                "The loan is drawn once and repaid once from the project's cash; the cover at "
                "the repayment month is shown in the Loan Cover section.",
                [("Loan drawn", "flow"), ("Interest paid", "flow"), ("Loan repaid", "flow"),
                 ("Closing loan", "position"), ("Closing cash", "position")]),
    "re_pnl": ("Revenue recognised from sales, the cost of the units sold, overheads, interest "
               "and tax, year by year.",
               "Profit after interest and tax is the cushion that protects the lender if "
               "prices or sales speed fall short.",
               [("Revenue", "flow"), ("Gross profit", "flow"), ("EBITDA", "flow"),
                ("Interest", "flow"), ("Net profit", "flow")]),
    "re_cash_flow": ("Cash in from buyers and cash out on land, construction, overheads and "
                     "tax, then the money from own funds and the loan.",
                     "A closing cash balance that never goes below zero means the project can "
                     "pay its way through construction.",
                     [("Customer collections", "flow"), ("Net operating cash flow", "flow"),
                      ("Equity brought in", "flow"), ("Loan drawn", "flow"),
                      ("Closing cash balance", "position")]),
    "re_balance_sheet": ("What the project owns and owes at the end of each year.",
                         "The loan outstanding against total assets shows how much of the "
                         "project the bank is financing at each point.",
                         [("Total assets", "position"), ("Loan outstanding", "position"),
                          ("Equity", "position"), ("Retained earnings", "position")]),
    "co_revenue": ("How the building fills up, the rent and CAM it earns and the net operating "
                   "income (NOI) left after running costs.",
                   "NOI is the cash that services the loan; its build-up during lease-up is "
                   "the main risk window for the lender.",
                   [("Average occupancy", "ratio"), ("Gross rental income", "flow"),
                    ("Total revenue", "flow"), ("Net operating income", "flow")]),
    "co_development": ("Development spend each year and how it was funded.",
                       "Interest during construction is added to the cost, so the loan and own "
                       "money together must cover it.",
                       [("Base development spend", "flow"), ("Capitalised interest", "flow"),
                        ("Loan drawn", "flow"), ("Own money", "flow")]),
    "co_pnl": ("Rent, running costs, depreciation, interest, the assumed sale at the exit "
               "month and tax, year by year.",
               "Operating profit before the assumed sale is what the lender relies on; the "
               "sale gain is an estimate, not cash in hand until the property is sold.",
               [("Total revenue", "flow"), ("Net operating income", "flow"),
                ("Interest expense", "flow"), ("Gain on sale", "flow"),
                ("Net profit after tax", "flow")]),
    "co_cash_flow": ("Cash from operations, construction spend, the loan and the sale "
                     "proceeds, year by year.",
                     "Cash from operations must meet the instalments once the moratorium "
                     "ends; the sale proceeds come only at the exit month.",
                     [("Cash flow from operations", "flow"), ("Loan drawn", "flow"),
                      ("Principal repaid", "flow"), ("Net sale proceeds", "flow"),
                      ("Closing cash", "position")]),
    "co_balance_sheet": ("The property, the loan and the owners' equity at each year end.",
                         "The property value net of depreciation is the lender's main "
                         "security.",
                         [("Net property", "position"), ("Loan outstanding", "position"),
                          ("Total equity", "position")]),
    "co_loan_dscr": ("Net operating income against the loan instalments due, year by year.",
                     "DSCR is counted only for operating years with instalments due; the "
                     "weakest year matters most to a lender.",
                     [("Net operating income", "flow"), ("Total debt service", "flow"),
                      ("DSCR", "ratio"), ("Interest cover", "ratio"),
                      ("Loan outstanding", "position")]),
    "mx_sales": ("Flat sales booked, the cash collected from buyers, the balance still due and "
                 "the commercial rent, year by year.",
                 "Buyers' payments fund construction; rent starts only once the building is "
                 "complete and let.",
                 [("Flat sales booked", "flow"), ("Cash collected", "flow"),
                  ("Balance still due", "position"), ("Commercial rental income", "flow")]),
    "mx_loan": ("How the loan is drawn with construction, the interest it carries and the "
                "principal repaid.",
                "Principal is repaid in equal instalments after the moratorium; any balance "
                "left at month 60 is still owed at the end of the model.",
                [("Loan drawn", "flow"), ("Interest charged", "flow"),
                 ("Principal repaid", "flow"), ("Loan outstanding", "position")]),
    "mx_pnl": ("Flat revenue recognised as construction progresses, rent, costs, interest and "
               "tax, year by year.",
               "Flat revenue follows construction progress, so profit is lumpy; the rent "
               "gives a steadier base in the later years.",
               [("Total revenue", "flow"), ("EBITDA", "flow"), ("Interest expense", "flow"),
                ("Profit before tax", "flow"), ("Profit after tax", "flow")]),
    "mx_cash_flow": ("The project's cash before the loan and tax, then tax, debt service and "
                     "own money.",
                     "A closing cash balance that never goes below zero means the funding "
                     "plan holds; any shortfall is shown as a funding gap.",
                     [("Net project cash flow", "flow"), ("Debt service", "flow"),
                      ("Own money in", "flow"), ("Closing cash", "position")]),
    "mx_balance_sheet": ("What the project owns and owes at each year end, including flats "
                         "under construction and the commercial property.",
                         "The balance check of zero confirms the statements tie out.",
                         [("Total assets", "position"), ("Bank loan", "position"),
                          ("Total equity", "position")]),
    "mx_bank": ("Cash available for debt service against interest and principal, year by "
                "year.",
                "DSCR and interest cover are tested only in repayment years, on each year's "
                "own cash flow.",
                [("Cash flow available", "flow"), ("Total debt service", "flow"),
                 ("DSCR", "ratio"), ("Interest cover", "ratio"),
                 ("Loan outstanding", "position")]),
}


def _years_of(vals, pred):
    return [i + 1 for i, v in enumerate(vals or []) if _is_num(v) and pred(v)]


def _bullet_for(label: str, vals: list, kind: str, display: str):
    nums = [(i + 1, v) for i, v in enumerate(vals or []) if _is_num(v)]
    if not nums or not any(abs(v) > 0.005 for _, v in nums):
        return None
    nonzero = [(i, v) for i, v in nums if abs(v) > 0.005]
    # A row shown as a deduction (all its amounts negative) is described by its size, with a
    # note that the table shows it as a deduction -- "a cost of ₹3.67 Cr", not "-₹3.67 Cr".
    deduction = kind == "flow" and nonzero and all(v < 0 for _, v in nonzero)
    sign = -1 if deduction else 1
    tail = "; shown as a deduction in the table." if deduction else "."
    if kind in ("flow", "count") and len(nonzero) == 1:
        i, v = nonzero[0]
        return (display, f"{_value(label, sign * v) if kind == 'flow' else f'{v:,.0f}'}, all "
                         f"in Year {i}{tail}")
    if kind == "flow":
        tot = sum(v for _, v in nums)
        # "the most" is the largest amount in the row's own direction.
        peak = (min(nums, key=lambda iv: iv[1]) if tot < 0 else
                max(nums, key=lambda iv: iv[1]))
        if tot < 0 and not deduction:
            # some years in, some out, and more out than in over the five years
            return (display, f"a net outflow of {_value(label, -tot)} over the five years, "
                             f"the largest outflow in Year {peak[0]} "
                             f"({_value(label, -peak[1])}).")
        return (display, f"{_value(label, sign * tot)} over the five years, the most in Year "
                         f"{peak[0]} ({_value(label, sign * peak[1])}){tail}")
    if kind == "count":
        tot = sum(v for _, v in nums)
        return (display, f"{tot:,.0f} over the five years, the most in Year "
                         f"{max(nums, key=lambda iv: iv[1])[0]}.")
    if kind == "position":
        when = "start" if str(label).lower().startswith("opening") else "end"
        return (display, f"{_value(label, nums[0][1])} at the {when} of Year {nums[0][0]}, "
                         f"{_value(label, nums[-1][1])} at the {when} of Year {nums[-1][0]}.")
    lo, hi = min(nums, key=lambda iv: iv[1]), max(nums, key=lambda iv: iv[1])
    if lo[0] == hi[0]:
        return (display, f"{_value(label, lo[1])} in Year {lo[0]}, the only year it applies.")
    return (display, f"from {_value(label, lo[1])} (Year {lo[0]}) to {_value(label, hi[1])} "
                     f"(Year {hi[0]}).")


def commentary(t: dict):
    """(summary paragraph, [bullets]) for one year-wise table -- computed from the table, so
    it can never contradict it."""
    spec = COMMENTARY.get(t.get("key"))
    if not spec:
        return None, []
    shows, lender, rows = spec
    bullets = []
    for label, kind in rows:
        for lbl, vals, is_heading in t.get("rows") or []:
            if not is_heading and str(lbl).lower().startswith(label.lower()):
                b = _bullet_for(str(lbl), vals, kind, str(lbl))
                if b:
                    bullets.append(b)
                break
    take = bullets[0] if bullets else None
    summary = f"This table shows {shows[0].lower() + shows[1:]}"
    if take:
        summary += f" {take[0]} comes to {take[1]}"
    summary += f" {lender}"
    return summary, bullets[1:5] if len(bullets) > 1 else bullets


def _section_note(doc, name: str, extra=None):
    """The paragraph + points from real_estate_word_notes.SECTION_NOTES, then any
    project-specific points."""
    from services.real_estate_word_notes import SECTION_NOTES
    text, points = SECTION_NOTES.get(name, (None, []))
    if text:
        _para(doc, text)
    items = list(points) + list(extra or [])
    if items:
        _bullets(doc, items)


def _explain(doc, t: dict, first: Optional[list] = None, limit: int = 6):
    """Under a year-wise table: how to read it, then up to `limit` rows explained -- what
    the row means and this project's figure for it (computed from the table)."""
    from services.real_estate_word_notes import TABLE_NOTES, row_kind, row_note
    text = TABLE_NOTES.get(t.get("key"))
    if text:
        _para(doc, text)
    rows = [(str(lbl), vals) for lbl, vals, h in t.get("rows") or [] if not h]
    order = []
    for want in first or []:
        for lbl, vals in rows:
            if lbl.lower().startswith(want.lower()) and lbl not in [o[0] for o in order]:
                order.append((lbl, vals))
                break
    order += [(lbl, vals) for lbl, vals in rows if lbl not in [o[0] for o in order]]
    items = []
    for lbl, vals in order:
        note = row_note(lbl)
        if not note:
            continue
        fig = _bullet_for(lbl, vals, row_kind(lbl), lbl)
        meaning = note[0].upper() + note[1:]
        items.append((lbl, f"{meaning}. In this project: {fig[1]}" if fig else
                      f"{meaning}. In this project it is nil in every year."))
        if len(items) >= limit:
            break
    if items:
        _bullets(doc, items)


def _stmt_table(doc, t: dict, caption: str, totals: bool = True):
    cols = t.get("columns") or YEARS
    wb._table_caption(doc, caption)
    table = doc.add_table(rows=1, cols=len(cols) + 1)
    wb._borders(table)
    hdr = table.rows[0].cells
    for i, h in enumerate(["Particulars"] + list(cols)):
        wb._cell_text(hdr[i], h, bold=True, white=True, size=9,
                      align=None if i == 0 else WD_ALIGN_PARAGRAPH.CENTER)
        wb._shade(hdr[i], wb.INDIGO_HEX)
    band = 0
    for label, vals, is_heading in t.get("rows") or []:
        cells = table.add_row().cells
        if is_heading:
            wb._cell_text(cells[0], label, bold=True, size=9, color=wb.INDIGO_DEEP)
            for c in cells:
                wb._shade(c, "DCE3EB")
            continue
        vals = list(vals or [])[:len(cols)] + [None] * max(0, len(cols) - len(vals or []))
        total = totals and bool(_TOTAL_ROW.match(str(label)))
        wb._cell_text(cells[0], label, size=9, bold=total)
        for i, v in enumerate(vals, start=1):
            wb._cell_text(cells[i], _value(str(label), v), size=9, bold=total,
                          align=wb.FIGURE_ALIGN)
        fill = "DCE3EB" if total else (wb.LAVENDER if band % 2 == 0 else wb.LAVENDER_SOFT)
        for c in cells:
            wb._shade(c, fill)
        band += 1
    _repeat_header(table)
    _keep_together(table)
    doc.add_paragraph()


def _statement_section(doc, t: dict, numbering, *, level=1):
    title = t["title"]
    if level == 1:
        wb._heading(doc, title, numbering, sub=t.get("subtitle") or "Year-wise")
    else:
        wb._heading(doc, title, level=2)
    summary, bullets = commentary(t)
    if summary:
        _para(doc, summary)
    money = not t.get("key", "").endswith(("_scenario",)) and "DSCR" not in title
    _stmt_table(doc, t, f"{title} (₹)" if money else title)
    spec = COMMENTARY.get(t.get("key"))
    _explain(doc, t, first=[lbl for lbl, _ in spec[2]] if spec else None)


# ── sections ──────────────────────────────────────────────────────────────────
def _brief(model: dict, project: dict) -> List[str]:
    """Executive summary in brief, from the figures (used until the written summary exists)."""
    seg, k, inp = segment(model), _k(model), _inputs(model, project)
    title = project.get("title") or "The project"
    loc = _location(project)
    where = f" in {loc}" if loc != NOT_GIVEN else ""
    mix = _mix_text(model, project)
    cm = _construction_months(model, inp)
    p1 = (f"{title} is a {SEGMENT_NAMES.get(seg, 'real estate project').lower()}{where}"
          + (f", comprising {mix}" if mix else "") + "."
          + (f" Construction is planned over {cm} months, and the model follows the project "
             "month by month for 60 months." if cm else ""))
    rows = cost_and_means(model, project)
    total = next((v for lbl, v, _ in rows if lbl == "Total cost of the project"), None)
    means = []
    in_means = False
    for lbl, v, is_total in rows:
        if lbl == "MEANS OF FINANCE":
            in_means = True
            continue
        if in_means and not is_total and _is_num(v):
            means.append(f"{lbl.lower()} {money_words(v)}")
    p2 = (f"The total cost of the project is {money_words(total)}, funded by "
          + "; ".join(means) + ".") if _is_num(total) and means else ""
    if seg == "residential":
        p3 = (f"Over the five years the model projects sales of {money_words(k.get('total_revenue'))} "
              f"and a net profit of {money_words(k.get('net_profit'))}, a net margin of "
              f"{_pct(k.get('profit_margin'))}, with a project IRR of {_pct(k.get('project_irr'))}.")
    elif seg == "commercial":
        p3 = (f"Once let, the building is expected to earn a stabilised net operating income of "
              f"{money_words(k.get('stabilised_noi'))} a year, a yield of "
              f"{_pct(k.get('yield_on_cost'))} on its cost. Average DSCR over the operating years "
              f"is {_x(k.get('avg_dscr'))} and the equity IRR {_pct(k.get('equity_irr'))}.")
    else:
        p3 = (f"Over the five years the model projects flat sales of "
              f"{money_words(k.get('sales_booked'))}, commercial rent of "
              f"{money_words(k.get('rental_income'))} and a net profit of "
              f"{money_words(k.get('net_profit'))}, with a project IRR of "
              f"{_pct(k.get('project_irr'))}.")
    tier, why = _verdict(model)
    p4 = (f"Bank verdict: {tier} — {why.strip().rstrip('.')}." if why else
          f"Bank verdict: {tier}.") if tier else ""
    return [p for p in (p1, p2, p3, p4) if p]


def _about_project(doc, project: dict, model: dict, numbering):
    seg, inp, k = segment(model), _inputs(model, project), _k(model)
    ans = _answers(project)
    kind = SEGMENT_NAMES.get(seg)
    if ans.get("project_type"):
        kind = f"{kind} — {ans['project_type']}"
    cm = _construction_months(model, inp)
    start = inp.get("start_date")
    facts = [
        ("Name of the project", project.get("title") or ans.get("project_name")),
        ("Developer / promoter", project.get("promoter_name") or ans.get("promoter_name")),
        ("Promoter's experience", project.get("promoter_experience")),
        ("Type of project", kind),
        ("Location", _location(project)),
        ("What is being built", _mix_text(model, project)),
        ("Construction period", f"{cm} months" if cm else None),
        ("Model period", "60 months" + (f" from {start:%B %Y}" if hasattr(start, "strftime")
                                        else "")),
        ("Banker", project.get("bank_name") or ans.get("bank_name")),
    ]
    rows = [[a, str(b).strip() if b and str(b).strip() else NOT_GIVEN] for a, b in facts]
    wb._heading(doc, "About the Developer and the Project", numbering,
                sub="The promoter, the site, what is being built and how it is funded")
    desc = str(project.get("project_description") or "").strip()
    _para(doc, desc if desc else
          f"The particulars below are taken from the promoter's own answers. A written "
          f"description of the project was not provided by the promoter; where any other "
          f"detail was not given, the table says so.")
    _table(doc, ["Particulars", "Details"], rows, caption="Project Particulars")
    missing = [a for a, b in rows if b == NOT_GIVEN]
    _section_note(doc, "particulars", [("Not provided", "the promoter has not given: "
                                        + ", ".join(m.lower() for m in missing) + ".")]
                  if missing else None)
    _cost_means_table(doc, model, project)
    cm = cost_and_means(model, project)
    total = next((v for lbl, v, _ in cm if lbl == "Total cost of the project"), None)
    loan = next((v for lbl, v, _ in cm if lbl == "Bank loan"), None)
    own = next((v for lbl, v, _ in cm if lbl.startswith("Own money")), None)
    extra = []
    if _is_num(total) and total:
        if _is_num(loan):
            extra.append(("In this project", f"the bank loan is {wb._pct(loan / total)} of the "
                          f"cost and the promoter's own money "
                          f"{wb._pct((own or 0) / total)}."))
    _section_note(doc, "cost_means", extra)
    _para(doc, "Shares are of the total cost of the project. " + (
        "Interest during construction is part of the cost and is funded by the loan and own "
        "money together." if seg == "commercial" else
        "Buyers' payments that fund construction are shown as a source of finance because, "
        "in a project built to sell, they pay for part of the work before it is complete."),
        size=9, italic=True)
    try:
        from services.cover_art import cover_art
        img = cover_art(project.get("industry"), None)      # stock / drawn image, never AI
        if img:
            wb._add_image(doc, img, wb.INSERT_WIDTH_IN)
            wb._figure_caption(doc, "Illustrative image — not a photograph of the project site")
    except Exception:
        logger.debug("real estate word: no project image", exc_info=True)


def _ratio_rows(model: dict) -> list:
    seg, by, s = segment(model), _tables_by_key(model), model.get("financial_summary") or {}
    ratios = s.get("ratios") or {}
    series = s.get("series") or {}
    rows = []

    def div(a, b):
        return [x / y if _is_num(x) and _is_num(y) and y else None
                for x, y in zip(a or [None] * 5, b or [None] * 5)]

    if seg == "residential":
        pnl, bs = by.get("re_pnl"), by.get("re_balance_sheet")
        rows.append(("EBITDA margin", ratios.get("EBITDA Margin")))
        rows.append(("Net profit margin", ratios.get("Net Profit Margin")))
        ebitda, interest = _row(pnl, "EBITDA"), _row(pnl, "Interest")
        rows.append(("Interest cover (EBITDA / interest) (x)",
                     div(ebitda, [abs(v) if _is_num(v) else None for v in (interest or [])])))
        eq = [(_is_num(a) and a or 0) + (_is_num(b) and b or 0)
              for a, b in zip(_row(bs, "Equity") or [None] * 5,
                              _row(bs, "Retained earnings") or [None] * 5)]
        rows.append(("Debt to equity at year end (x)", div(_row(bs, "Loan outstanding"), eq)))
    elif seg == "commercial":
        t, bs = by.get("co_loan_dscr"), by.get("co_balance_sheet")
        rows.append(("DSCR (x)", ratios.get("DSCR")))
        rows.append(("Interest cover (x)", _row(t, "Interest cover")))
        rows.append(("NOI margin", ratios.get("NOI Margin")))
        rows.append(("Net profit margin", div(series.get("Profit After Tax"),
                                              series.get("Revenue"))))
        rows.append(("Debt to equity at year end (x)", div(_row(bs, "Loan outstanding"),
                                                           _row(bs, "Total equity"))))
    else:
        t, bs = by.get("mx_bank"), by.get("mx_balance_sheet")
        rows.append(("DSCR (x)", _row(t, "DSCR")))
        rows.append(("Interest cover (x)", _row(t, "Interest cover")))
        rows.append(("EBITDA margin", ratios.get("EBITDA Margin")))
        rows.append(("Net profit margin", div(series.get("Profit After Tax"),
                                              series.get("Revenue"))))
        rows.append(("Debt to equity at year end (x)", div(_row(bs, "Bank loan"),
                                                           _row(bs, "Total equity"))))
    return [(lbl, list(v)[:5]) for lbl, v in rows if v and any(_is_num(x) for x in v)]


def _financial_summary(doc, model, numbering):
    s = model.get("financial_summary") or {}
    series = [(n, list(v)[:5]) for n, v in (s.get("series") or {}).items()
              if v and any(_is_num(x) for x in v)]
    if not series:
        return
    wb._heading(doc, "Financial Summary", numbering,
                sub="Five-year projection — figures taken directly from the Excel model")
    rev = dict(series).get("Revenue")
    pat = dict(series).get("Profit After Tax")
    lead = "This table gathers the headline lines of the five-year projection."
    if rev and pat:
        lead += (f" Revenue over the five years totals {money_words(_total(rev))} and profit "
                 f"after tax {money_words(_total(pat))}.")
    _para(doc, lead + " Year-wise detail follows in the statements below.")
    t = {"key": "summary", "rows": [(n, v, False) for n, v in series]}
    _stmt_table(doc, t, "Projected Financial Performance (₹)", totals=False)
    _explain(doc, t)


def _key_ratios(doc, model, numbering):
    rows = _ratio_rows(model)
    if not rows:
        return
    wb._heading(doc, "Key Financial Ratios", numbering,
                sub="Cover, margins and gearing, computed from the statements")
    _para(doc, "These ratios are worked out from the year-wise statements in this report. "
               "Cover ratios show how comfortably the project meets its loan; margins show how "
               "much of each rupee of revenue is left as profit; gearing shows how much of the "
               "project the bank is financing.")
    t = {"key": "ratios", "rows": [(n, v, False) for n, v in rows]}
    _stmt_table(doc, t, "Viability and Coverage Ratios", totals=False)
    _explain(doc, t)


def _revenue_mix_section(doc, model, project, numbering):
    units, spaces = revenue_mix(model, project)
    if not units and not spaces:
        return
    title = ("Revenue by Unit Type" if not spaces else
             "Revenue by Space Type" if not units else "Revenue by Unit and Space Type")
    wb._heading(doc, title, numbering, sub="Where the revenue comes from, type by type")
    if units:
        tot = sum(u[4] for u in units)
        _para(doc, "Flat sales value at the base selling price, before the yearly price "
                   f"escalation the model applies. At base prices the flats are worth "
                   f"{money_words(tot)}.")
        _table(doc, ["Unit type", "Units", "Size (sq ft)", "Base price (₹/sq ft)",
                     "Sales value", "Share"],
               [[n, f"{c:,.0f}", f"{s:,.0f}", f"{p:,.0f}", wb._inr(v), wb._pct(v / tot)]
                for n, c, s, p, v in units], caption="Flat Sales Value by Unit Type (₹)")
        big = max(units, key=lambda u: u[4])
        _section_note(doc, "units", [
            ("Largest type", f"{big[0]} brings in {wb._pct(big[4] / tot)} of the flat sales "
             f"value ({wb._inr(big[4])})."),
            ("Total flats", f"{sum(u[1] for u in units):,.0f} flats with "
             f"{sum(u[1] * u[2] for u in units):,.0f} sq ft of saleable area.")])
    if spaces:
        tot = sum(s[4] for s in spaces)
        _para(doc, "Annual rent of each space type once it is let at its expected occupancy, "
                   f"at the first year's rent rate. Together it comes to {money_words(tot)} a "
                   "year.")
        _table(doc, ["Space type", "Leasable area (sq ft)", "Rent (₹/sq ft/month)",
                     "Occupancy", "Annual rent when let", "Share"],
               [[n, f"{a:,.0f}", f"{r:,.0f}", wb._pct(o) if _is_num(o) else "—", wb._inr(v),
                 wb._pct(v / tot)] for n, a, r, o, v in spaces],
               caption="Annual Rent by Space Type (₹)")
        big = max(spaces, key=lambda s: s[4])
        _section_note(doc, "spaces", [
            ("Largest type", f"{big[0]} brings in {wb._pct(big[4] / tot)} of the rent "
             f"({wb._inr(big[4])} a year when let)."),
            ("Total space", f"{sum(s[1] for s in spaces):,.0f} sq ft of leasable space.")])


def _loan_rows_residential(model: dict) -> list:
    c = _re(model).get("cover") or {}

    def m(v):
        return wb._inr(v) if _is_num(v) else None

    rows = [("Bank loan", m(c.get("loan_amount"))),
            ("Loan drawn in month", c.get("drawdown_month")),
            ("Loan repaid in month", c.get("repayment_month")),
            ("Cash in hand just before repayment", m(c.get("cash_before_repayment"))),
            ("Repayment cover (cash before repayment / repayment)",
             wb._ratio(c["repayment_cover"]) if c.get("repayment_cover") is not None else None),
            ("Interest cover (EBITDA / interest)",
             wb._ratio(c["interest_cover"]) if c.get("interest_cover") is not None else None),
            ("Loan as a share of development cost",
             wb._pct(c["loan_to_cost"]) if c.get("loan_to_cost") is not None else None),
            ("Total interest paid", m(c.get("total_interest"))),
            ("Loan outstanding at month 60", m(c.get("closing_loan")))]
    return [[a, str(b)] for a, b in rows if b not in (None, "—")]


def _covenant_rows(model: dict) -> list:
    out = []
    for t in _re(model).get("covenants") or []:
        name = str(t.get("test") or "")
        a, r = t.get("actual"), t.get("required")
        nums = _is_num(a) and _is_num(r)
        # 1.198 against 1.20 prints "1.20 / 1.20 FAIL" at two decimals; show three then.
        places = 3 if nums and f"{a:.2f}" == f"{r:.2f}" and a != r else 2

        def show(x):
            if not _is_num(x):
                return str(x if x not in (None, "") else "—")
            low = name.lower()
            if "loan-to-cost" in low:
                return wb._pct(x)
            if "dscr" in low or "cover" in low or "debt : equity" in low:
                return f"{x:.{places}f}×"
            return wb._inr(x)
        out.append([name, show(a), show(r), str(t.get("result") or "—")])
    return out


def _cover_section(doc, model: dict, numbering):
    """Section 15: loan cover (Residential) / debt service coverage (Commercial, mixed)."""
    seg, by = segment(model), _tables_by_key(model)
    title = "Loan Cover and Repayment" if seg == "residential" else "Debt Service Coverage"
    wb._heading(doc, title, numbering,
                sub="Whether the project can carry and repay the loan, from the model's own figures")
    tier, why = _verdict(model)
    if tier:
        _para(doc, f"Verdict: {tier}. {_sentence(why)}", bold=True)
    note = _re(model).get("note")
    if note:
        _para(doc, str(note))
    if seg == "residential":
        rows = _loan_rows_residential(model)
        if rows:
            _table(doc, ["Measure", "Value"], rows, caption="Loan Cover")
            _section_note(doc, "loan_cover")
        pv = _re(model).get("project_verdict")
        if isinstance(pv, (list, tuple)) and pv:
            _para(doc, f"Project verdict (profit and returns, before the lender's view): "
                       f"{pv[0]}. {_sentence(pv[1] if len(pv) > 1 else '')}")
        _bullets(doc, [("How the loan works in this model", "the whole loan is drawn in one "
                        "month and repaid in one month from the project's cash, so there is no "
                        "yearly instalment and no yearly DSCR; repayment cover is the test."),
                       ("Bars used", "STRONG needs repayment cover of at least 1.5x, interest "
                        "cover of at least 3x and a loan of no more than 60% of cost; "
                        "ACCEPTABLE needs 1.2x, 2x and 70%.")])
    elif seg == "commercial":
        if by.get("co_loan_dscr"):
            _statement_section(doc, by["co_loan_dscr"], None, level=2)
        _bullets(doc, [("Bars used", "STRONG needs an average DSCR of at least 1.50x and a "
                        "weakest year of at least 1.25x; BANKABLE needs 1.20x and 1.00x.")])
    else:
        rows = _covenant_rows(model)
        if rows:
            _table(doc, ["Test", "Actual", "Required", "Result"], rows, caption="Lending Tests")
            failed = [r[0] for r in rows if r[3] == "FAIL"]
            _section_note(doc, "lending_tests", [("In this project", (
                f"{len(failed)} test(s) fail: " + "; ".join(failed) + ".") if failed else
                "every applicable test is met.")])
        if by.get("mx_bank"):
            _statement_section(doc, by["mx_bank"], None, level=2)
    notes = _re(model).get("notes") or []
    if notes:
        wb._heading(doc, "Points the lender should note", level=2)
        _bullets(doc, notes)


def _checks_section(doc, model: dict, numbering):
    checks = model.get("consistency_checks") or []
    if not checks:
        return
    wb._heading(doc, "Model Integrity Checks", numbering,
                sub="The workbook's own arithmetic checks, recalculated for this project")
    def status(c):
        v = str(c.get("value") or "").strip().upper()
        if v in ("PASS", "FAIL", "REVIEW", "NA", "INFO", "WARN"):
            return v
        return "PASS" if c.get("ok") else "FAIL"
    vals = [status(c) for c in checks]
    n_pass = sum(v == "PASS" for v in vals)
    others = [v for v in vals if v not in ("PASS", "NA", "INFO")]
    _para(doc, f"The workbook runs {len(checks)} checks on its own arithmetic. {n_pass} pass"
               + (f"; {len(others)} need attention ({', '.join(sorted(set(others)))})."
                  if others else "; none fails.")
               + " A FAIL would mean the figures do not tie out and must be corrected before "
                 "the report is relied on.")
    _table(doc, ["Check", "Result"], [[str(c.get("name") or ""), v] for c, v in zip(checks, vals)],
           caption="Integrity Checks")
    _section_note(doc, "checks")
    _bullets(doc, [("PASS", "the figures tie out."),
                   ("REVIEW", "not an error, but a point a reader should look at."),
                   ("FAIL", "the figures do not tie out and must be corrected."),
                   ("NA / INFO", "not applicable to this project, or for information.")])


def _assumptions(doc, model, numbering):
    rows = model.get("key_assumptions")
    if not rows:
        return
    wb._assumptions_table(doc, rows, numbering)
    _section_note(doc, "assumptions")
    n = len(_re(model).get("assumed") or [])
    if n:
        _para(doc, f"{n} figure(s) were not given by the promoter and were taken from a stated "
                   "default; each is marked \"assumed\" above, with where the default comes "
                   "from.", size=9.5, italic=True)


def _conclusion(doc, model, project, numbering):
    tier, why = _verdict(model)
    wb._heading(doc, "Conclusion", numbering, sub="What the figures support")
    t = doc.add_table(rows=1, cols=1)
    wb._borders(t, hex_color=wb.INDIGO_HEX, size=10)
    cell = t.cell(0, 0)
    wb._shade(cell, wb.LAVENDER_SOFT)
    wb._cell_text(cell, f"Bank verdict: {tier}" if tier else "Bank verdict: not available",
                  bold=True, size=12, color=wb.INDIGO_DEEP)
    paras = _brief(model, project)[1:3]
    if why:
        paras.append(_sentence(why))
    if tier and TIER_MEANING.get(tier):
        paras.append(TIER_MEANING[tier])
    paras.append("Every figure in this conclusion is taken from the recalculated 60-month "
                 "model and ties to the statements in this report.")
    for text in paras:
        p = cell.add_paragraph()
        r = p.add_run(text)
        r.font.size = Pt(10)
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    doc.add_paragraph()


def _charts(doc, model, project, numbering):
    from services import real_estate_charts as ch
    seg, by, s = segment(model), _tables_by_key(model), model.get("financial_summary") or {}
    series = s.get("series") or {}
    rev, pat = series.get("Revenue"), series.get("Profit After Tax")
    items = []
    img = ch.revenue_profit(rev, pat)
    if img:
        items.append((img, "Revenue and profit after tax by year",
                      "Revenue (bars) and profit after tax (line) for each year.",
                      f"Revenue peaks in Year "
                      f"{max(range(5), key=lambda i: (rev or [0] * 5)[i] or 0) + 1}; five-year "
                      f"profit after tax is {wb._inr(_total(pat))}."))
    if seg == "residential":
        coll = _row(by.get("re_sales"), "Total collections")
        spend = _row(by.get("re_cost"), "Total development cost")
        img = ch.two_series(coll, spend, "Collected from buyers", "Development spend",
                            "Buyers' payments against development spend")
        if img:
            items.append((img, "Buyers' payments against development spend",
                          "Cash collected from buyers and money spent on the project, by year.",
                          f"Collections total {wb._inr(_total(coll))} against spend of "
                          f"{wb._inr(_total(spend))}."))
    else:
        dscr = _row(by.get("co_loan_dscr" if seg == "commercial" else "mx_bank"), "DSCR")
        img = ch.cover_by_year(dscr, 1.2, "Debt Service Coverage (DSCR)", "1.20 required")
        if img:
            known = [(i + 1, v) for i, v in enumerate(dscr or []) if _is_num(v)]
            low = min(known, key=lambda iv: iv[1]) if known else None
            items.append((img, "Debt service coverage by year",
                          "DSCR in each repayment year against the 1.20x bar (red bars fall "
                          "short).",
                          f"Weakest year: Year {low[0]} at {low[1]:.2f}x." if low else "n/a"))
    loan_t = {"residential": ("re_loan", "Closing loan", "Closing cash"),
              "commercial": ("co_balance_sheet", "Loan outstanding", "Cash"),
              "mixed": ("mx_balance_sheet", "Bank loan", "Cash")}[seg]
    loan, cash = _row(by.get(loan_t[0]), loan_t[1]), _row(by.get(loan_t[0]), loan_t[2])
    img = ch.two_series(loan, cash, "Loan outstanding", "Cash balance",
                        "Loan outstanding against cash in hand (year end)")
    if img:
        items.append((img, "Loan outstanding against cash in hand",
                      "The loan still owed and the project's cash at each year end.",
                      f"At the end of Year 5 the loan is {wb._inr(_last(loan))} and cash "
                      f"{wb._inr(_last(cash))}."))
    rows = cost_and_means(model, project)
    means, inside = [], False
    for lbl, v, is_total in rows:
        if lbl == "MEANS OF FINANCE":
            inside = True
            continue
        if inside and not is_total:
            means.append((lbl, v))
    img = ch.sources_donut(means)
    if img:
        big = max(means, key=lambda lv: lv[1] or 0)
        items.append((img, "Sources of funds",
                      "How the cost of the project is met.",
                      f"The largest source is {big[0].lower()} ({wb._inr(big[1])})."))
    if not items:
        return
    wb._heading(doc, "Graphs & Charts", numbering,
                sub="Visual summary of the projections set out in the statements above",
                new_page=True)
    for i, (png, caption, _, _) in enumerate(items):
        if i and i % 2 == 0:
            doc.add_page_break()
        wb._figure_caption(doc, caption)
        holder = doc.add_table(rows=1, cols=1)
        holder.alignment = WD_TABLE_ALIGNMENT.CENTER
        wb._no_borders(holder)
        c = holder.cell(0, 0)
        c.text = ""
        import io as _io
        from docx.shared import Inches
        c.paragraphs[0].add_run().add_picture(_io.BytesIO(png), width=Inches(5.9))
        c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        doc.add_paragraph()
    wb._heading(doc, "What the charts show", level=2)
    _table(doc, ["Chart", "What it shows", "Reading"],
           [[cap, what, reading] for _, cap, what, reading in items])
    _section_note(doc, "charts")


def _limitations_section(doc, model: dict, numbering):
    seg = segment(model)
    lim = list(_re(model).get("limitations") or [])
    wb._heading(doc, "Basis, Limitations and Notes", numbering,
                sub="What the model assumes and where its figures need care")
    _para(doc, "These are the stated simplifications of the 60-month model this project was "
               "run on. Each one is a property of the model itself, so a reader can judge how "
               "it affects the figures.")
    items = []
    for i, text in enumerate(lim):
        if seg == "residential" and i < len(_RESIDENTIAL_LEADS):
            items.append((_RESIDENTIAL_LEADS[i], text))
        else:
            items.append(text)
    items.append(("Month-by-month detail", "the 60-month projection behind every figure in "
                  "this report is in the accompanying Excel workbook."))
    _bullets(doc, items)


def _closing(doc):
    note = doc.add_paragraph()
    nr = note.add_run("The month-by-month (60-month) projections behind every figure in this "
                      "report are provided in the accompanying Excel workbook. All figures "
                      "in this report are drawn from that model.")
    nr.italic = True
    nr.font.size = Pt(8.5)
    nr.font.color.rgb = wb.GREY
    stmt = doc.add_paragraph()
    stmt.paragraph_format.space_before = Pt(10)
    wb._bottom_rule(stmt)
    sr = stmt.add_run(
        "This report is not generated wholly by artificial intelligence. Every figure is "
        "computed by a structured 60-month real estate financial model from the promoter's "
        "own inputs and is reproduced here directly from that workbook; the model's own "
        "integrity checks are shown in this report.")
    sr.bold = True
    sr.font.size = Pt(9)
    sr.font.color.rgb = wb.INK
    stmt.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    upd = OxmlElement("w:updateFields")
    upd.set(qn("w:val"), "true")
    doc.settings.element.append(upd)


# Year-wise statements, in the order of the brief (9-14 and 16), per segment. The loan
# cover / DSCR table goes in section 15 (_cover_section).
ORDER = {
    "residential": ["re_sales", "re_cost", "re_loan", "re_pnl", "re_cash_flow",
                    "re_balance_sheet"],
    "commercial": ["co_revenue", "co_development", "co_pnl", "co_cash_flow",
                   "co_balance_sheet"],
    "mixed": ["mx_sales", "mx_loan", "mx_pnl", "mx_cash_flow", "mx_balance_sheet"],
}
IN_COVER = {"co_loan_dscr", "mx_bank"}


def _statements(doc, model: dict, numbering):
    by = _tables_by_key(model)
    keys = ORDER.get(segment(model), [])
    extra = [k for k in by if k not in keys and k not in IN_COVER and k != "re_scenario"
             and not k.endswith("monthly_cash")]
    for k in keys + extra:
        if by.get(k):
            _statement_section(doc, by[k], numbering)


def _scenario(doc, model, numbering):
    sc = _tables_by_key(model).get("re_scenario")
    if not sc:
        return
    wb._heading(doc, sc.get("title") or "Scenario Analysis", numbering,
                sub=sc.get("subtitle") or "Base case against an upside and a downside")
    rows = {str(lbl): vals for lbl, vals, h in sc.get("rows") or [] if not h}
    prof = rows.get("Operating profit (pre-tax, pre-interest)") or []
    margin = rows.get("Profit margin") or []
    _para(doc, "This table shows how the project's operating profit moves if selling prices "
               "and development costs come in better or worse than planned."
               + (f" Operating profit is {wb._inr(prof[0])} in the base case, "
                  f"{wb._inr(prof[1])} in the upside and {wb._inr(prof[2])} in the downside."
                  if len(prof) >= 3 and all(_is_num(x) for x in prof[:3]) else ""))
    _stmt_table(doc, sc, "Scenario Analysis (₹)")
    from services.real_estate_word_notes import TABLE_NOTES
    _para(doc, TABLE_NOTES["re_scenario"])
    if len(margin) >= 3 and all(_is_num(x) for x in margin[:3]):
        _bullets(doc, [("Margin in each case", f"base {wb._pct(margin[0])}, upside "
                        f"{wb._pct(margin[1])}, downside {wb._pct(margin[2])}."),
                       ("What it means for the lender", "a downside that still shows a profit "
                        "means the loan is protected even if prices or costs move against the "
                        "plan.")])


# ── composition ───────────────────────────────────────────────────────────────
AI_NOTE = ("Written with AI from the promoter's answers and the model's own figures only — "
           "no outside market data is used. Points marked “to be verified” must be checked "
           "before this report is relied on.")


def _ai_note(doc):
    _para(doc, AI_NOTE, size=9, italic=True)


def _ai_section(doc, model: dict, key: str, title: str, numbering, sub: str):
    """A Part B section (services/real_estate_ai.py); left out when it was not written."""
    text = str((model.get("re_ai") or {}).get(key) or "").strip()
    if not text:
        return
    wb._heading(doc, title, numbering, sub=sub)
    _ai_note(doc)
    wb._render_markdownish(doc, text)


def _swot_section(doc, model: dict, numbering):
    swot = (model.get("re_ai") or {}).get("swot") or {}
    if not all(swot.get(k) for k in ("strengths", "weaknesses", "opportunities", "threats")):
        return
    wb._heading(doc, "SWOT Analysis", numbering,
                sub="Strengths, weaknesses, opportunities and threats")
    _ai_note(doc)
    cell = lambda k: "\n".join(f"• {p}" for p in swot[k])
    _table(doc, ["Strengths", "Weaknesses"], [[cell("strengths"), cell("weaknesses")]],
           caption="SWOT — Strengths and Weaknesses")
    _table(doc, ["Opportunities", "Threats"], [[cell("opportunities"), cell("threats")]],
           caption="SWOT — Opportunities and Threats")
    _section_note(doc, "swot")


def _new_doc(project: dict):
    doc = Document()
    wb._set_base_font(doc)
    wb._page_footer(doc, title=str(project.get("title") or "Project Report"),
                    logo=(project.get("branding") or {}).get("logo"))
    wb._set_inserts(doc, project.get("section_inserts"))
    loc = _location(project)
    wb._cover(doc, {"label": COVER_LABEL},
              dict(project, location=loc) if loc != NOT_GIVEN else project)
    return doc


def _compose_long(model: dict, project: dict, toc=None, skip_toc=False, figures=None,
                  tables=None):
    doc = _new_doc(project)
    if not skip_toc:
        wb._toc_pages(doc, toc, figures, tables)
    num = wb._Numbering()
    narrative = model.get("narrative") or {}

    # 1. Executive summary
    wb._heading(doc, "Executive Summary", num, new_page=True,
                sub="The project, the loan and the verdict in brief")
    es = str(narrative.get("Executive Summary") or "").strip()
    if es:
        wb._render_markdownish(doc, es)
    else:
        for p in _brief(model, project):
            _para(doc, p)
    _kpi_strip(doc, model)
    wb._heading(doc, "Bank Verdict and Headline Figures", level=2)
    _verdict_box(doc, model)
    rows = [[str(k.get("label", "")), str(k.get("value", ""))]
            for k in (model.get("kpis") or [])[:8] if k.get("label")]
    if rows:
        _table(doc, ["Indicator", "Value"], rows, caption="Headline Figures")
        _section_note(doc, "headline")

    # 2-3. The project and how it earns
    _about_project(doc, project, model, num)
    bm = str(narrative.get("Business Model") or "").strip()
    if bm:
        wb._heading(doc, "Business Model", num,
                    sub="How the project earns, what it costs and how the money comes back")
        wb._render_markdownish(doc, bm)

    # Part B: market and feasibility, written from the project's own data only
    _ai_section(doc, model, "market", "Market and Demand", num,
                "What the project offers, to whom, and what must be checked locally")
    _ai_section(doc, model, "feasibility", "Feasibility Assessment", num,
                "Technical, financial, market and legal view, from the project's own data")

    # 6-8. Summary, ratios, revenue mix
    _financial_summary(doc, model, num)
    _key_ratios(doc, model, num)
    _revenue_mix_section(doc, model, project, num)

    # 9-14 statements, 15 cover, 16 scenario, 17 checks, 18 assumptions
    _statements(doc, model, num)
    _cover_section(doc, model, num)
    _scenario(doc, model, num)
    _checks_section(doc, model, num)
    _assumptions(doc, model, num)

    # 20 conclusion, 21 charts, 22 limitations, 23 references
    _swot_section(doc, model, num)
    _conclusion(doc, model, project, num)
    _charts(doc, model, project, num)
    _limitations_section(doc, model, num)
    wb._references(doc, model.get("references"), num)
    wb._flush_inserts(doc)
    _closing(doc)
    return doc


def measure_pages(docx_bytes, headings, captions=()):
    """([page per heading], [page per caption]) from a real render, or all None.

    The same method as word_builder._measure_pages (render, skip the front matter, search
    in document order), with one correction: a heading split across a page break is caught
    by joining page i with page i+1, but ONLY when the heading is not wholly on page i+1 --
    otherwise every heading that opens a new page is reported one page early."""
    blank = ([None] * len(headings), [None] * len(captions))
    try:
        from services.recalc_service import libreoffice_available
        if not libreoffice_available():
            return blank
        import fitz
        pdf = wb._docx_to_pdf(docx_bytes)
        if not pdf:
            return blank
        with fitz.open(stream=pdf, filetype="pdf") as d:
            texts = [d[i].get_text() for i in range(d.page_count)]
        probes = [t[:60] for _, t, _ in headings] + [t[:60] for _, t, _ in captions]
        density = [sum(1 for pr in probes if pr and pr in body) for body in texts]
        body_max = max((n for n in density if n < 12), default=0)
        cutoff = max(12, body_max + 4)
        front = {i for i, n in enumerate(density)
                 if n >= cutoff or any(t in texts[i] for t in wb._FRONT_MATTER)}

        def locate(items):
            found, start = [], 0
            for text in items:
                probe = text[:60]
                page = None
                for i in range(start, len(texts)):
                    if i in front or not probe:
                        continue
                    body = texts[i]
                    nxt = texts[i + 1] if i + 1 < len(texts) and (i + 1) not in front else ""
                    if probe in body or (probe in body + nxt and probe not in nxt):
                        page, start = i + 1, i
                        break
                if page is None and probe:
                    logger.warning("real estate contents: no page found for %r", text)
                found.append(page)
            return found

        return (locate([t for _, t, _ in headings]), locate([t for _, t, _ in captions]))
    except Exception:
        logger.warning("real estate contents: could not measure page numbers", exc_info=True)
        return blank


def build_long(model: dict, project: dict) -> bytes:
    """The full report, with front matter that carries real page numbers (the same
    three-pass method as word_builder.build_word)."""
    first = _compose_long(model, project, skip_toc=True)
    headings = wb._heading_list(first)
    captions = wb._caption_list(first)
    seq, labels = {}, []
    for kind, title, _ in captions:
        seq[kind] = seq.get(kind, 0) + 1
        labels.append(f"{kind} {seq[kind]}: {title}")

    def cap_rows(pages):
        out = {"Figure": [], "Table": []}
        for i, (kind, _, anchor) in enumerate(captions):
            out[kind].append((1, labels[i], pages[i], anchor))
        return out["Figure"], out["Table"]

    def toc_rows(pages):
        return [(lvl, text, pages[i], anchor) for i, (lvl, text, anchor) in enumerate(headings)]

    fig, tab = cap_rows([None] * len(captions))
    draft = wb._docx_bytes(_compose_long(model, project, toc=toc_rows([None] * len(headings)),
                                         figures=fig, tables=tab))
    head_pages, cap_pages = measure_pages(draft, headings, captions)
    fig, tab = cap_rows(cap_pages)
    # A row whose page could not be measured must not keep its link: Word shows an EMPTY
    # internal link as the bookmark's own name ("_Toc00001") instead of a page number.
    final = [(lvl, text, page, anchor if page is not None else None)
             for lvl, text, page, anchor in toc_rows(head_pages)]
    if any(p is None for p in head_pages):
        logger.warning("real estate word: %d of %d contents entries have no page number "
                       "(page measuring needs LibreOffice)",
                       sum(p is None for p in head_pages), len(head_pages))
    return wb._docx_bytes(_compose_long(model, project, toc=final, figures=fig, tables=tab))


def build_short(model: dict, project: dict) -> bytes:
    """The overview: verdict, project, loan, year-wise summary and points to note."""
    doc = _new_doc(project)
    num = wb._Numbering()
    wb._heading(doc, "The Verdict", num, new_page=True,
                sub="Can this project carry its bank loan?")
    for p in _brief(model, project)[:3]:
        _para(doc, p)
    _kpi_strip(doc, model)
    _verdict_box(doc, model)

    wb._heading(doc, "The Project and its Funding", num,
                sub="What is being built and how it is paid for")
    _cost_means_table(doc, model, project)

    seg, by = segment(model), _tables_by_key(model)
    wb._heading(doc, "The Loan", num, sub="Loan cover from the model's own figures")
    if seg == "residential":
        rows = _loan_rows_residential(model)
        if rows:
            _table(doc, ["Measure", "Value"], rows, caption="Loan Cover")
    elif seg == "mixed":
        rows = _covenant_rows(model)
        if rows:
            _table(doc, ["Test", "Actual", "Required", "Result"], rows, caption="Lending Tests")
    loan_key = {"residential": "re_loan", "commercial": "co_loan_dscr",
                "mixed": "mx_bank"}.get(seg)
    if by.get(loan_key):
        _statement_section(doc, by[loan_key], None, level=2)

    _financial_summary(doc, model, num)

    notes = list(_re(model).get("notes") or [])
    lim = list(_re(model).get("limitations") or [])[:4]
    wb._heading(doc, "Points to Note", num, sub="What a reader should keep in mind")
    _bullets(doc, notes + lim + [("Full detail", "the full report and the 60-month Excel "
                                  "workbook carry the detailed statements and every "
                                  "assumption.")])
    wb._flush_inserts(doc)
    _closing(doc)
    return wb._docx_bytes(doc)


def build(model: dict, project: dict, short: bool = False) -> bytes:
    return build_short(model, project) if short else build_long(model, project)
