"""
real_estate_charts.py

The four charts of the Real Estate Word report, drawn from the stored model's year-wise
tables (no AI). REAL ESTATE ONLY. Uses report_charts' palette and helpers unchanged, so the
charts look like the Bank Loan CMA report's, without touching that file.

Every function returns PNG bytes, or None when the data is missing or matplotlib fails.
"""

from __future__ import annotations

import logging

from services import report_charts as rc

logger = logging.getLogger("real_estate")

YEARS = ["Y1", "Y2", "Y3", "Y4", "Y5"]


def _clean_vals(vals):
    return [v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0
            for v in (vals or [])][:5] + [0.0] * max(0, 5 - len(vals or []))


def revenue_profit(revenue, profit, revenue_label="Revenue", profit_label="Profit after tax"):
    rev, pat = _clean_vals(revenue), _clean_vals(profit)
    if not any(rev):
        return None
    try:
        plt = rc._mpl()
        div, unit = rc._scale(rev + pat)
        fig, ax = plt.subplots(figsize=(6.0, 3.2))
        x = range(5)
        bars = ax.bar(x, [v / div for v in rev], width=0.56, color=rc.PRIMARY,
                      label=revenue_label, zorder=3)
        for b, v in zip(bars, rev):
            ax.text(b.get_x() + b.get_width() / 2, v / div, f"{v / div:,.1f}", ha="center",
                    va="bottom", fontsize=7.5, color=rc.NAVY, fontweight="bold")
        ax.plot(x, [v / div for v in pat], color=rc.GREEN, marker="s", markersize=4,
                linewidth=2, label=profit_label, zorder=4)
        ax.axhline(0, color=rc.GREY, linewidth=0.6)
        ax.set_xticks(list(x))
        ax.set_xticklabels(YEARS)
        ax.set_ylabel(unit, fontsize=8, color=rc.GREY)
        ax.legend(loc="upper left", frameon=False, fontsize=8, ncol=2)
        ax.margins(y=0.18)
        rc._clean(ax)
        return rc._save(fig)
    except Exception:
        logger.warning("real estate chart: revenue_profit failed", exc_info=True)
        return None


def cover_by_year(values, floor, title, floor_label):
    vals = [v if isinstance(v, (int, float)) else None for v in (values or [])][:5]
    if not any(v for v in vals if v):
        return None
    try:
        plt = rc._mpl()
        fig, ax = plt.subplots(figsize=(6.0, 3.2))
        x = range(5)
        shown = [v or 0 for v in vals] + [0] * (5 - len(vals))
        colors = [rc.PRIMARY if (v or 0) >= floor else rc.RED for v in shown]
        bars = ax.bar(x, shown, width=0.6, color=colors, zorder=3)
        for b, v in zip(bars, vals + [None] * (5 - len(vals))):
            ax.text(b.get_x() + b.get_width() / 2, v or 0,
                    "n/a" if v is None else f"{v:.2f}", ha="center", va="bottom",
                    fontsize=7.5, color=rc.NAVY if v is not None else rc.GREY,
                    fontweight="bold")
        ax.axhline(floor, color=rc.RED, linestyle="--", linewidth=1, zorder=2)
        ax.text(-0.45, floor, floor_label, fontsize=6.5, color=rc.RED, ha="left", va="bottom")
        ax.set_xticks(list(x))
        ax.set_xticklabels(YEARS)
        ax.set_ylim(0, max(max(shown), floor) * 1.25)
        ax.set_title(title, fontsize=8.5, color=rc.NAVY, fontweight="bold", pad=8)
        rc._clean(ax)
        return rc._save(fig)
    except Exception:
        logger.warning("real estate chart: cover_by_year failed", exc_info=True)
        return None


def two_series(a, b, label_a, label_b, title):
    va, vb = _clean_vals(a), _clean_vals(b)
    if not any(va) and not any(vb):
        return None
    try:
        plt = rc._mpl()
        div, unit = rc._scale(va + vb)
        fig, ax = plt.subplots(figsize=(6.0, 3.2))
        x = [i for i in range(5)]
        w = 0.36
        ax.bar([i - w / 2 for i in x], [v / div for v in va], width=w, color=rc.PRIMARY,
               label=label_a, zorder=3)
        ax.bar([i + w / 2 for i in x], [v / div for v in vb], width=w, color=rc.GOLD,
               label=label_b, zorder=3)
        ax.axhline(0, color=rc.GREY, linewidth=0.6)
        ax.set_xticks(x)
        ax.set_xticklabels(YEARS)
        ax.set_ylabel(unit, fontsize=8, color=rc.GREY)
        ax.set_title(title, fontsize=8.5, color=rc.NAVY, fontweight="bold", pad=8)
        ax.legend(loc="upper left", frameon=False, fontsize=8, ncol=2)
        ax.margins(y=0.18)
        rc._clean(ax)
        return rc._save(fig)
    except Exception:
        logger.warning("real estate chart: two_series failed", exc_info=True)
        return None


def sources_donut(rows):
    """rows: [(label, amount)] of the means of finance."""
    rows = [(lbl, v) for lbl, v in rows if isinstance(v, (int, float)) and v > 0]
    if not rows:
        return None
    try:
        plt = rc._mpl()
        fig, ax = plt.subplots(figsize=(5.2, 3.2))
        palette = [rc.NAVY, rc.PRIMARY, rc.GOLD, rc.GREEN, rc.GREY]
        total = sum(v for _, v in rows)
        wedges, _ = ax.pie([v for _, v in rows], colors=palette[:len(rows)], startangle=90,
                           wedgeprops={"width": 0.38, "edgecolor": "white"})
        ax.legend(wedges, [f"{lbl} — {v / total:.0%}" for lbl, v in rows], loc="center left",
                  bbox_to_anchor=(1.0, 0.5), frameon=False, fontsize=8)
        ax.set_title("Sources of funds", fontsize=8.5, color=rc.NAVY, fontweight="bold")
        ax.axis("equal")
        return rc._save(fig)
    except Exception:
        logger.warning("real estate chart: sources_donut failed", exc_info=True)
        return None
