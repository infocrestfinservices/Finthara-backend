"""
migrate_cc_limit.py  (10 Dec 2026, Verma Masala #5)

Give the eleven CMA workbooks an input for the cash-credit limit the client asks for, and
keep the working-capital borrowing within it.

Before: the CC/OD borrowing (Form_V_MPBF row 11) was always the full Tandon Method-II MPBF.
A client who asked for a ₹90 L cash credit saw ₹95 L, ₹1.33 Cr, ₹1.62 Cr drawn, more than
they applied for and, by Year 2, more than the term loan.

After:
  * Assumptions row 56 (empty in all eleven): "Cash credit (CC/OD) limit sought", ₹.
    Styled exactly like row 54 of the same workbook.
  * Form_V_MPBF!C11:G11:
        IF(Assumptions!$C$56>0, MIN(Assumptions!$C$56, MAX(0,X10-X13)), MAX(0,X10-X13))
    A blank or zero limit is the old formula, value for value.

Nothing else moves: no row is inserted or shifted (row 56 was empty), no sheet, chart or
style is touched. Edited at the XML level, entry by entry, as template_fill_service does,
so drawings and charts are copied byte for byte.

Safe to re-run: a workbook that already has the limit is skipped. It NEVER restores from a
backup (see verify_templates.py on why that reverts other fixes). Before the first change
each file is copied to the backup folder given with --backup (default: none written).

    python migrate_cc_limit.py [--backup DIR] [--dry-run]
"""
from __future__ import annotations

import argparse
import glob
import io
import os
import re
import shutil
import sys
import zipfile

BACKEND = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BACKEND)

from services.template_fill_service import (  # noqa: E402
    _sheet_name_to_path, _set_full_calc_on_load, _validate_workbook)

LABEL = "Cash credit (CC/OD) limit sought"
MPBF_LABEL_OLD = "Recommended MPBF (Method II, net of surplus cash)"
MPBF_LABEL_NEW = "Recommended MPBF (Method II, net of surplus cash, within the CC limit sought)"
_OLD_F = re.compile(r"<f>MAX\(0,([C-G])10-\1(13)\)</f>")


def templates() -> list[str]:
    return ([os.path.join(BACKEND, "templates", "bank_loan", "CMA_Dashboard_Premium.xlsx")]
            + sorted(glob.glob(os.path.join(BACKEND, "templates", "*_cma", "*.xlsx"))))


def _row(xml: str, r: int):
    return re.search(r'<row r="%d"[^>]*>.*?</row>|<row r="%d"[^>]*/>' % (r, r), xml, re.S)


def migrate_assumptions(xml: str) -> str:
    if _row(xml, 56):
        raise ValueError("Assumptions row 56 is not empty")
    r54, r57 = _row(xml, 54), _row(xml, 57)
    if not r54 or not r57 or "Minimum cash" not in r54.group(0):
        raise ValueError("Assumptions rows 54/57 are not where expected")
    # Row 54 is "Minimum cash & bank balance | <₹ input> | ₹": the same kind of line.
    new = r54.group(0)
    new = re.sub(r'(<row r=")54(")', r"\g<1>56\2", new)
    new = re.sub(r'(<c r="[A-Z]+)54(")', r"\g<1>56\2", new)
    new = new.replace("Minimum cash &amp; bank balance", LABEL)
    if LABEL not in new or 'r="C56"' not in new:
        raise ValueError("could not build row 56 from row 54")
    # the input cell carries no value: blank means "no limit"
    new = re.sub(r'(<c r="C56"[^>]*?)(?:/>|>.*?</c>)', r"\1></c>", new, flags=re.S)
    return xml[:r57.start()] + new + xml[r57.start():]


def migrate_form_v(xml: str) -> str:
    r11 = _row(xml, 11)
    if not r11:
        raise ValueError("Form_V_MPBF row 11 missing")
    row = r11.group(0)
    if len(_OLD_F.findall(row)) != 5:
        raise ValueError(f"Form_V_MPBF row 11 formulas are not the expected MAX(0,X10-X13): {row[:300]}")
    row = _OLD_F.sub(
        lambda m: (f"<f>IF(Assumptions!$C$56&gt;0,MIN(Assumptions!$C$56,"
                   f"MAX(0,{m.group(1)}10-{m.group(1)}13)),MAX(0,{m.group(1)}10-{m.group(1)}13))</f>"),
        row)
    row = re.sub(r"(</f>)<v>[^<]*</v>", r"\1", row)          # drop stale cached values
    row = row.replace(MPBF_LABEL_OLD, MPBF_LABEL_NEW)
    return xml[:r11.start()] + row + xml[r11.end():]


def migrate(path: str, backup_dir: str | None, dry_run: bool) -> str:
    with zipfile.ZipFile(path) as z:
        names = _sheet_name_to_path(z)
        a_part, v_part = names["Assumptions"], names["Form_V_MPBF"]
        a_xml, v_xml = z.read(a_part).decode("utf-8"), z.read(v_part).decode("utf-8")
        if "$C$56" in v_xml and LABEL in a_xml:
            return "already migrated"
        changed = {a_part: migrate_assumptions(a_xml).encode("utf-8"),
                   v_part: migrate_form_v(v_xml).encode("utf-8"),
                   "xl/workbook.xml": _set_full_calc_on_load(
                       z.read("xl/workbook.xml").decode("utf-8")).encode("utf-8")}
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
