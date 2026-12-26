"""Turn his Pharma Fly xlsx export into the CSV the packaged app imports.

    python tools/export_catalog_csv.py --catalog catalog.xlsx --out data/catalog_full.csv

Read-only on the export. Kept for the build-time path (a package may ship a
CSV, never his live catalogue); the app itself now reads `Book1.xlsx` directly
with the standard library, so he does not have to convert anything by hand. The export writes a trailing U+200F on every barcode and on the
stock cell; those are stripped here so the digits are what gets stored.
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pharmafly_assistant.parsing.normalize import strip_control  # noqa: E402

COLUMNS = ["code", "name_en", "name_ar", "strength", "form", "pack_size",
           "supplier", "sell_price", "cost_price", "qty_on_hand", "barcode"]

# his export's own headers, mapped to the fields the app's importer understands
SOURCE = {
    "code": "كود",
    "name_en": "اسم الصنف",
    "supplier": "اسم المورد",
    "sell_price": "سعر البيع",
    "cost_price": "متوسط التكلفة",
    "barcode": "الباركود الدولى",
}

# a barcode cell that is not a barcode
NOT_A_BARCODE = {"", "0", "-", "none", "None"}


def _num(value) -> str:
    if value is None:
        return ""
    text = strip_control(str(value)).replace(",", "").strip()
    if text in ("", "-"):
        return ""
    try:
        return f"{float(text):g}"
    except ValueError:
        return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--out", default="data/catalog_full.csv")
    args = ap.parse_args()

    from openpyxl import load_workbook
    wb = load_workbook(args.catalog, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    rows = ws.iter_rows(values_only=True)
    header = [strip_control(str(c or "")).strip() for c in next(rows)]
    idx = {name: i for i, name in enumerate(header)}
    missing = [h for h in SOURCE.values() if h not in idx]
    if missing:
        raise SystemExit("export is missing columns: " + ", ".join(missing))

    def cell(row, field):
        i = idx[SOURCE[field]]
        return "" if i >= len(row) or row[i] is None else strip_control(str(row[i])).strip()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    items = barcodes = skipped = 0
    with out.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        for row in rows:
            name = cell(row, "name_en")
            code = cell(row, "code")
            if not name or name in (".", "-"):
                skipped += 1
                continue
            barcode = cell(row, "barcode")
            if barcode in NOT_A_BARCODE or not barcode.isdigit():
                barcode = ""
            writer.writerow({
                "code": code,
                "name_en": name,
                "supplier": cell(row, "supplier"),
                "sell_price": _num(cell(row, "sell_price")),
                "cost_price": _num(cell(row, "cost_price")),
                "barcode": barcode,
            })
            items += 1
            barcodes += 1 if barcode else 0
    print(f"{out}: {items} items, {barcodes} with a barcode, {skipped} skipped, "
          f"{out.stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
