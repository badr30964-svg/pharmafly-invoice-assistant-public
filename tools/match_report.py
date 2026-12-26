"""Match report: the matcher against a real Pharma Fly catalog export.

    python tools/match_report.py --catalog /path/catalog.xlsx [--sample 400]

Two things it prints:

1. the seven invoice lines read by hand from the two supplier photos, with the
   band the matcher gives each one;
2. a false-positive check on catalog rows that were not used to tune anything:
   each sampled row's own name is fed in as if it were an invoice line, and any
   high-band answer pointing at a different item counts as a mis-match.
"""
from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pharmafly_assistant.catalog.store import CatalogItem  # noqa: E402
from pharmafly_assistant.parsing.normalize import strip_control  # noqa: E402
from pharmafly_assistant.config import MatchingSettings  # noqa: E402
from pharmafly_assistant.matching.matcher import ProductMatcher  # noqa: E402

INVOICE_LINES = [
    ("layout_b", "SACROFER 5 ML S AMP"),
    ("layout_b", "GLUCOPHA GE XR 1000MG 30 TAB"),
    ("layout_b", "HEXITOL 100CC ANTISEPTIC MW"),
    ("layout_a", "كيناكومب 15 جرام كريم"),
    ("layout_a", "كولجستال 20 قرص"),
    ("layout_a", "سيفاكسون 1 جرام امبولات وريدى 2+ مذيب"),
    ("layout_a", "فلوريادكس 8 مجم 30 كبسولة"),
]


def load_catalog(path: str) -> list[CatalogItem]:
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    rows = ws.iter_rows(values_only=True)
    header = [str(c or "").strip() for c in next(rows)]
    idx = {name: i for i, name in enumerate(header)}

    def cell(row, name):
        i = idx.get(name)
        return "" if i is None else ("" if row[i] is None else str(row[i]).strip())

    items = []
    for row in rows:
        name = cell(row, "اسم الصنف")
        if not name:
            continue
        # the export writes a trailing right-to-left mark on every barcode
        barcode = strip_control(cell(row, "الباركود الدولى"))
        try:
            price = float(cell(row, "سعر البيع") or 0) or None
        except ValueError:
            price = None
        items.append(CatalogItem(
            id=len(items) + 1, code=cell(row, "كود"), name_en=name, name_ar="",
            barcodes=[barcode] if barcode and barcode not in ("0", "-") else [],
            supplier=cell(row, "اسم المورد"), sell_price=price))
    return items


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--sample", type=int, default=400)
    args = ap.parse_args()

    items = load_catalog(args.catalog)
    print(f"catalog rows: {len(items)}  with barcode: {sum(1 for i in items if i.barcodes)}")
    matcher = ProductMatcher(items, MatchingSettings())

    print("\n--- invoice lines ---")
    for supplier, line in INVOICE_LINES:
        res = matcher.match(line, supplier=supplier)
        print(f"{res.band:8s} {res.score:.3f}  {line[:44]:46s} -> "
              f"{(res.name or res.suggested_name or '(new item)')[:44]}")

    rng = random.Random(20261207)
    sample = rng.sample(items, min(args.sample, len(items)))
    print(f"\n--- untuned sample: {len(sample)} catalog rows fed back as invoice lines ---")
    bands = {"high": 0, "medium": 0, "low": 0, "none": 0}
    wrong = 0
    for it in sample:
        res = matcher.match(it.name_en)
        bands[res.band] = bands.get(res.band, 0) + 1
        if res.band == "high" and res.item_id != it.id:
            wrong += 1
    print(f"bands: {bands}")
    print(f"high-band answers pointing at a different item: {wrong} of {len(sample)} "
          f"({100.0 * wrong / max(1, len(sample)):.1f}%)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
