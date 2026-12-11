"""
migrate_promoter_tbc.py  (11 Dec 2026, Sugar Sachet follow-up)

Three template changes to the eleven CMA workbooks, in one pass:

  1. Promoter, bank and city.  Assumptions rows 89-92 (empty in all eleven):
         L.  PROMOTER, BANK & LOCATION        (header, styled like row 77)
         Promoter name(s)                     C90  text input (styled like row 54)
         Bank / branch applied to             C91
         City / location of the unit          C92
     Shown on the Cover (row 11) and the Conclusion snapshot (row 12), both empty rows, as
     one line "Promoter: X  ·  Bank: Y  ·  City: Z". All three blank -> the line is blank.

  2. Costs still to be confirmed.  Assumptions rows 94-96:
         M.  QUOTATIONS AWAITED               (header)
         Plant & Machinery cost — status      C95  "To be confirmed" or blank
         Furniture / other cost — status      C96
     The guard chain leaves the cost out (0) and does not resize it; the check line B87
     then says there is a gap and C87 shows its size. Blank status -> the old label.

  3. Verdict.  Conclusion!D25: while a cost is marked to be confirmed, any tier but
     REVIEW REQUIRED becomes "SUBJECT TO CONFIRMATION OF INPUTS". With no cost marked the
     formula gives exactly the old tiers. (Form V and the STRONG thresholds are NOT changed
     here: the bank-exposure cap and the Year-1 PAT / DSCR 1.30 rule wait for sir's OK.)

No row is inserted or shifted, no sheet, chart or style is touched; edited at the XML level
entry by entry like migrate_cc_limit.py. Safe to re-run (a migrated workbook is skipped); it
never restores from a backup.

    python migrate_promoter_tbc.py [--backup DIR] [--dry-run]
"""
from __future__ import annotations

import argparse
import io
import os
import re
import shutil
import sys
import zipfile

BACKEND = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BACKEND)

from migrate_cc_limit import templates, _row  # noqa: E402
from services.template_fill_service import (  # noqa: E402
    _sheet_name_to_path, _set_full_calc_on_load, _validate_workbook)

MARK = "L.  PROMOTER, BANK &amp; LOCATION"
TBC = "To be confirmed"
_A = "Assumptions!"

PROMOTER_ROWS = {90: "Promoter name(s)", 91: "Bank / branch applied to",
                 92: "City / location of the unit"}
TBC_ROWS = {95: "Plant &amp; Machinery cost &#8212; status (type: To be confirmed)",
            96: "Furniture / other cost &#8212; status (type: To be confirmed)"}

CHECK_OLD = "Check  (Total Project Cost &#8722; Total Means of Finance = 0)"
_TBC_TEST = ('OR(ISNUMBER(SEARCH("confirm",Assumptions!$C$95)),'
             'ISNUMBER(SEARCH("confirm",Assumptions!$C$96)))')
CHECK_F = ('IF(' + _TBC_TEST.replace("Assumptions!", "") + ',"Check &#8212; GAP: a cost marked '
           'To be confirmed is left out until its quotation arrives; this is the amount '
           'still to be costed","' + CHECK_OLD + '")')


def _line(prefix: str) -> str:
    """'Promoter: X  ·  Bank: Y  ·  City: Z' with blank parts left out ('' if all blank)."""
    sep = "  &#183;  "
    parts = [f'IF({prefix}C90&lt;&gt;"","{sep}Promoter: "&amp;{prefix}C90,"")',
             f'IF({prefix}C91&lt;&gt;"","{sep}Bank: "&amp;{prefix}C91,"")',
             f'IF({prefix}C92&lt;&gt;"","{sep}City: "&amp;{prefix}C92,"")']
    return "MID(" + "&amp;".join(parts) + ",6,500)"


def _text_cell(ref: str, style: str | None, text: str) -> str:
    s = f' s="{style}"' if style else ""
    return f'<c r="{ref}"{s} t="inlineStr"><is><t>{text}</t></is></c>'


def _style(row_xml: str, col: str) -> str | None:
    m = re.search(r'<c r="%s\d+"[^>]*?\ss="(\d+)"' % col, row_xml)
    return m.group(1) if m else None


def migrate_assumptions(xml: str) -> str:
    for r in range(89, 97):
        if _row(xml, r):
            raise ValueError(f"Assumptions row {r} is not empty")
    r54, r77, r87 = _row(xml, 54), _row(xml, 77), _row(xml, 87)
    if not (r54 and r77 and r87) or "Minimum cash" not in r54.group(0) \
            or CHECK_OLD not in r87.group(0):
        raise ValueError("Assumptions rows 54/77/87 are not where expected")
    head = r77.group(0)
    row_attrs = re.match(r'<row r="54"([^>]*)>', r54.group(0)).group(1)
    b_style, c_style = _style(r54.group(0), "B"), _style(r54.group(0), "C")
    h_style = _style(head, "B")

    def header(r, text):
        return f'<row r="{r}">' + _text_cell(f"B{r}", h_style, text) + "</row>"

    def input_row(r, label):
        cs = f' s="{c_style}"' if c_style else ""
        return (f'<row r="{r}"{row_attrs}>' + _text_cell(f"B{r}", b_style, label)
                + f'<c r="C{r}"{cs}></c></row>')

    new = [header(89, MARK + "  (shown on the Cover and the Conclusion)")]
    new += [input_row(r, t) for r, t in PROMOTER_ROWS.items()]
    new.append(header(94, "M.  QUOTATIONS AWAITED  (a cost marked To be confirmed is left "
                          "out; the check above then shows the gap)"))
    new += [input_row(r, t) for r, t in TBC_ROWS.items()]

    # B87: the same label unless a cost is marked to be confirmed.
    row87 = r87.group(0)
    b87 = re.search(r'<c r="B87"[^>]*>.*?</c>', row87, re.S).group(0)
    s87 = _style(b87, "B")
    s = f' s="{s87}"' if s87 else ""
    row87 = row87.replace(b87, f'<c r="B87"{s} t="str"><f>{CHECK_F}</f><v></v></c>')
    end = r87.end()
    return xml[:r87.start()] + row87 + "".join(new) + xml[end:]


def _one_line_row(xml: str, r: int, b_style, c_style, prefix: str, extra_cells: str = "") -> str:
    if _row(xml, r):
        raise ValueError(f"row {r} is not empty")
    after = None
    for k in range(r + 1, r + 40):
        after = _row(xml, k)
        if after:
            break
    if not after:
        raise ValueError(f"no row after {r}")
    bs = f' s="{b_style}"' if b_style else ""
    cs = f' s="{c_style}"' if c_style else ""
    line = _line(prefix)
    row = (f'<row r="{r}">'
           f'<c r="B{r}"{bs} t="str"><f>IF(C{r}="","","Promoter / Bank / City")</f><v></v></c>'
           f'<c r="C{r}"{cs} t="str"><f>{line}</f><v></v></c>{extra_cells}</row>')
    return xml[:after.start()] + row + xml[after.start():]


def migrate_cover(xml: str) -> str:
    r10 = _row(xml, 10)
    if not r10 or "Projection horizon" not in r10.group(0):
        raise ValueError("Cover row 10 is not 'Projection horizon'")
    return _one_line_row(xml, 11, _style(r10.group(0), "B"), _style(r10.group(0), "C"), _A)


def migrate_conclusion(xml: str) -> str:
    r11 = _row(xml, 11)
    if not r11 or "Promoters' Capital" not in r11.group(0):
        raise ValueError("Conclusion row 11 is not the promoters' capital line")
    row11 = r11.group(0)
    # The snapshot's value cells are merged C:H; the filler D..H cells keep that look.
    fill_style = _style(row11, "D")
    fs = f' s="{fill_style}"' if fill_style else ""
    extra = "".join(f'<c r="{c}12"{fs} t="n"></c>' for c in "DEFGH")
    # C12 is text, not the money format of C11: borrow the text style of C6 (unit name).
    r6 = _row(xml, 6)
    c_style = _style(r6.group(0), "C") if r6 else None
    xml = _one_line_row(xml, 12, _style(row11, "B"), c_style, _A, extra)
    m = re.search(r'<mergeCells count="(\d+)">', xml)
    if not m:
        raise ValueError("Conclusion has no mergeCells")
    n = int(m.group(1)) + 1
    xml = xml.replace(m.group(0), f'<mergeCells count="{n}"><mergeCell ref="C12:H12"/>', 1)
    return _migrate_verdict(xml)


_STRONG_TEST = 'IF(AND(AVERAGE(DSCR!C14:G14)&gt;=1.5,MIN(DSCR!C14:G14)&gt;=1.25),'
_STRONG_TEXT = ('"STRONG &#8212; comfortably serviceable (avg DSCR &gt;= 1.50, minimum-year '
                'DSCR &gt;= 1.25)",')
_BELOW_END = '"BELOW NORM &#8212; average or minimum-year DSCR under the bank floor")))'
SUBJECT = ("SUBJECT TO CONFIRMATION OF INPUTS &#8212; a cost is still to be confirmed "
           "(quotation awaited)")


def _migrate_verdict(xml: str) -> str:
    m = re.search(r'(<c r="D25"[^>]*>)<f>(.*?)</f>(<v>[^<]*</v>)?', xml, re.S)
    if not m:
        raise ValueError("Conclusion!D25 formula missing")
    f = m.group(2)
    if f.count(_STRONG_TEST + _STRONG_TEXT) != 1 or f.count(_BELOW_END) != 1:
        raise ValueError("Conclusion!D25 is not the expected verdict formula")
    f = f.replace(_STRONG_TEST + _STRONG_TEXT,
                  f'IF({_TBC_TEST},"{SUBJECT}",' + _STRONG_TEST + _STRONG_TEXT)
    f = f.replace(_BELOW_END, _BELOW_END + ")")
    return xml[:m.start()] + m.group(1) + f"<f>{f}</f><v></v>" + xml[m.end():]


def migrate(path: str, backup_dir: str | None, dry_run: bool) -> str:
    with zipfile.ZipFile(path) as z:
        names = _sheet_name_to_path(z)
        parts = {k: names[k] for k in ("Assumptions", "Cover", "Conclusion")}
        xml = {k: z.read(p).decode("utf-8") for k, p in parts.items()}
        if MARK in xml["Assumptions"]:
            return "already migrated"
        new = {"Assumptions": migrate_assumptions(xml["Assumptions"]),
               "Cover": migrate_cover(xml["Cover"]),
               "Conclusion": migrate_conclusion(xml["Conclusion"])}
        changed = {parts[k]: v.encode("utf-8") for k, v in new.items()}
        changed["xl/workbook.xml"] = _set_full_calc_on_load(
            z.read("xl/workbook.xml").decode("utf-8")).encode("utf-8")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
            for item in z.infolist():
                out.writestr(item, changed.get(item.filename, z.read(item.filename)))
    data = buf.getvalue()
    _validate_workbook(data, changed.keys())
    if dry_run:
        return "would migrate"
    if backup_dir:
        os.makedirs(backup_dir, exist_ok=True)
        dest = os.path.join(backup_dir, os.path.basename(os.path.dirname(path)) + "__"
                            + os.path.basename(path))
        if not os.path.exists(dest):
            shutil.copy2(path, dest)
    with open(path, "wb") as f:
        f.write(data)
    return "migrated"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backup", default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    failed = 0
    for path in templates():
        try:
            status = migrate(path, args.backup, args.dry_run)
        except Exception as e:                      # report every template, then fail
            status, failed = f"FAILED: {e}", failed + 1
        print(f"{os.path.relpath(path, BACKEND):70s} {status}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
