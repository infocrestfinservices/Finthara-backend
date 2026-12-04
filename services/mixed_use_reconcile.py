"""
mixed_use_reconcile.py

Chat answers -> the RESIDENTIAL-CUM-COMMERCIAL workbook's inputs, deterministically.
REAL ESTATE ONLY.

The AI only collects plain answers under the keys the Real Estate chat uses for a mixed-use
project; nothing here picks a cell. Every figure the client did not give gets a stated
default, recorded in `assumed` with where it came from, so the report can say which
numbers were assumed. Values that come from the Residential / Commercial Assumption
Sheets use the same numbers as the Residential and Commercial models.

Loan: the workbook takes the SANCTIONED amount directly (Assumptions!C71) and draws it with
the spend. Banks in India do not lend against land purchase, so by default the loan funds
construction only: loan_construction_pct = loan / construction cost (pro-rata with spend),
land 0%. Only a loan larger than the whole construction cost also funds part of the land.
"""

from __future__ import annotations

import datetime as _dt
from typing import List, Optional, Tuple

from services import mixed_use_template_io as mio
from services.real_estate_reconcile import (CONTRACTOR_MESSAGE, _next_month_start,
                                            fraction, is_contractor, money, start_date, whole)

HORIZON = mio.HORIZON_MONTHS
AS_RES = "Residential Assumption Sheet"
AS_COM = "Commercial Assumption Sheet"

# answer key -> (default, source)
DEFAULTS = {
    "construction_start_month":   (4, "Finthara default (3 months for approvals)"),
    "land_payment_month":         (1, "Finthara default"),
    "price_escalation":           (0.07, f"{AS_RES} (India house-price growth)"),
    "down_payment_pct":           (0.10, "RERA: at most 10% before the sale agreement"),
    "rent_escalation":            (0.06, f"{AS_COM} (India prime office rent growth)"),
    "stabilised_occupancy":       (0.848, f"{AS_COM} (India office vacancy 15.2%)"),
    "leaseup_months":             (12, "Finthara default"),
    "exit_cap_rate":              (0.08, "Finthara default"),
    "selling_cost_pct":           (0.02, "Finthara default"),
    "soft_cost_pct":              (0.08, "Finthara default"),
    "contingency_pct":            (0.05, "Finthara default"),
    "property_management_pct":    (0.03, "Finthara default"),
    "maintenance_per_sqft_month": (2.0, "Finthara default"),
    "admin_per_month":            (0.0, "not provided"),
    "marketing_pct":              (0.05, "Finthara default (marketing 3% + brokerage 2%)"),
    "depreciation_rate":          (1 / 30, "Finthara default (30-year building life)"),
    "interest_rate":              (0.105, "Finthara default"),
    "processing_fee_pct":         (0.01, "Finthara default"),
    "moratorium_months":          (12, "Finthara default"),
    "repayment_months":           (36, "Finthara default"),
    "capitalise_interest":        (0, "interest paid monthly in cash (usual Indian bank terms)"),
    "discount_rate":              (0.12, "Finthara default"),
    "tax_rate":                   (0.2517, f"{AS_RES} (India corporate tax)"),
}
PROPERTY_TAX_PER_SQFT_YEAR = 12.0      # x leasable area, as the Commercial model's default
INSURANCE_PER_SQFT_YEAR = 3.0          # x built-up area

LABELS = {
    "project_name": "Project name", "location": "Location", "start_date": "Projection start",
    "construction_start_month": "Construction starts (month no.)",
    "construction_months": "Construction period (months)",
    "land_payment_month": "Land paid (month no.)",
    "admin_first_month": "Admin overheads from (month no.)",
    "admin_last_month": "Admin overheads until (month no.)",
    "price_escalation": "Flat price escalation a year",
    "down_payment_pct": "Collected from buyers at booking",
    "balance_collection_months": "Balance collected over (months after booking)",
    "sales_start_month": "Flat sales start (month no.)",
    "sales_period_months": "Flats sold over (months)",
    "rent_escalation": "Rent escalation a year",
    "stabilised_occupancy": "Commercial occupancy when fully let",
    "leaseup_start_month": "Commercial lease-up starts (month no.)",
    "leaseup_months": "Lease-up to full occupancy (months)",
    "exit_cap_rate": "Exit cap rate (commercial)",
    "selling_cost_pct": "Selling cost on exit (% of value)",
    "exit_tax_rate": "Tax on exit gain",
    "land_cost": "Land cost", "buildable_area_sqft": "Total built-up area (sq ft)",
    "construction_cost_per_sqft": "Construction cost (₹/sq ft of built-up area)",
    "soft_cost_pct": "Soft costs & fees (% of construction)",
    "contingency_pct": "Contingency (% of construction)",
    "property_management_pct": "Property management (% of rent)",
    "maintenance_per_sqft_month": "Maintenance (₹/sq ft of leasable area a month)",
    "property_tax_per_year": "Property tax (₹ a year)",
    "insurance_per_year": "Insurance (₹ a year)",
    "admin_per_month": "Admin & overheads (₹ a month)",
    "marketing_pct": "Sales & marketing incl. brokerage (% of bookings)",
    "depreciation_rate": "Depreciation on the commercial building (a year)",
    "equity": "Own money (promoter equity)",
    "equity_first_month": "Own money put in from (month no.)",
    "equity_months": "Own money put in over (months)",
    "loan_amount": "Bank loan sanctioned",
    "loan_land_pct": "Loan share of the land cost",
    "loan_construction_pct": "Loan share of construction spend",
    "interest_rate": "Loan interest rate", "processing_fee_pct": "Loan processing fee",
    "processing_fee_month": "Processing fee paid (month no.)",
    "moratorium_months": "Moratorium after completion (months)",
    "repayment_months": "Loan repaid over (months)",
    "capitalise_interest": "Interest added to the loan until repayment starts",
    "discount_rate": "Discount rate for NPV", "tax_rate": "Corporate tax rate",
    "unit_mix": "Flat types", "space_mix": "Commercial space types",
}

REQUIRED = ("land_cost", "construction_cost_per_sqft", "construction_months",
            "buildable_area_sqft", "equity")


def _shown(key, x) -> str:
    kind = mio.INPUTS[key][2] if key in mio.INPUTS else ""
    if kind == "percent" or key in ("stabilised_occupancy",):
        return f"{x * 100:.2f}%"
    if kind == "flag":
        return "yes" if x else "no"
    if kind == "number":
        return f"₹{x:,.0f}"
    return f"{x:,}"


# ── unit and space mix ────────────────────────────────────────────────────────
def _unit_mix(a: dict, start: int, months: int) -> Tuple[Optional[list], List[str]]:
    """Chat rows -> [{name, units, size_sqft, price_per_sqft, sales_start, sales_months}].
    A type without its own sales window uses the project's (start, months)."""
    raw = a.get("unit_mix")
    if not isinstance(raw, list) or not raw:
        units, price = whole(a.get("total_units")), money(a.get("price_per_sqft"))
        area, size = money(a.get("saleable_area_sqft")), money(a.get("avg_unit_size_sqft"))
        if not size and units and area:
            size = area / units
        if units and size and price:
            raw = [{"name": "Flats", "units": units, "size_sqft": size, "price_per_sqft": price}]
        else:
            return None, []
    out, errs = [], []
    for i, r in enumerate(raw, 1):
        if not isinstance(r, dict):
            return None, [f"flat type {i} is not readable"]
        name = str(r.get("name") or r.get("type") or "").strip()[:60] or f"Type {i}"
        u, s = whole(r.get("units")), money(r.get("size_sqft") or r.get("size"))
        p = money(r.get("price_per_sqft") or r.get("price"))
        if not (u and s and p):
            errs.append(f"{name} needs the number of flats, the size in sq ft and the price per sq ft")
            continue
        st = whole(r.get("sales_start_month")) or start
        sm = whole(r.get("sales_period_months")) or max(1, min(months, HORIZON + 1 - st))
        out.append({"name": name, "units": u, "size_sqft": s, "price_per_sqft": p,
                    "sales_start": st, "sales_months": sm})
    return (out if not errs else None), errs


def _space_mix(a: dict, occ: float, start: int, ramp: int) -> Tuple[Optional[list], List[str]]:
    """Chat rows -> [{name, area_sqft, occupancy, rent_per_sqft_month, leaseup_start,
    leaseup_months}]. Each type needs its own leasable area and rent."""
    raw = a.get("space_mix")
    if not isinstance(raw, list) or not raw:
        area, rent = money(a.get("leasable_area_sqft")), money(a.get("rent_per_sqft_month"))
        if area and rent:
            raw = [{"name": "Commercial space", "area_sqft": area, "rent_per_sqft_month": rent}]
        else:
            return None, []
    out, errs = [], []
    for i, r in enumerate(raw, 1):
        if not isinstance(r, dict):
            return None, [f"space type {i} is not readable"]
        name = str(r.get("name") or r.get("type") or "").strip()[:60] or f"Space type {i}"
        ar = money(r.get("area_sqft") or r.get("area"))
        rent = money(r.get("rent_per_sqft_month") or r.get("rent"))
        if not (ar and rent):
            errs.append(f"{name} needs its leasable area in sq ft and its rent per sq ft a month")
            continue
        o = fraction(r.get("occupancy")) or occ
        st = whole(r.get("leaseup_start_month")) or start
        rm = whole(r.get("leaseup_months"))
        out.append({"name": name, "area_sqft": ar, "occupancy": o, "rent_per_sqft_month": rent,
                    "leaseup_start": st, "leaseup_months": ramp if rm is None else rm})
    return (out if not errs else None), errs


# ── main entry ────────────────────────────────────────────────────────────────
def reconcile(answers: dict, project=None, today: Optional[_dt.date] = None) -> dict:
    """answers -> {"values", "assumed", "missing", "errors", "notes"} (same contract as
    commercial_reconcile.reconcile)."""
    a = dict(answers or {})
    v: dict = {}
    assumed: List[Tuple[str, str, str]] = []
    notes: List[str] = []

    def note(key, shown, source):
        assumed.append((LABELS.get(key, key), shown, source))

    def given_or_default(key, reader, *aliases):
        for k in (key,) + aliases:
            x = reader(a.get(k))
            if x is not None:
                return x
        x, src = DEFAULTS[key]
        note(key, _shown(key, x), src)
        return x

    name = str(a.get("project_name") or getattr(project, "title", None) or "").strip()
    v["project_name"] = name[:80] or "Mixed-Use Project"
    if not name:
        note("project_name", v["project_name"], "not provided")
    loc = str(a.get("location") or getattr(project, "location", None) or "").strip()
    v["location"] = loc[:80] or "India"
    if not loc:
        note("location", v["location"], "not provided")
    sd = start_date(a.get("start_date"))
    if sd is None:
        sd = _next_month_start(today)
        note("start_date", sd.strftime("%b %Y"), "next month (not provided)")
    v["start_date"] = sd

    # what the client must give
    for k, reader, aliases in (
            ("land_cost", money, ()),
            ("construction_cost_per_sqft", money, ("hard_cost_per_sqft",)),
            ("buildable_area_sqft", money, ("built_up_area_sqft", "built_up_area")),
            ("construction_months", whole, ())):
        for kk in (k,) + aliases:
            x = reader(a.get(kk))
            if x is not None:
                v[k] = float(x) if reader is money else int(x)
                break
    eq = money(a.get("own_contribution") if "own_contribution" in a else a.get("equity"))
    if eq is None and project is not None:
        eq = money(getattr(project, "own_contribution", None))
    if eq is not None:
        v["equity"] = eq
    loan = money(a.get("loan_amount"))
    if loan is None and project is not None:
        loan = money(getattr(project, "loan_amount", None))

    # timeline
    cs = whole(a.get("construction_start_month"))
    if cs is None or cs < 1:
        cs = DEFAULTS["construction_start_month"][0]
        note("construction_start_month", str(cs), DEFAULTS["construction_start_month"][1])
    v["construction_start_month"] = cs
    v["land_payment_month"] = int(given_or_default("land_payment_month", whole))
    cm = v.get("construction_months") or 24
    completion = cs + cm                                   # = Assumptions!C65

    # residential
    v["price_escalation"] = given_or_default("price_escalation", fraction)
    v["down_payment_pct"] = given_or_default("down_payment_pct", fraction, "collect_at_booking")
    bc = whole(a.get("balance_collection_months"))
    if bc is None or bc < 1:
        bc = cm
        note("balance_collection_months", str(bc), "over the construction period "
             "(construction-linked plan)")
    v["balance_collection_months"] = int(bc)
    ss = whole(a.get("sales_start_month") or a.get("launch_month"))
    if ss is None or ss < 1:
        ss = cs
        note("sales_start_month", str(ss), "same month as construction start")
    sp = whole(a.get("sales_period_months"))
    if sp is None or sp < 1:
        sp = max(1, min(cm + 12, HORIZON + 1 - ss))
        note("sales_period_months", str(sp), "construction period + 12 months")
    units, u_errs = _unit_mix(a, int(ss), int(sp))
    if units:
        v["unit_mix"] = units

    # commercial
    v["rent_escalation"] = given_or_default("rent_escalation", fraction)
    occ = given_or_default("stabilised_occupancy", fraction, "occupancy")
    ls = whole(a.get("leaseup_start_month"))
    if ls is None or ls < 1:
        ls = min(completion, HORIZON)
        note("leaseup_start_month", str(ls), "the month construction is complete")
    ramp = int(given_or_default("leaseup_months", whole))
    spaces, s_errs = _space_mix(a, occ, int(ls), ramp)
    if spaces:
        v["space_mix"] = spaces
    v["exit_cap_rate"] = given_or_default("exit_cap_rate", fraction)
    v["selling_cost_pct"] = given_or_default("selling_cost_pct", fraction)

    # cost and running costs
    v["soft_cost_pct"] = given_or_default("soft_cost_pct", fraction)
    v["contingency_pct"] = given_or_default("contingency_pct", fraction)
    v["property_management_pct"] = given_or_default("property_management_pct", fraction)
    v["maintenance_per_sqft_month"] = given_or_default("maintenance_per_sqft_month", money)
    leasable = sum(s["area_sqft"] for s in spaces or [])
    pt = money(a.get("property_tax_per_year"))
    if pt is None:
        pt = round(PROPERTY_TAX_PER_SQFT_YEAR * leasable)
        note("property_tax_per_year", f"₹{pt:,.0f}",
             f"₹{PROPERTY_TAX_PER_SQFT_YEAR:,.0f} per sq ft of leasable area a year (Finthara default)")
    v["property_tax_per_year"] = pt
    ins = money(a.get("insurance_per_year"))
    if ins is None:
        ins = round(INSURANCE_PER_SQFT_YEAR * (v.get("buildable_area_sqft") or 0))
        note("insurance_per_year", f"₹{ins:,.0f}",
             f"₹{INSURANCE_PER_SQFT_YEAR:,.0f} per sq ft of built-up area a year (Finthara default)")
    v["insurance_per_year"] = ins
    v["admin_per_month"] = given_or_default("admin_per_month", money)
    for k in ("admin_first_month", "admin_last_month"):
        x = whole(a.get(k))
        if x is not None and x >= 1:
            v[k] = int(x)
    v["marketing_pct"] = given_or_default("marketing_pct", fraction)
    v["depreciation_rate"] = given_or_default("depreciation_rate", fraction)

    # financing
    v["equity_first_month"] = 1
    v["equity_months"] = 1
    note("equity_first_month", "1 (all own money at the start)",
         "Finthara default (banks expect the promoter's share first)")
    v["loan_amount"] = loan or 0.0
    v["interest_rate"] = given_or_default("interest_rate", fraction) if loan else 0.0
    v["processing_fee_pct"] = given_or_default("processing_fee_pct", fraction) if loan else 0.0
    v["processing_fee_month"] = cs
    if loan:
        v["moratorium_months"] = int(given_or_default("moratorium_months", whole))
        v["repayment_months"] = int(given_or_default("repayment_months", whole,
                                                     "loan_tenure_months"))
    else:
        v["moratorium_months"] = v["repayment_months"] = 0
    cap = a.get("capitalise_interest")
    if isinstance(cap, bool):
        v["capitalise_interest"] = int(cap)
    elif str(cap).strip().lower() in ("1", "yes", "true"):
        v["capitalise_interest"] = 1
    elif str(cap).strip().lower() in ("0", "no", "false"):
        v["capitalise_interest"] = 0
    else:
        v["capitalise_interest"] = given_or_default("capitalise_interest", whole)
    v["discount_rate"] = given_or_default("discount_rate", fraction)
    v["tax_rate"] = given_or_default("tax_rate", fraction)
    ext = fraction(a.get("exit_tax_rate"))
    if ext is None:
        ext = v["tax_rate"]
        note("exit_tax_rate", f"{ext * 100:.2f}%", "same as the corporate tax rate")
    v["exit_tax_rate"] = ext

    missing = [k for k in REQUIRED if k not in v]
    if missing and "equity" in missing:
        missing[missing.index("equity")] = "own_contribution"
    if not units and not u_errs:
        missing.append("unit_mix (or total_units + avg_unit_size_sqft + price_per_sqft)")
    if not spaces and not s_errs:
        missing.append("space_mix (or leasable_area_sqft + rent_per_sqft_month)")
    if loan is None:
        missing.append("loan_amount")
    errors: List[str] = list(u_errs) + list(s_errs)

    if not missing and not errors:
        construction = v["buildable_area_sqft"] * v["construction_cost_per_sqft"] * (
            1 + v["soft_cost_pct"] + v["contingency_pct"])
        if loan > construction + v["land_cost"]:
            errors.append("the loan is larger than the whole land and construction cost")
        elif loan > construction:
            v["loan_construction_pct"] = 1.0
            v["loan_land_pct"] = (loan - construction) / v["land_cost"]
            note("loan_land_pct", f"{v['loan_land_pct']:.2%}",
                 "the loan is larger than the construction cost, so the rest funds land")
            note("loan_construction_pct", "100.00%", "worked out from the loan")
        else:
            v["loan_construction_pct"] = loan / construction if construction else 0.0
            v["loan_land_pct"] = 0.0
            if loan:
                note("loan_construction_pct", f"{v['loan_construction_pct']:.2%}",
                     f"worked out from the ₹{loan:,.0f} loan (drawn with construction spend)")
                note("loan_land_pct", "0%", "banks in India do not fund land purchase")
        total = construction + v["land_cost"]
        if loan and v["equity"] + loan + 0.5 < total:
            notes.append(f"Land and construction cost ₹{total:,.0f}; own money ₹{v['equity']:,.0f} "
                         f"and the ₹{loan:,.0f} loan cover ₹{v['equity'] + loan:,.0f}. The rest "
                         "must come from flat buyers' payments, or the model shows a funding gap.")
        if units and len(units) > len(mio.UNIT_ROWS) and \
                mio.folded_timing_differs(units, "sales_start", "sales_months"):
            notes.append("More than 4 flat types: the extra types are shown as one 'Others' row "
                         "with the same units, area and value, sold over their combined window.")
        if spaces and len(spaces) > len(mio.SPACE_ROWS) and \
                mio.folded_timing_differs(spaces, "leaseup_start", "leaseup_months"):
            notes.append("More than 4 space types: the extra types are shown as one 'Others' row "
                         "with the same area and rent, let over their combined window.")
        try:
            mio.validate(v)
        except ValueError as exc:
            errors += [e.strip() for e in str(exc).split(";")]
    if is_contractor(a):
        errors.append(CONTRACTOR_MESSAGE)
    return {"values": v, "assumed": assumed, "missing": missing, "errors": errors,
            "notes": notes}
