"""Write a synthetic catalogue workbook shaped like his Pharma Fly export.

The real export comes out of Reports -> Excel as Book1.xlsx: a printed title
above the table, Arabic column headers, and a trailing U+200F on every barcode.
This tool turns the synthetic CSV into a workbook with that shape, so the frozen
Windows check can drive the visible picker with a workbook and nothing real.

    python tools/make_synthetic_catalog_xlsx.py \
        --csv tests/fixtures/catalog_synthetic.csv --out /tmp/Book1.xlsx

The workbook is written with the standard library: zipfile and XML only.
"""
from __future__ import annotations

import argparse
import csv
import zipfile
from pathlib import Path

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

# his export's own headers, in his own order
HEADERS = ["كود", "اسم الصنف", "اسم المورد", "سعر البيع", "متوسط التكلفة",
           "الباركود الدولى"]
FIELDS = ["code", "name_en", "supplier", "sell_price", "cost_price", "barcode"]
TITLE = "تقرير الأصناف - نسخة تجريبية"


def _escape(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def _cell(ref: str, value, kind: str = "inlineStr") -> str:
    if value in (None, ""):
        return ""
    text = _escape(value)
    if kind == "n":
        return f'<c r="{ref}"><v>{text}</v></c>'
    return f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'


def write_workbook(csv_path: Path, out: Path) -> int:
    rows = list(csv.DictReader(csv_path.read_text(encoding="utf-8-sig").splitlines()))
    sheet = [f'<row r="1">{_cell("A1", TITLE)}</row>']
    header = "".join(_cell(f"{chr(ord('A') + i)}2", h) for i, h in enumerate(HEADERS))
    sheet.append(f'<row r="2">{header}</row>')
    for r, row in enumerate(rows, start=3):
        cells = []
        for c, field in enumerate(FIELDS):
            ref = f"{chr(ord('A') + c)}{r}"
            value = (row.get(field) or "").strip()
            if field in ("sell_price", "cost_price"):
                cells.append(_cell(ref, value, kind="n"))
            elif field == "barcode" and value:
                # his export writes a trailing U+200F on every barcode
                cells.append(_cell(ref, value + "\u200f"))
            else:
                cells.append(_cell(ref, value))
        sheet.append(f'<row r="{r}">{"".join(cells)}</row>')
    sheet_xml = (f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{NS}">'
                 f'<sheetData>{"".join(sheet)}</sheetData></worksheet>')
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml",
                    '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                    '<Default Extension="xml" ContentType="application/xml"/>'
                    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                    '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                    "</Types>")
        zf.writestr("_rels/.rels",
                    '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    f'<Relationship Id="rId1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/>'
                    "</Relationships>")
        zf.writestr("xl/workbook.xml",
                    f'<?xml version="1.0"?><workbook xmlns="{NS}" xmlns:r="{REL}">'
                    '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>')
        zf.writestr("xl/_rels/workbook.xml.rels",
                    '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    f'<Relationship Id="rId1" Type="{REL}/worksheet" Target="worksheets/sheet1.xml"/>'
                    "</Relationships>")
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return len(rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    count = write_workbook(Path(args.csv), Path(args.out))
    print(f"{args.out}: {count} item rows, his headers, a title row above them")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
