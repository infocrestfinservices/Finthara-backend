"""
real_estate_ai.py

Part B of the Real Estate Word report (Bank Loan -> Real Estate card only): the five
sections a model writes -- Executive Summary, Business Model, Market and Demand,
Feasibility Assessment and SWOT -- under ONE rule agreed with the user (Dec 2026):

    the AI writes ONLY from the project's own data. It names no company, project, person,
    place, scheme or report that the promoter did not give, and quotes no number,
    percentage, price, date or statistic that is not already in the fact sheet. Anything
    that would need outside information is written as a point to check, ending
    "(to be verified)". There is no competitor table -- only a short paragraph.

How the rule is enforced -- twice:
  1. the prompt carries a FACT SHEET built deterministically from the recalculated model
     and the promoter's answers, plus the rules above;
  2. every answer goes through `guard()`, which DROPS any sentence or point that carries a
     number not found in the fact sheet, a proper name not found in it, or a claim of an
     outside source ("according to", "survey", "CAGR", ...). If too much is dropped the
     section is left out altogether -- an empty section is better than an invented one.

Calls: five on the cheap model, made ONCE on the first long Word download and stored on the
model (model["re_ai"] and the narrative), so later downloads make none. A regeneration
builds a fresh model, so the sections are rewritten from the new figures. Together with
the References call made at generation, a Real Estate report costs six calls in all.

Nothing here is used by the Bank Loan CMA report.
"""

from __future__ import annotations

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor

logger = logging.getLogger("real_estate")

SECTIONS = ("exec_summary", "business_model", "market", "feasibility", "swot")
SWOT_KEYS = ("strengths", "weaknesses", "opportunities", "threats")
VERIFY = "(to be verified)"

# A section that lost more than this share of its words to the guard is not shown at all.
_MAX_DROPPED = 0.4


# ── the fact sheet ────────────────────────────────────────────────────────────
def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _rs(v) -> str:
    from services.real_estate_word import money_words
    return money_words(v)


def fact_sheet(model: dict, project: dict) -> str:
    """Every fact the writers may use, as plain lines. Deterministic: built only from the
    recalculated model and the promoter's own answers."""
    from services import real_estate_word as rew
    seg, inp = rew.segment(model), rew._inputs(model, project)
    ans = rew._answers(project)
    given = lambda *keys: next((str(v).strip() for k in keys
                                for v in (project.get(k), ans.get(k))
                                if v and str(v).strip()), None)
    lines = ["PROJECT"]
    facts = [
        ("Name of the project", project.get("title") or ans.get("project_name")),
        ("Type of project", rew.SEGMENT_NAMES.get(seg)),
        ("Location", rew._location(project)),
        ("Developer / promoter", given("promoter_name")),
        ("Promoter's experience", given("promoter_experience")),
        ("Description given by the promoter", given("project_description", "description")),
        ("Target buyers / tenants", given("target_market")),
        ("Banker", given("bank_name")),
        ("What is being built", rew._mix_text(model, project) or None),
    ]
    missing = []
    for label, v in facts:
        if v and str(v).strip() and str(v).strip() != rew.NOT_GIVEN:
            lines.append(f"- {label}: {str(v).strip()[:600]}")
        else:
            missing.append(label.lower())
    cm = inp.get("construction_months")
    if _num(cm):
        lines.append(f"- Construction period: {cm:,.0f} months")
    start = inp.get("start_date")
    if hasattr(start, "strftime"):
        lines.append(f"- Model starts: {start:%B %Y}; the model runs month by month for 60 months")
    for u in inp.get("unit_mix") or []:
        bits = [f"{u.get('units'):,.0f} units" if _num(u.get("units")) else None,
                f"{u.get('size_sqft'):,.0f} sq ft each" if _num(u.get("size_sqft")) else None,
                f"price ₹{u.get('price_per_sqft'):,.0f} per sq ft"
                if _num(u.get("price_per_sqft")) else None]
        lines.append(f"- Flat type {u.get('name')}: " + ", ".join(b for b in bits if b))
    for s in inp.get("space_mix") or []:
        rent = s.get("rent_per_sqft_month", s.get("rent"))
        bits = [f"{s.get('area_sqft'):,.0f} sq ft" if _num(s.get("area_sqft")) else None,
                f"{s.get('share'):.0%} of the leasable area" if _num(s.get("share")) else None,
                f"rent ₹{rent:,.0f} per sq ft a month" if _num(rent) else None,
                f"occupancy {s.get('occupancy'):.1%} once let" if _num(s.get("occupancy"))
                else None]
        lines.append(f"- Commercial space {s.get('name')}: " + ", ".join(b for b in bits if b))
    if seg == "commercial" and _num(inp.get("stabilised_occupancy")):
        lines.append(f"- Occupancy once let: {inp['stabilised_occupancy']:.1%}")
    if _num(inp.get("sales_velocity_per_month")):
        lines.append(f"- Planned sales speed: {inp['sales_velocity_per_month']:,.0f} flats a month")
    if _num(inp.get("leaseup_months")):
        lines.append(f"- Lease-up period: {inp['leaseup_months']:,.0f} months")
    if _num(inp.get("interest_rate")):
        lines.append(f"- Interest rate on the bank loan: {inp['interest_rate']:.2%}")

    lines.append("\nCOST AND FUNDING (₹)")
    for label, v, _ in rew.cost_and_means(model, project):
        if _num(v):
            lines.append(f"- {label}: {_rs(v)}")

    lines.append("\nFIGURES FROM THE RECALCULATED MODEL")
    lines += [f"- {p}" for p in rew._brief(model, project)]
    for k in model.get("kpis") or []:
        if k.get("label") and str(k.get("value") or "").strip():
            lines.append(f"- {k['label']}: {k['value']}")

    tier, why = rew._verdict(model)
    if tier:
        lines.append(f"\nBANK VERDICT (from the model's own lending tests): {tier}"
                     + (f" — {why}" if why else ""))
    notes = [n if isinstance(n, str) else " ".join(map(str, n))
             for n in list(rew._re(model).get("notes") or [])
             + list(rew._re(model).get("limitations") or [])[:5]]
    if notes:
        lines.append("\nPOINTS THE MODEL ITSELF STATES")
        lines += [f"- {n}" for n in notes]
    if missing:
        lines.append("\nNOT PROVIDED BY THE PROMOTER: " + ", ".join(missing))
    return "\n".join(lines)


# ── prompts ───────────────────────────────────────────────────────────────────
_RULES = """RULES — follow every one:
1. Use ONLY the facts in the FACT SHEET. Do not add any name — of a company, builder,
   project, bank, locality, landmark, person, government scheme or report — that is not
   written in the fact sheet.
2. Do not write any number, percentage, price, rent, date, growth rate or statistic that is
   not written in the fact sheet. Copy figures exactly as they are written there.
3. Where a point would need outside information (prices or rents of other projects nearby,
   demand in the area, competing supply, approvals, RERA registration, title of the land,
   the promoter's track record), write it as a point to check and end it with
   "(to be verified)". Never guess the answer.
4. Never say "according to", "studies show", "surveys", "reports suggest" or similar.
5. Plain, simple English for a bank officer. Do not write a heading for the section itself.
   No tables. Do not contradict the bank verdict."""

_PROMPTS = {
    "exec_summary": """You are a senior Chartered Accountant writing the EXECUTIVE SUMMARY of a bank
loan report for a real estate project.

FACT SHEET
{facts}

{rules}

Write 4 to 5 paragraphs of continuous prose (no bullets, no markdown): what the project is
and where; what is being built and for whom; what it costs and how it is funded; what the
model projects; the bank verdict and the reason for it, in the fact sheet's own words; and
the main points the lender should check, ending with "(to be verified)" where outside
information is needed.""",

    "business_model": """You are a senior Chartered Accountant writing the BUSINESS MODEL section of a
bank loan report for a real estate project.

FACT SHEET
{facts}

{rules}

Explain how THIS project earns and pays back the loan: what is sold or let and at what
price or rent (from the fact sheet); when the money comes in; the main costs; how the
bank loan is drawn and repaid; and what the result depends on most. 3 to 4 paragraphs.
You may use "- " bullets for a short list.""",

    "market": """You are a senior Chartered Accountant writing the MARKET AND DEMAND section of a bank
loan report for a real estate project. You have NO market data beyond the fact sheet.

FACT SHEET
{facts}

{rules}

Write:
- 2 short paragraphs on what the project offers (flat types and sizes, prices, or space
  types and rents, from the fact sheet) and who it is meant for, and on what the plan
  assumes about sales speed or occupancy;
- one short paragraph on COMPETITION: explain what a lender should compare the project
  with — similar projects nearby, their prices or rents and how fast they sell or let — as
  points to check. Name no project and no builder. No table;
- then the line "## Points to verify" followed by 4 to 6 "- " bullets, each ending with
  "(to be verified)".""",

    "feasibility": """You are a senior Chartered Accountant writing the FEASIBILITY ASSESSMENT of a bank
loan report for a real estate project.

FACT SHEET
{facts}

{rules}

Use exactly these sub-headings, each as a line starting with "## ", with 1 short paragraph
or 2 to 4 "- " bullets under each:
## Technical feasibility   (what is being built, the construction period and cost)
## Financial feasibility   (cost, funding, profit, returns and loan cover from the fact sheet)
## Market feasibility      (what the plan assumes about sales or leasing; what must be checked)
## Legal and approvals     (land title, building approvals, RERA registration — all "(to be verified)" unless the fact sheet says otherwise)
## Overall view            (2-3 sentences that agree with the bank verdict)""",

    "swot": """You are a senior Chartered Accountant preparing the SWOT ANALYSIS of a bank loan report
for a real estate project.

FACT SHEET
{facts}

{rules}

Return ONLY a JSON object, no other text:
{{"strengths": [...], "weaknesses": [...], "opportunities": [...], "threats": [...]}}
Each list has 3 to 5 short points (one sentence each). Strengths and weaknesses come from
the fact sheet's own figures and verdict. Opportunities and threats are general to a
project of this kind; any that depends on the local market ends with "(to be verified)".""",
}


def prompt(kind: str, facts: str) -> str:
    return _PROMPTS[kind].format(facts=facts, rules=_RULES)


# ── the guard ─────────────────────────────────────────────────────────────────
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_OUTSIDE = re.compile(r"\b(according to|studies|study shows|surveys?|reports? (?:suggest|show|"
                      r"indicate)|research|CAGR|statistics?|data (?:shows?|from)|as per (?:a|the) "
                      r"(?:report|survey|study)|sources?:)", re.I)
# Words that may start with a capital mid-sentence without being an invented name.
_COMMON = set("""
I A The This That These Those It Its Year Years Month Months Bank Banks RERA BHK IRR DSCR
NOI EBITDA GST INR Rs Crore Lakh India Indian SWOT Strengths Weaknesses Opportunities
Threats Technical Financial Market Legal Overall Feasibility Residential Commercial
Mixed Mixed-use Office Retail Retail Space Phase Points Point Verify Verdict Project
Developer Promoter Lender Lenders Excel Word STRONG ACCEPTABLE WEAK BANKABLE SUPPORTABLE
NOT REVIEW REQUIRED FUNDING GAP NO LOAN DEBT AS STRUCTURED WITH ENTERED CMA PAT NPV
Executive Summary Business Model Demand Approvals Occupancy Cost Means Finance Loan
""".split())


def _norm(n: str) -> str:
    n = n.replace(",", "")
    if "." in n:
        n = n.rstrip("0").rstrip(".")
    return n


def _allowed_numbers(facts: str) -> set:
    ok = {_norm(m) for m in _NUMBER.findall(facts)}
    ok |= {str(i) for i in range(1, 6)}          # Year 1 .. Year 5
    ok |= {"60"}                                  # the 60-month model
    return ok


def _allowed_words(facts: str) -> set:
    return set(re.findall(r"[A-Za-z][A-Za-z&\-]*", facts)) | _COMMON


def _units(text: str):
    """(kind, raw) units of text: headings and bullets are one unit each; prose lines are
    split into sentences."""
    for line in str(text or "").split("\n"):
        s = line.strip()
        if not s:
            yield ("blank", "")
        elif s.startswith("#") or s.startswith(("- ", "* ", "• ")):
            yield ("line", s)
        else:
            for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z\"'(])", s):
                yield ("sent", sent)


def _bad_reason(unit: str, nums: set, words: set):
    if _OUTSIDE.search(unit):
        return "outside source"
    for n in _NUMBER.findall(unit):
        if _norm(n) not in nums:
            return f"number {n}"
    body = re.sub(r"^[#\-\*•\s]+", "", unit)
    toks = re.findall(r"[A-Za-z][A-Za-z&\-]*", body)
    for i, w in enumerate(toks[1:], 1):        # the first word of a sentence may be capital
        if w[0].isupper() and w not in words and w.rstrip("s") not in words \
                and not toks[i - 1].endswith(":"):
            return f"name {w}"
    return None


def guard(text: str, facts: str) -> str:
    """The text with every unit that breaks the data-only rule removed; "" when too much
    had to go. Pure function -- no model call."""
    text = re.sub(r"^\s*#+\s*(executive summary|business model|market and demand|"
                  r"feasibility assessment|swot analysis)\s*$", "", str(text or ""),
                  flags=re.I | re.M)
    nums, words = _allowed_numbers(facts), _allowed_words(facts)
    kept, dropped, total = [], 0, 0
    para = []
    for kind, u in _units(text):
        if kind == "blank":
            if para:
                kept.append(" ".join(para))
                para = []
            continue
        n = len(u.split())
        total += n
        why = _bad_reason(u, nums, words) if not u.startswith("#") else None
        if why:
            dropped += n
            logger.info("real estate ai: dropped (%s): %s", why, u[:120])
            continue
        if kind == "line":
            if para:
                kept.append(" ".join(para))
                para = []
            kept.append(u)
        else:
            para.append(u)
    if para:
        kept.append(" ".join(para))
    if not total or dropped / total > _MAX_DROPPED:
        return ""
    # a sub-heading left with nothing under it is removed
    out = []
    for i, line in enumerate(kept):
        nxt = kept[i + 1] if i + 1 < len(kept) else "#"
        if line.startswith("#") and nxt.startswith("#"):
            continue
        out.append(line)
    return "\n".join(out).strip()


def guard_swot(raw: str, facts: str) -> dict:
    """{strengths: [...], ...} with each point guarded; {} if the answer is unusable."""
    m = re.search(r"\{.*\}", str(raw or ""), re.S)
    if not m:
        return {}
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return {}
    nums, words = _allowed_numbers(facts), _allowed_words(facts)
    out = {}
    for k in SWOT_KEYS:
        pts = [str(p).strip() for p in (data.get(k) or []) if str(p).strip()]
        good = [p for p in pts if not _bad_reason(p, nums, words)]
        if not good:
            return {}
        out[k] = good[:5]
    return out


# ── calling the model, once ──────────────────────────────────────────────────
def _ask(text: str) -> str:
    from services.claude_service import invoke_llm
    return invoke_llm(text) or ""


def needed(model: dict) -> list:
    """The sections not written yet (an exception leaves a section unwritten so the next
    download retries it; a guarded-empty answer is stored and NOT retried)."""
    done = model.get("re_ai") or {}
    return [s for s in SECTIONS if s not in done]


def fill(model: dict, project: dict) -> bool:
    """Write the missing sections onto the model. True when anything was stored."""
    todo = needed(model)
    if not todo:
        return False
    facts = fact_sheet(model, project)
    store = model.setdefault("re_ai", {})

    def one(kind):
        raw = _ask(prompt(kind, facts))
        return guard_swot(raw, facts) if kind == "swot" else guard(raw, facts)

    with ThreadPoolExecutor(max_workers=len(todo)) as pool:
        futures = {k: pool.submit(one, k) for k in todo}
    changed = False
    for k, f in futures.items():
        try:
            store[k] = f.result()
            changed = True
        except Exception:
            logger.warning("real estate ai: %s not written (will retry on next download)", k,
                           exc_info=True)
    narrative = model.setdefault("narrative", {})
    if store.get("exec_summary"):
        narrative["Executive Summary"] = store["exec_summary"]
    if store.get("business_model"):
        narrative["Business Model"] = store["business_model"]
    return changed
