"""
commercial_reconcile.py

Chat answers -> the COMMERCIAL workbook's inputs, deterministically. REAL ESTATE ONLY.

The AI only collects plain answers under the keys the Real Estate chat uses for a
commercial project; nothing here picks a cell. Every figure the client did not give gets a
stated default, recorded in `assumed` with where it came from, so the report can say
which numbers were assumed.

Loan: the client says how much loan they will take; the workbook wants a loan-to-cost
ratio applied to every month's spend INCLUDING the capitalised interest, which itself
depends on the loan. `loan_to_cost_for` replays the workbook's own capitalised-interest
formula (Development Costs row 17) month by month and solves for the ratio that makes the
debt drawn equal the client's loan.
"""

from __future__ import annotations

import datetime as _dt
from typing import List, Optional, Tuple

from services import commercial_template_io as cio
from services.real_estate_reconcile import (_next_month_start, fraction, money, start_date,
                                            whole)

HORIZON = cio.HORIZON_MONTHS

# From the Commercial Assumption Sheet (India, Base): headline corporate tax, office
# vacancy 15.2% (-> occupancy 84.8%), prime office rent growth 6% a year.
AS = "Assumption Sheet"
DEFAULTS = {
    "leasable_efficiency":        (0.75, "Finthara default"),
    "leaseup_months":             (12, "Finthara default"),
    "soft_cost_pct":              (0.08, "Finthara default"),
    "contingency_pct":            (0.05, "Finthara default"),
    "rent_escalation":            (0.06, f"{AS} (India prime office rent growth)"),
    "stabilised_occupancy":       (0.848, f"{AS} (India office vacancy 15.2%)"),
    "security_deposit_months":    (3, "Finthara default"),
    "property_management_pct":    (0.03, "Finthara default"),
    "repairs_per_sqft_month":     (2.0, "Finthara default"),
    "property_tax_per_sqft_year": (12.0, "Finthara default"),
    "insurance_per_sqft_year":    (3.0, "Finthara default"),
    "utilities_per_sqft_month":   (3.0, "Finthara default"),
    "other_opex_pct":             (0.02, "Finthara default"),
    "interest_rate":              (0.105, "Finthara default"),
    "loan_tenure_months":         (120, "Finthara default"),
    "moratorium_months":          (12, "Finthara default"),
    "depreciable_life_years":     (30, "Finthara default"),
    "tax_rate":                   (0.2517, f"{AS} (India corporate tax)"),
    "exit_cap_rate":              (0.08, "Finthara default"),
    "selling_cost_pct":           (0.02, "Finthara default"),
    "exit_cap_step":              (0.005, "Finthara default"),
    "phases":                     (1, "Finthara default"),
}
INTEREST_RESERVE_DEFAULT = 6          # capped at the moratorium, as the workbook does

LABELS = {
    "start_date": "Projection start", "built_up_area_sqft": "Built-up area (sq ft)",
    "leasable_efficiency": "Leasable share of built-up area",
    "construction_months": "Construction period (months)",
    "leaseup_months": "Lease-up to full occupancy (months)", "land_cost": "Land cost",
    "hard_cost_per_sqft": "Construction cost (₹/sq ft of built-up area)",
    "soft_cost_pct": "Soft costs & fees (% of construction)",
    "contingency_pct": "Contingency (% of construction)",
    "rent_escalation": "Rent escalation a year", "stabilised_occupancy": "Occupancy when full",
    "security_deposit_months": "Security deposit (months of rent)",
    "property_management_pct": "Property management (% of revenue)",
    "repairs_per_sqft_month": "Repairs & maintenance (₹/sq ft a month)",
    "property_tax_per_sqft_year": "Property tax (₹/sq ft a year)",
    "insurance_per_sqft_year": "Insurance (₹/sq ft a year)",
    "utilities_per_sqft_month": "Common-area utilities (₹/sq ft a month)",
    "other_opex_pct": "Other operating costs (% of revenue)",
    "loan_to_cost": "Loan-to-cost", "interest_rate": "Loan interest rate",
    "loan_tenure_months": "Loan tenure (months)",
    "moratorium_months": "Principal moratorium after completion (months)",
    "interest_reserve_months": "Interest reserve after completion (months)",
    "depreciable_life_years": "Depreciable life (years)", "tax_rate": "Corporate tax rate",
    "exit_cap_rate": "Exit cap rate", "selling_cost_pct": "Selling costs (% of sale value)",
    "exit_cap_step": "Exit cap sensitivity step", "phases": "Number of phases",
    "space_mix": "Space mix",
}

REQUIRED = ("built_up_area_sqft", "land_cost", "hard_cost_per_sqft", "construction_months")


# ── the loan-to-cost solver ───────────────────────────────────────────────────
def _capitalised_interest(ltc: float, v: dict) -> float:
    """Total capitalised interest for a loan-to-cost ratio, replaying Development Costs
    row 17: in a month the property is owned and either under construction or within the
    interest-reserve months after completion, interest on LAST month's cumulative debt
    drawn is capitalised; each month's debt drawn = (base spend + capitalised) x LTC."""
    c = int(v["construction_months"])
    reserve = min(int(v.get("interest_reserve_months") or 0), int(v.get("moratorium_months") or 0))
    exit_m = int(v.get("exit_month") or HORIZON)
    build = (v["built_up_area_sqft"] * v["hard_cost_per_sqft"]
             * (1 + v["soft_cost_pct"] + v["contingency_pct"])) / c
    rate = v["interest_rate"] / 12
    cum = total = 0.0
    for m in range(1, HORIZON + 1):
        base = (v["land_cost"] if m == 1 else 0.0) + (build if m <= c else 0.0)
        ops = max(0, m - c)
        idc = cum * rate if (m <= exit_m and (m <= c or 0 < ops <= reserve)) else 0.0
        cum += (base + idc) * ltc
        total += idc
    return total


def base_cost(v: dict) -> float:
    hard = v["built_up_area_sqft"] * v["hard_cost_per_sqft"]
    return v["land_cost"] + hard * (1 + v["soft_cost_pct"] + v["contingency_pct"])


def loan_to_cost_for(loan: float, v: dict) -> Optional[float]:
    """The ratio whose debt drawn equals `loan`, or None if no ratio below 99% does."""
    if loan <= 0:
        return 0.0
    b = base_cost(v)

    def debt(ltc):
        return ltc * (b + _capitalised_interest(ltc, v))

    lo, hi = 0.0, 0.99
    if debt(hi) < loan:
        return None
    for _ in range(80):
        mid = (lo + hi) / 2
        if debt(mid) < loan:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


# ── space mix ─────────────────────────────────────────────────────────────────
def _space_mix(raw, single_rent, single_cam) -> Tuple[Optional[list], List[str]]:
    """Chat rows -> [{name, share, rent, cam}] with shares adding to 1. Shares come from
    each type's area when every row has one, else from its percentage (normalised when
    the percentages add up to within 2 points of 100)."""
    errs: List[str] = []
    if not isinstance(raw, list) or not raw:
        if single_rent:
            return [{"name": "Commercial space", "share": 1.0, "rent": single_rent,
                     "cam": single_cam or 0.0}], errs
        return None, errs
    rows = []
    for i, r in enumerate(raw, 1):
        if not isinstance(r, dict):
            return None, [f"space type {i} is not readable"]
        rows.append({"name": str(r.get("name") or r.get("type") or "").strip()[:60]
                     or f"Space type {i}",
                     "area": money(r.get("area_sqft")),
                     "pct": fraction(r.get("share_pct") if r.get("share_pct") is not None
                                     else r.get("share")),
                     "rent": money(r.get("rent_per_sqft_month") or r.get("rent")),
                     "cam": money(r.get("cam_per_sqft_month") or r.get("cam")) or 0.0})
    if len(rows) == 1 and not rows[0]["area"] and not rows[0]["pct"]:
        rows[0]["pct"] = 1.0
    if all(r["area"] for r in rows):
        tot = sum(r["area"] for r in rows)
        shares = [r["area"] / tot for r in rows]
    elif all(r["pct"] for r in rows):
        tot = sum(r["pct"] for r in rows)
        if abs(tot - 1) > 0.02:
            return None, [f"the space shares add up to {tot:.0%}, not 100%"]
        shares = [r["pct"] / tot for r in rows]
    else:
        return None, ["give every space type either its area in sq ft or its share in %"]
    out = []
    for r, s in zip(rows, shares):
        if not r["rent"]:
            errs.append(f"{r['name']} needs a rent per sq ft per month")
        out.append({"name": r["name"], "share": s, "rent": r["rent"] or 0.0, "cam": r["cam"]})
    return (out if not errs else None), errs


# ── main entry ────────────────────────────────────────────────────────────────
def reconcile(answers: dict, project=None, today: Optional[_dt.date] = None) -> dict:
    """answers -> {"values", "assumed", "missing", "errors", "notes"} (same contract as
    real_estate_reconcile.reconcile; `notes` are plain remarks for the report)."""
    a = dict(answers or {})
    v: dict = {}
    assumed: List[Tuple[str, str, str]] = []
    notes: List[str] = []

    def note(key, shown, source):
        assumed.append((LABELS.get(key, key), shown, source))

    sd = start_date(a.get("start_date"))
    if sd is None:
        sd = _next_month_start(today)
        note("start_date", sd.strftime("%b %Y"), "next month (not provided)")
    v["start_date"] = sd

    def take(key, reader, *aliases):
        for k in (key,) + aliases:
            x = reader(a.get(k))
            if x is not None:
                return x
        return None

    num = {"built_up_area_sqft": take("built_up_area_sqft", money, "built_up_area"),
           "land_cost": take("land_cost", money),
           "hard_cost_per_sqft": take("hard_cost_per_sqft", money, "construction_cost_per_sqft"),
           "construction_months": take("construction_months", whole)}
    for k, x in num.items():
        if x is not None:
            v[k] = float(x) if k != "construction_months" else int(x)

    # leasable share: given directly, or from a leasable area
    eff = take("leasable_efficiency", fraction)
    leas = take("leasable_area_sqft", money)
    if eff is None and leas and v.get("built_up_area_sqft"):
        eff = leas / v["built_up_area_sqft"]
    if eff is not None:
        v["leasable_efficiency"] = eff

    readers = {"leaseup_months": whole, "soft_cost_pct": fraction, "contingency_pct": fraction,
               "rent_escalation": fraction, "stabilised_occupancy": fraction,
               "security_deposit_months": money, "property_management_pct": fraction,
               "repairs_per_sqft_month": money, "property_tax_per_sqft_year": money,
               "insurance_per_sqft_year": money, "utilities_per_sqft_month": money,
               "other_opex_pct": fraction, "interest_rate": fraction,
               "loan_tenure_months": whole, "moratorium_months": whole,
               "depreciable_life_years": whole, "tax_rate": fraction,
               "exit_cap_rate": fraction, "selling_cost_pct": fraction,
               "exit_cap_step": fraction, "phases": whole}
    for k, reader in readers.items():
        if k in v:
            continue
        x = reader(a.get(k))
        if x is None and k in DEFAULTS:
            x, src = DEFAULTS[k]
            shown = (f"{x:.1%}" if cio.INPUTS[k][2] == "percent" else f"{x:,}")
            note(k, shown, src)
        if x is not None:
            v[k] = x
    if "leasable_efficiency" not in v:
        x, src = DEFAULTS["leasable_efficiency"]
        v["leasable_efficiency"] = x
        note("leasable_efficiency", f"{x:.0%}", src)
    for k in ("leaseup_months", "loan_tenure_months", "moratorium_months",
              "depreciable_life_years", "phases"):
        if k in v:
            v[k] = int(v[k])

    res = whole(a.get("interest_reserve_months"))
    if res is None:
        res = INTEREST_RESERVE_DEFAULT
        note("interest_reserve_months", str(min(res, v["moratorium_months"])),
             "Finthara default (capped at the moratorium)")
    v["interest_reserve_months"] = int(res)

    ex = whole(a.get("exit_month"))
    if ex is not None:
        v["exit_month"] = int(ex)
    v.update(cio.DSCR_STANDARD)                   # Bank Loan CMA standard bars

    mix, mix_errs = _space_mix(a.get("space_mix"),
                               money(a.get("rent_per_sqft_month")),
                               money(a.get("cam_per_sqft_month")))
    if mix:
        v["space_mix"] = mix

    # loan -> loan-to-cost
    loan = money(a.get("loan_amount"))
    if loan is None and project is not None:
        loan = money(getattr(project, "loan_amount", None))
    errors: List[str] = list(mix_errs)
    missing = [k for k in REQUIRED if k not in v]
    if not mix and not mix_errs:
        missing.append("space_mix (or rent_per_sqft_month)")
    if loan is None:
        missing.append("loan_amount")
    if not missing and not errors:
        ltc = (take("loan_to_cost", fraction) or 0.0) if not loan else loan_to_cost_for(loan, v)
        if ltc is None:
            errors.append("the loan is larger than the whole project cost")
        else:
            v["loan_to_cost"] = ltc
            if loan:
                note("loan_to_cost", f"{ltc:.2%}", f"worked out from the ₹{loan:,.0f} loan "
                     "(capitalised interest included)")
            total = base_cost(v) + _capitalised_interest(ltc, v)
            equity = total - ltc * total
            own = money(a.get("own_contribution"))
            if own is None and project is not None:
                own = money(getattr(project, "own_contribution", None))
            if own is not None and abs(own - equity) > max(0.05 * equity, 1e5):
                notes.append(f"The model needs own money of about ₹{equity:,.0f} "
                             f"(project cost ₹{total:,.0f} less the ₹{ltc * total:,.0f} loan); "
                             f"the figure given was ₹{own:,.0f}.")
        try:
            cio.validate({k: x for k, x in v.items()})
        except ValueError as exc:
            errors += [e.strip() for e in str(exc).split(";")]
    return {"values": v, "assumed": assumed, "missing": missing, "errors": errors,
            "notes": notes}
