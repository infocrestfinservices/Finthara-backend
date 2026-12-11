"""
template_model_service.py

Generates the user's OWN financial model as a set of input-cell values for a
chosen sample template. The sample is a DESIGN BLUEPRINT only — we never keep its
business numbers. The AI reads all the chatbot/questionnaire answers, computes
realistic assumptions for THIS business, and returns one value per input cell.
Those values are written into the template's input cells; the template's own
formulas then recompute every dependent sheet, chart, KPI and ratio.

So the division of labour is:
  - AI  -> the input assumptions/drivers for the user's business
  - the sample's formulas -> every derived statement (P&L, cash flow, IRR, …)

This keeps the model mathematically consistent (the template guarantees it) while
guaranteeing the output represents the user's business, not the sample's.
"""

import json
import logging
import re

from services.claude_service import invoke_llm
from services.financial_model_service import _extract_json
from services.template_introspect import load_schema
from services.template_fill_service import field_key

logger = logging.getLogger("template_model")

# Cap how many input cells we ask the model to fill in one shot (very large
# templates are chunked so the request stays reliable).
_MAX_FIELDS_PER_CALL = 90


def _project_summary(project: dict) -> str:
    """A compact, complete dump of everything we know about the user's business."""
    answers = project.get("purpose_answers") or {}
    # Drop internal control keys from the answers we show the model.
    answers = {k: v for k, v in answers.items() if "!" not in k and not k.startswith("_")}
    brief = str(answers.pop(CLIENT_BRIEF_KEY, "") or "").strip()
    lines = [
        f"Business name: {project.get('title')}",
        f"Industry: {project.get('industry')} / {project.get('sub_industry')}",
        f"Country / currency: {project.get('country')} / {project.get('currency')}",
        f"Location: {project.get('location')}",
        f"Promoter: {project.get('promoter_name')} ({project.get('promoter_experience')})",
        f"Description: {project.get('project_description')}",
        f"Target market: {project.get('target_market')}; customers: {project.get('target_customers')}",
        f"Total project cost: {project.get('project_cost')}",
        f"Own contribution / equity: {project.get('own_contribution')}",
        f"Loan / funding: {project.get('loan_amount')}",
        *([f"Working-capital (cash credit) limit, outside the project cost: "
           f"{project.get('working_capital_facility')}"]
          if project.get("working_capital_facility") else []),
        f"Purpose: {project.get('purpose')}",
    ]
    if answers:
        lines.append("Questionnaire answers: " + json.dumps(answers))
    if brief:
        lines.append("\nTHE CLIENT'S OWN WORDS FROM THE INTAKE CHAT (Q = our question, "
                     "A = the client's answer). Every figure the client states here is "
                     "BINDING:\n" + brief)
    return "\n".join(str(x) for x in lines)


# The intake chat, as the client wrote it (frontend CreateReport buildClientBrief).
CLIENT_BRIEF_KEY = "client_brief"


def _fields_for_prompt(schema: dict):
    """Flatten the schema into (key, label, type, sample_example, hint, options)."""
    out = []
    for g in schema.get("groups", []):
        sheet = g["sheet"]
        for f in g.get("fields", []):
            out.append((
                field_key(sheet, f["cell"]),
                f.get("label", ""),
                f.get("type", "number"),
                f.get("default"),
                f.get("hint", ""),
                f.get("options") or [],
            ))
    return out


def _prompt(project: dict, agent_context: str, fields, currency: str,
            constraints: str = "") -> str:
    field_lines = []
    for key, label, ftype, sample, hint, options in fields:
        if ftype == "percent":
            unit = "decimal fraction e.g. 0.15 for 15%"
        elif ftype == "text":
            unit = "short free text"
        elif ftype == "enum":
            # The template's own dropdown. Its lookups key off this exact string, so
            # a near-miss ("Retail") silently breaks every industry-driven label.
            unit = ("choose EXACTLY ONE of these, copied verbatim (character for "
                    "character): " + " | ".join(options))
        else:
            unit = ftype
        ctx = f" | basis: {hint}" if hint else ""
        field_lines.append(
            f'- "{key}" | {label} | unit: {unit}{ctx} | sample_example(DO NOT REUSE): {sample}')

    return f"""You are a senior Chartered Accountant and financial modeller building the input assumptions for a client's project financial model.

CLIENT BUSINESS (use ALL of this):
{_project_summary(project)}

SUPPORTING ANALYSIS (context; do not contradict):
{(agent_context or '')[:2500]}

Below is the list of INPUT cells of a professional financial-model template. Each line shows a stable key, a human label, the expected unit, and a sample_example value from an UNRELATED sample business. The sample_example shows ONLY the format/scale/units — it is from a different business and you must NEVER reuse it.

Produce a realistic, internally-consistent value for EVERY key, computed for the CLIENT'S business described above. Base values on the client's stated numbers where given (cost, capacity, prices, financing, tax, growth, etc.), and estimate sensible industry-appropriate figures for anything not stated. Use the "basis" note on each cell to keep values in a realistic band. Monetary values are in {currency}. Percentages MUST be decimal fractions (0.15, not 15). Years/counts are plain integers. "short free text" cells take a brief string (e.g. the unit's name or plant location).

CLIENT-STATED FIGURES ARE BINDING — THIS OVERRIDES EVERYTHING BELOW. A bank will check the report against what the client told us, so a figure the client stated is copied, never re-estimated:
  * Convert it to the cell's unit and copy it: a cost given as "% of sales" -> per-unit cost = that % x the selling price per unit; an annual amount -> a "/ month" cell gets it divided by 12; "20 workers x 15,000 a month" -> that headcount and that monthly rate; a price "per kg" with capacity in tonnes -> per tonne (x 1,000).
  * Year-by-year capacity utilisation, interest rates, loan tenure and moratorium (in MONTHS), holding periods (raw material, finished goods, debtors, creditors in days), selling price, escalation, headcount, rent, repairs, admin, selling cost: exactly as stated.
  * Constitution as stated or plainly implied ("partners", "partnership firm" -> Partnership; "proprietor" -> Proprietorship; "Pvt Ltd" -> Private Limited).
  * Fixed assets: ONLY the assets the client listed, at their figures (contingency goes with plant & machinery). If the premises are rented, or no land/building was mentioned, land and building are 0 — never invent them. Factory rent goes in the factory-overheads cell.
  * Term loan = the TERM LOAN the client asked for, never the term loan plus a cash-credit / working-capital limit.
  * NEVER change a stated figure to make the model look more profitable. If the client's own figures give a modest margin, keep them: the report is judged on being true to the client.
The viability rules below apply ONLY to the cells the client did not give a figure for.

MODEL VIABILITY — THIS IS CRITICAL (for the figures the client did NOT state). The output MUST be a VIABLE, BANKABLE business, not a loss-making one. Before returning, mentally check the arithmetic the template will do:
  * ANNUAL REVENUE = volume (capacity/transactions/units) × selling price. Size the VOLUME and PRICE so revenue is large enough to cover ALL costs and leave a profit.
  * TOTAL ANNUAL COSTS = per-unit variable costs × volume  +  12 × each monthly fixed cost (wages, overheads, admin, rent, etc.)  +  depreciation  +  interest. The SUM of these MUST be COMFORTABLY LESS than revenue.
  * The business must show a POSITIVE EBITDA and a healthy EBITDA margin (typically 10–30% of revenue for the industry) from YEAR 1, and positive profit after tax by Year 1 or Year 2 at the latest.
  * It must service its debt: yearly (profit after tax + depreciation + interest) must be at least 1.5× the yearly loan repayment (DSCR ≥ 1.5).
  * Monthly fixed costs are PER MONTH — do not set them so high that 12× them exceeds a large share of revenue. A tiny business with huge salaries is not viable; scale fixed costs to the revenue.
If your first pass would make a loss, adjust the figures the client did NOT state (never a stated one) until the business is clearly profitable and bankable. Never return a model where costs exceed revenue.

TARGET MARKET SEGMENTS — if the field list contains "Segment N — Segment name" / "Segment N — Share of revenue" cells, split the revenue across the CLIENT'S OWN stated target market and customers (quoted above). Name each segment in the client's words, not generic ones (e.g. for a dermatology clinic: "Walk-in OPD patients", "Referral patients", "Insurance / corporate tie-ups"; for a shop: "Walk-in retail", "Bulk / institutional", "Online orders"). Use as many of the five rows as the business genuinely has and leave the rest blank. The shares MUST be decimal fractions that ADD UP TO EXACTLY 1.0 across the segments you fill, and the biggest segment should reflect where the client said most of their business comes from.
{("MODEL CONSISTENCY REQUIREMENTS (obey exactly): " + constraints) if constraints else ""}

INPUT CELLS:
{chr(10).join(field_lines)}

Return ONLY a single JSON object mapping each key to its value, nothing else:
{{ "Sheet!Cell": <number or short string>, ... }}
Rules:
- Include every key listed above.
- Numeric cells are plain numbers (no currency symbols, commas or text); free-text cells are short strings.
- Never output the sample_example values; compute for the client's business.
- Every figure the client stated is copied as stated (see CLIENT-STATED FIGURES ARE BINDING).
- Keep the model consistent AND profitable within those figures: financing = equity + loan ≈ project cost; revenue exceeds total costs every year; positive EBITDA and DSCR ≥ 1.5; a volume ramp that starts lower and rises."""


def _as_number(v):
    """A number from a plainly-numeric string ("6,00,000", "12%", "₹ 4500"), else None."""
    if not isinstance(v, str):
        return None
    s = v.strip().replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "").strip()
    pct = s.endswith("%")
    s = s.rstrip("%").strip()
    try:
        n = float(s)
    except (TypeError, ValueError):
        return None
    if pct:
        n /= 100.0
    return int(n) if float(n).is_integer() else n


def _norm_option(s: str) -> str:
    """Fold an option to its comparable core: case, spacing and punctuation carry no
    meaning here ("retail & ecommerce" IS "Retail & E-Commerce"), so drop them."""
    return re.sub(r"[^a-z0-9]", "", str(s).casefold())


def _match_option(value, options: list):
    """The option the model meant, or None. Exact first, then punctuation/case
    insensitive, then a UNIQUE substring hit — the template's lookups need the
    verbatim string, so anything ambiguous is rejected rather than guessed."""
    v = str(value).strip()
    if v in options:
        return v
    key = _norm_option(v)
    if not key:
        return None
    norm = {_norm_option(o): o for o in options}
    if key in norm:
        return norm[key]
    near = [o for o in options if key in _norm_option(o) or _norm_option(o) in key]
    return near[0] if len(near) == 1 else None


def _generate_chunk(project, agent_context, fields, currency, constraints="") -> dict:
    # settings.CELLFILL_HEAVY decides which model fills the input cells — see config.py.
    # Read at call time, not at import, so flipping it in .env takes effect on reload.
    from config import settings
    raw = invoke_llm(_prompt(project, agent_context, fields, currency, constraints),
                     heavy=settings.CELLFILL_HEAVY)
    return _coerce_values(_extract_json(raw), fields)


def _coerce_values(data, fields) -> dict:
    """Keep only values that fit their cell: a known key, an enum copied from the
    template's own options, non-empty text for text cells, a number for number cells."""
    types = {k: ftype for (k, _, ftype, _, _, _) in fields}
    opts = {k: o for (k, _, _, _, _, o) in fields}
    out, dropped = {}, []
    for k, v in (data or {}).items():
        ftype = types.get(k)
        if ftype is None:
            continue
        if ftype == "enum":
            m = _match_option(v, opts.get(k) or [])
            if m:
                out[k] = m
            else:
                dropped.append(f"{k}(enum, no option matches {v!r})")
        elif ftype == "text":
            if isinstance(v, str) and v.strip():
                out[k] = v.strip()
            else:
                dropped.append(f"{k}(text, got {type(v).__name__})")
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = v
        else:
            # A number cell the model answered with text. Salvage a figure if the
            # string is plainly numeric ("6,00,000", "12%"); never write a guess.
            num = _as_number(v)
            if num is None:
                dropped.append(f"{k}({ftype}, got {v!r})")
            else:
                out[k] = num
    if dropped:
        # Silence here is how blank names and an unset industry reached the workbook:
        # every mismatch was discarded without a trace.
        logger.warning("AI input generation dropped %d value(s): %s",
                       len(dropped), "; ".join(dropped[:12]))
    return out


def _fmt_kpi(val, ftype: str) -> str:
    if ftype == "percent":
        return f"{val * 100:.1f}%"
    if isinstance(val, (int, float)) and float(val).is_integer():
        return f"{val:,.0f}"
    return f"{val:,.2f}"


def derive_headline_kpis(schema: dict, answers: dict) -> list:
    """Headline KPIs computed DIRECTLY from the template's input cells, so the Word
    report can never quote a figure that disagrees with the (editable) Excel model.
    Only exact, input-derived numbers are shown here; genuinely template-computed
    metrics (DSCR, IRR) are surfaced as a pointer to the recomputed Excel sheets."""
    out = []
    for sp in schema.get("headline_kpis", []) or []:
        label = sp.get("label", "")
        ftype = sp.get("type", "number")
        if "ref" in sp:
            out.append({"label": label, "value": sp["ref"]})
        elif "cell" in sp:
            v = answers.get(sp["cell"])
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                out.append({"label": label, "value": _fmt_kpi(v, ftype)})
        elif "sum" in sp:
            vals = [answers.get(c) for c in sp["sum"]]
            vals = [x for x in vals if isinstance(x, (int, float)) and not isinstance(x, bool)]
            if vals:
                out.append({"label": label, "value": _fmt_kpi(sum(vals), ftype)})
        elif "ratio" in sp:
            a, b = answers.get(sp["ratio"][0]), answers.get(sp["ratio"][1])
            if isinstance(a, (int, float)) and isinstance(b, (int, float)) and b:
                out.append({"label": label, "value": f"{a / b:.2f} : 1"})
    return out


def _industry_profile_context(project: dict) -> str:
    """Ground the AI fill in the SELECTED industry's real economics using its frozen
    profile (financial_engine/industry_profiles). Without this the model is told only
    "estimate industry-appropriate figures" and fills a generic factory — the reason a
    retail model came back looking like manufacturing. Returns '' when no profile
    exists for the industry (falls back to the generic prompt, unchanged)."""
    industry = (project.get("industry") or "").strip()
    if not industry:
        return ""
    try:
        from financial_engine.industry_profiles.profile import available, load_profile
    except Exception:
        return ""

    def fold(s):
        return re.sub(r"[^a-z0-9]", "", str(s or "").casefold())

    want = fold(industry)
    prof = None
    for slug in available():
        p = load_profile(slug)
        if not p:
            continue
        if fold(p.display_name) == want or fold(slug) == want or want in fold(p.display_name):
            prof = p
            break
    if not prof:
        return ""

    lines = [
        f"INDUSTRY MODEL — {prof.display_name} (obey this; it defines how THIS industry works):",
        f"Revenue model: {prof.revenue_model}",
    ]
    if prof.notes:
        lines.append("Structural facts about this industry:")
        lines += [f"  - {n}" for n in prof.notes[:5]]
    # This is the TEMPLATE-fill path: the workbook reuses its capacity/cost cells with
    # industry-specific meaning (the labels change per industry), so the AI must fill
    # them for THIS industry — never zero the volume or price, or revenue collapses.
    lines.append(
        "IMPORTANT — this template reuses a factory layout for every industry, so read "
        "the input cells in THIS industry's terms:")
    lines.append(
        "  - The 'installed capacity / production' cell is this business's annual SALES "
        "VOLUME (units sold or purchased for resale). Fill a realistic non-zero volume; "
        "revenue = volume × price, so it must not be 0.")
    lines.append(
        "  - The 'raw material cost per unit' cell is this industry's main per-unit cost "
        "of goods (for trading/retail, the purchase cost of the item, typically the price "
        "minus the gross margin). The 'second/power cost per unit' cell is the next "
        "per-unit variable cost THIS INDUSTRY actually incurs — power & fuel for a hotel "
        "or factory, kitchen fuel for a restaurant, packaging & freight for a trader. Fill "
        "a realistic non-zero figure for it in almost every case; leave it 0 ONLY when the "
        "cost genuinely does not exist for this specific business (e.g. a pure software "
        "company has no packaging cost). Never leave this at 0 while giving it a non-zero "
        "escalation rate — an escalating cost that starts at zero stays zero forever, which "
        "is never what an escalation rate means.")
    lines.append(
        "  - Skip genuine factory-only overheads (factory overhead, plant & machinery) "
        "only where the business truly has none.")
    # a few high-signal bands so the figures land in the right zone
    bands = []
    for key in ("gross_margin_pct", "selling_price_y1", "receivables_days", "payables_days",
                "wc_margin_pct"):
        r = prof.rule(key)
        if r.applies and r.band:
            bands.append(f"{r.label or key} ~ {r.band[0]}–{r.band[1]}")
    if bands:
        lines.append("Typical ranges: " + "; ".join(bands) + ".")
    return "\n".join(lines)


def generate_template_inputs(project: dict, purpose_key: str, template_id: str,
                             agent_context: str = "") -> dict:
    """Return {"Sheet!Cell": value} for every input cell of the template, computed
    for the user's business. Returns {} if the template has no schema."""
    schema = load_schema(purpose_key, template_id)
    if not schema:
        logger.warning("no schema for %s/%s; cannot AI-generate inputs", purpose_key, template_id)
        return {}

    fields = _fields_for_prompt(schema)
    currency = project.get("currency") or "INR"
    constraints = schema.get("constraints", "")
    # Prepend the selected industry's profile so the fill reflects THAT industry, not a
    # generic factory. Non-destructive: only changes the values the AI proposes.
    ind_ctx = _industry_profile_context(project)
    if ind_ctx:
        agent_context = (ind_ctx + "\n\n" + (agent_context or "")).strip()
        logger.info("industry profile context applied for '%s'", project.get("industry"))
    result = {}
    # Chunk large templates so each request stays within a reliable size.
    for i in range(0, len(fields), _MAX_FIELDS_PER_CALL):
        chunk = fields[i:i + _MAX_FIELDS_PER_CALL]
        try:
            result.update(_generate_chunk(project, agent_context, chunk, currency, constraints))
        except Exception as e:
            logger.warning("AI input generation failed for chunk %d: %s", i, e)
    logger.info("AI generated %d/%d input values for %s/%s",
                len(result), len(fields), purpose_key, template_id)
    return result


def _instruction_prompt(project: dict, fields, answers: dict, currency: str,
                        instructions: str) -> str:
    lines = []
    for key, label, ftype, _sample, hint, options in fields:
        if ftype == "percent":
            unit = "decimal fraction (0.15 = 15%)"
        elif ftype == "enum":
            unit = "one of: " + " | ".join(options)
        else:
            unit = ftype
        cur = answers.get(key, "")
        lines.append(f'- "{key}" | {label} | unit: {unit} | CURRENT: {cur}')
    # The request sits inside a triple-quoted block; a """ typed by the user would end it.
    instructions = instructions.replace('"""', "'''")
    return f"""You are a senior Chartered Accountant editing the INPUT assumptions of a client's existing project financial model (an Excel workbook). The workbook's formulas compute every statement from these inputs; you may only change input values.

CLIENT BUSINESS:
{_project_summary(project)}

THE CLIENT ASKED FOR THIS CHANGE (in their own words):
\"\"\"{instructions}\"\"\"

INPUT CELLS WITH THEIR CURRENT VALUES (money in {currency}):
{chr(10).join(lines)}

Decide which of these input cells must change to carry out the client's request, and to what value.
Rules:
- Change ONLY the cells the request is about (and any cell that must move with them to keep the model consistent, e.g. equity + loan = project cost). Every other cell stays exactly as it is — do not list it.
- Apply the request ONCE to the CURRENT value shown (e.g. "raise the price by 10%" on a current 500 gives 550).
- Same units as the current values: percentages as decimal fractions, money as plain numbers, enum cells copied verbatim from their options.
- If part of the request cannot be done by changing input values — new tables, layout, wording, sections, charts — do NOT invent a cell change for it; explain it in "not_applied".
- Carry out EVERY point of the request, not only the first few. Go through it point by point: each point ends either in cell changes or in a line of "not_applied".
- A limit or rule ("must not exceed", "must not fall", "at most", "every year") applies to EVERY cell and year it covers: check all five years, not only the one named.
- "Zero", "nil", "do not add" or "no" for an income or cost line means ALL of its cells: for a volume x price row, set the volume AND the price to 0.
- An annual or total amount goes into the cell's own unit: a per-unit cell = amount / that year's volume (capacity x utilisation), a per-month cell = amount / 12.
- A name, constitution or line of activity the client gives goes into its text cell as written; so do a promoter name, bank or city.
- A machinery or furniture cost the client has no quotation for: set that cost's status cell to 'To be confirmed' — never invent a cost.
- A target result (total sales, EBITDA, profit) is reached by changing the inputs that produce it — including the lines the client said to remove. If it still cannot be reached, say so in "not_applied".

Return ONLY one valid JSON object, "changes" first, "not_applied" last:
{{"changes": {{"Sheet!Cell": <new value>, ...}},
 "points": [{{"point": "<the client's point in a few words>", "status": "done" | "partly" | "not done", "cells": ["Sheet!Cell", ...], "reason": "<why it is partly or not done, else empty>"}}, ...],
 "not_applied": "<short plain-English note of anything that is not an input change, or empty>"}}
"points" lists EVERY point of the request, in the client's order — one entry per point, none skipped. "done" only when the cells listed in "cells" are in "changes" and carry the point out; a point no input cell can carry is "not done" with the reason.
No text value may contain the double-quote character; when quoting the client, use single quotes."""


# A cell value as the model writes it: a JSON string, or a bare number ("2,00,000" style
# commas tolerated — _coerce_values cleans it).
_VALUE_RE = r'("(?:[^"\\]|\\.)*"|-?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?)'


def _parse_instruction_reply(raw: str, known_keys) -> tuple[dict, str]:
    """({cell: raw value}, note) from the model's answer — tolerant of broken JSON.

    The reply is meant to be one JSON object, but a request full of quoted phrases is
    often echoed into "not_applied" with the quotes unescaped, which breaks the whole
    object and used to lose the cell changes with it. So, in order:
      1. parse the object as it is;
      2. parse only the "changes" object (it holds cell keys and plain values);
      3. pick "Sheet!Cell": value pairs for KNOWN cells out of the text.
    Only when all three find nothing is the reply treated as unusable (raises)."""
    if not raw or not raw.strip():
        raise ValueError("Empty model response")
    try:
        data = _extract_json(raw)
        if isinstance(data, dict) and isinstance(data.get("changes", {}), dict):
            return data.get("changes") or {}, str(data.get("not_applied") or "").strip()
    except (ValueError, TypeError):
        pass

    t = raw.strip()
    note = ""
    m = re.search(r'"not_applied"\s*:\s*"(.*)"\s*\}?\s*(?:```)?\s*$', t, re.S)
    if m:
        note = m.group(1).replace('\\"', '"').replace("\\n", " ").strip()
        if '"changes"' in note:     # the note came first; this grabbed the changes too
            note = ""

    m = re.search(r'"changes"\s*:\s*\{', t)
    if m:
        try:
            changes, _ = json.JSONDecoder().raw_decode(t, m.end() - 1)
            if isinstance(changes, dict):
                logger.warning("instruction edit: reply was not valid JSON; "
                               "recovered the changes object (%d cell(s))", len(changes))
                return changes, note
        except ValueError:
            pass

    changes = {}
    for key in known_keys:
        hit = re.search(r'"' + re.escape(key) + r'"\s*:\s*' + _VALUE_RE, t)
        if hit:
            try:
                changes[key] = json.loads(hit.group(1))
            except ValueError:
                changes[key] = hit.group(1)
    if changes:
        logger.warning("instruction edit: reply was not valid JSON; "
                       "recovered %d cell value(s) one by one", len(changes))
        return changes, note
    if '"changes"' in t:            # well-formed intent, just nothing to change
        return {}, note
    logger.error("instruction edit: unusable reply (first 600 chars): %r", t[:600])
    raise ValueError("No usable cell changes in the model response")


_POINT_STATUS = {"done": "done", "partly": "partly", "partial": "partly",
                 "not done": "not done", "not_done": "not done", "no": "not done"}


def _parse_points(raw: str, known_keys) -> list:
    """The model's point-by-point account: [{"point", "status", "cells", "reason"}].
    Tolerant like _parse_instruction_reply: the whole object, else the "points" array
    alone. Anything malformed is dropped (an empty list just means no checklist)."""
    data = None
    try:
        obj = _extract_json(raw or "")
        if isinstance(obj, dict):
            data = obj.get("points")
    except (ValueError, TypeError):
        pass
    if data is None:
        m = re.search(r'"points"\s*:\s*\[', raw or "")
        if m:
            try:
                data, _ = json.JSONDecoder().raw_decode(raw, m.end() - 1)
            except ValueError:
                data = None
    if not isinstance(data, list):
        return []
    known = set(known_keys)
    out = []
    for p in data[:30]:
        if not isinstance(p, dict) or not str(p.get("point") or "").strip():
            continue
        cells = [c for c in (p.get("cells") or []) if isinstance(c, str) and c in known]
        out.append({
            "point": str(p["point"]).strip()[:300],
            "status": _POINT_STATUS.get(str(p.get("status") or "").strip().lower(), "not done"),
            "cells": cells[:20],
            "reason": str(p.get("reason") or "").strip()[:300],
        })
    return out


def apply_instructions_to_inputs(project: dict, purpose_key: str, template_id: str,
                                 answers: dict, instructions: str,
                                 keep_unchanged: bool = False, with_points: bool = False):
    """The Excel side of a regeneration instruction: ONE call on the cell-fill model that
    maps the user's words onto the template's input cells.

    Returns ({"Sheet!Cell": new_value} for only the cells that actually change,
    note about anything that is not an input change). The caller merges the changes
    over the stored answers, so every other figure stays identical.

    with_points=True returns (changes, note, points): the model's account of every point
    of the request (see _parse_points), for the version panel.

    keep_unchanged=True also returns the cells the model restated at their current value
    ("my loan is Rs 40 L" when it already is): the client named that figure, so the
    caller holds it against the guards even though it is not a change.
    """
    instructions = (instructions or "").strip()
    schema = load_schema(purpose_key, template_id)
    if not instructions or not schema:
        return ({}, "", []) if with_points else ({}, "")
    from config import settings
    fields = _fields_for_prompt(schema)
    currency = project.get("currency") or "INR"
    raw = invoke_llm(_instruction_prompt(project, fields, answers or {}, currency, instructions),
                     heavy=settings.CELLFILL_HEAVY)
    raw_changes, note = _parse_instruction_reply(raw, [f[0] for f in fields])
    changes = _coerce_values(raw_changes, fields)
    # A percent cell holds a fraction (0.55). A model that answers "55" for 55% would
    # put 5500% into the workbook; when the cell's current value is a fraction, read
    # such an answer as a percentage.
    types = {f[0]: f[2] for f in fields}
    for k, v in list(changes.items()):
        cur = (answers or {}).get(k)
        if (types.get(k) == "percent" and isinstance(v, (int, float)) and 1.5 < abs(v) <= 100
                and (not isinstance(cur, (int, float)) or abs(cur) <= 1.5)):
            changes[k] = v / 100.0
    # Only real changes: a "change" to the value already there is not one.
    if not keep_unchanged:
        changes = {k: v for k, v in changes.items() if (answers or {}).get(k) != v}
    logger.info("instruction edit: %d input cell(s) changed for %s/%s",
                len(changes), purpose_key, template_id)
    if with_points:
        return changes, note, _parse_points(raw, [f[0] for f in fields])
    return changes, note
