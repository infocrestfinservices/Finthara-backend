"""Small, pure text helpers shared by the workbook guards and the Word report.

Kept free of any I/O or heavy import so both the reconciler (Excel) and the report
builders (Word) can use the same rule and never disagree.
"""
from __future__ import annotations

import re

# A project title is often typed as the name of the DOCUMENT ("Detailed Project Report
# for Verma Masala Spice Processing Unit"). The unit's own name is what follows. Shown
# as-is, the cover read "CMA DATA / Detailed Project Report for ...", mixing two report
# types, and the "Name of the Unit" cell carried the document title.
_DOC_PREFIX = re.compile(
    r"^\s*(?:an?\s+|the\s+)?"
    r"(?:detailed\s+|draft\s+|final\s+|bank\s+loan\s+)?"
    r"(?:project\s+report|dpr|cma(?:\s+data)?(?:\s+report)?|techno[-\s]?economic"
    r"(?:\s+feasibility)?\s+(?:report|study)|feasibility\s+(?:report|study)"
    r"|business\s+plan|loan\s+(?:proposal|report|application)|financial\s+(?:model|projections?))"
    r"(?:\s*\((?:dpr|cma)\))?"
    r"\s*(?:for|of|on|-|–|—|:)\s*(?:the\s+|m/s\.?\s+)?",
    re.I)


def unit_name(title) -> str:
    """The business's own name from a project title that may be a document title.
    Returns the title unchanged when it does not start with a document phrase, or when
    stripping it would leave nothing."""
    text = str(title or "").strip()
    stripped = _DOC_PREFIX.sub("", text, count=1).strip(" -–—:")
    return stripped if len(stripped) >= 2 else text


# Capacity units a client states ("600 MT per annum", "2,000 kg/day").
_UNIT_WORDS = (
    ("MT", r"mt|m\.t\.|metric\s+tonnes?|metric\s+tons?|tonnes?|tons?"),
    ("kg", r"kgs?|kilograms?|kilos?"),
    ("quintal", r"quintals?|qtl"),
    ("KL", r"kl|kilolit(?:re|er)s?"),
    ("litre", r"lit(?:re|er)s?|ltrs?"),
    ("pieces", r"pieces?|pcs|nos\.?"),
    ("sq. ft", r"sq\.?\s*ft\.?|square\s+feet"),
    ("metre", r"met(?:re|er)s?|mtrs?"),
    ("bags", r"bags?"),
    ("bottles", r"bottles?"),
    ("packets", r"packets?"),
    ("boxes", r"boxes"),
    ("kWh", r"kwh|units\s+of\s+electricity"),
)
_ANNUAL = r"(?:per\s+annum|p\.?\s*a\.?|a\s+year|per\s+year|annually|/\s*(?:year|annum|yr))"


def capacity_unit(text, capacity) -> str | None:
    """The unit the client gave for the installed capacity, found by matching the
    capacity FIGURE itself in the client's words ("600 MT per annum" with a capacity of
    600). Requiring the same figure keeps a stray "2,000 kg/day" or "₹200 per kg" from
    being taken as the unit. None when the client's words do not say."""
    try:
        cap = float(capacity)
    except (TypeError, ValueError):
        return None
    if cap <= 0:
        return None
    text = str(text or "")
    for label, words in _UNIT_WORDS:
        pattern = (r"(\d[\d,]*(?:\.\d+)?)\s*(?:" + words + r")\b\.?\s*(?:of\s+\w+\s+)?"
                   + _ANNUAL)
        for m in re.finditer(pattern, text, re.I):
            try:
                figure = float(m.group(1).replace(",", ""))
            except ValueError:
                continue
            if abs(figure - cap) <= max(0.5, cap * 0.01):
                return label
    return None
