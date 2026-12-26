"""Render the entry window to PNGs so a human can judge it before it ships.

    QT_QPA_PLATFORM=offscreen python tools/render_ui.py --out /downloads

Uses a synthetic invoice and a hand-written catalog held in memory: no export,
no real invoice.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtGui import QFont, QFontDatabase  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

from pharmafly_assistant.catalog.store import CatalogItem  # noqa: E402
from pharmafly_assistant.config import MatchingSettings, ValidationSettings  # noqa: E402
from pharmafly_assistant.matching.matcher import ProductMatcher  # noqa: E402
from pharmafly_assistant.models import ExtractedField, Invoice, InvoiceItem  # noqa: E402
from pharmafly_assistant.review.entry_window import (CatalogSearchDialog,  # noqa: E402
                                                     EntryWindow)
from pharmafly_assistant.review.viewmodel import ReviewSession  # noqa: E402
from pharmafly_assistant.validation.rules import validate_invoice  # noqa: E402

CATALOG = [
    CatalogItem(id=1, code="7111", name_en="FLAGYL 500MG 20 TAB",
                barcodes=["6221001000019"]),
    CatalogItem(id=2, code="7112", name_en="DEXAPHEN 120ML SYP",
                barcodes=["6221001000026"]),
    CatalogItem(id=3, code="7113", name_en="DEXAPHEN 120ML SYP",
                barcodes=["6221001000033"]),
    CatalogItem(id=4, code="12050", name_en="CEFAXONE 1GM AMP IM",
                barcodes=["6222012205509"]),
    CatalogItem(id=5, code="31772", name_en="CEFAXON 1GM AMP IV",
                barcodes=["6222012207008"]),
]

LINES = [
    # printed name, quantity, discount, tax
    ("FLAGYL 500MG 20 TAB", 3, 0.0, 3.45),
    ("DEXAPHEN 120ML SYP", 2, 0.0, 0.0),
    ("CEFAXONE 1GM AMP IV", 10, 0.0, 69.0),
    ("HEXITOL 100CC ANTISEPTIC MW", None, 0.0, 0.0),
    ("SACROFER 5 ML 5 AMP", 1, 0.0, None),
]


def demo_invoice() -> Invoice:
    matcher = ProductMatcher(CATALOG, MatchingSettings())
    inv = Invoice()
    inv.invoice_no = ExtractedField(value="00202011", confidence=0.93)
    inv.invoice_date = ExtractedField(value="2026-12-07", confidence=0.9)
    inv.supplier_name = ExtractedField(value="DEMO SUPPLIER", confidence=0.88)
    items = []
    for idx, (name, qty, disc, tax) in enumerate(LINES, start=1):
        items.append(InvoiceItem(line_no=idx, raw_name=name, quantity=qty,
                                 unit_price=25.5, discount_primary=disc, tax=tax,
                                 match=matcher.match(name)))
    inv.items = items
    return inv


def catalog_search(query: str, limit: int):
    """The search a person does by hand, over the same in-memory catalog."""
    q = query.strip().lower()
    out = []
    for item in CATALOG:
        fields = [item.name_en or "", item.name_ar or "", item.code or ""]
        fields += list(item.barcodes or [])
        if any(q in f.lower() for f in fields):
            out.append({"item_id": item.id, "code": item.code,
                        "name": item.display_name,
                        "barcode": (item.barcodes[0] if item.barcodes else "")})
    return out[:limit]


def pick_font(app: QApplication) -> str:
    families = set(QFontDatabase().families())
    for want in ("Noto Naskh Arabic", "Amiri", "Noto Sans Arabic",
                 "DejaVu Sans", "FreeSerif"):
        if want in families:
            return want
    return "Sans Serif"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/downloads")
    ap.add_argument("--size", default="1024x720",
                    help="window size to render, e.g. 1024x768")
    args = ap.parse_args()

    app = QApplication([])
    family = pick_font(app)
    font = QFont(family)
    font.setPointSize(12)
    app.setFont(font)

    inv = demo_invoice()
    report = validate_invoice(inv, ValidationSettings(), today=date(2026, 12, 8))
    session = ReviewSession(inv, report, catalog_search=catalog_search)

    width, height = (int(v) for v in args.size.lower().split("x"))
    window = EntryWindow()
    window.resize(width, height)
    window.show()
    app.processEvents()
    load_png = Path(args.out) / "ui-1-entry.png"
    window.grab().save(str(load_png))

    window.load_session(session)
    app.processEvents()
    rows_png = Path(args.out) / "ui-2-lines.png"
    window.grab().save(str(rows_png))

    # the manual search, on a blocked row that has a shortlist
    dlg = CatalogSearchDialog(session, 3, window)
    dlg.query.setText("CEFAX")
    dlg.show()
    app.processEvents()
    search_png = Path(args.out) / "ui-3-search.png"
    dlg.grab().save(str(search_png))
    dlg.close()

    # the same search on a row with no candidate: the honest empty answer
    dlg2 = CatalogSearchDialog(session, 4, window)
    dlg2.query.setText("HEXITOL")
    dlg2.show()
    app.processEvents()
    empty_png = Path(args.out) / "ui-4-search-empty.png"
    dlg2.grab().save(str(empty_png))
    dlg2.close()

    # the confirm that names the line, before anything is created
    box = window.new_item_box(4, "HEXITOL 100CC ANTISEPTIC MW")
    box.show()
    app.processEvents()
    confirm_png = Path(args.out) / "ui-5-confirm.png"
    box.grab().save(str(confirm_png))
    box.close()

    # what a rejection looks like: the wrong candidate is gone and the row is
    # blocked again, with the rejected code still on the line
    session.reject_candidate(3)
    window.cards[2].refresh()
    window.refresh_counts()
    app.processEvents()
    rejected_png = Path(args.out) / "ui-6-rejected.png"
    window.grab().save(str(rejected_png))

    print(f"font: {family}")
    for it in inv.items:
        print(f"line {it.line_no} {it.raw_name[:28]:30s} -> {it.entry_path:14s} "
              f"{[b for b in it.blockers]}")
    print(f"wrote {load_png}, {rows_png}, {search_png}, {empty_png}, "
          f"{confirm_png}, {rejected_png}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
