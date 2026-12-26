"""Ways to fill the local catalog from Pharma Fly, read-only.

Pharma Fly is never modified and never written to. The catalog is filled from
something Pharma Fly itself produces - an export or a report if the version has
one - or, failing that, from a copy of the data file that we read while the
original stays untouched. Reading a copy is read-only; nothing here writes back.

Ranked by safety (see docs/windows_checklist.md for the on-machine steps):
  1. an export produced by Pharma Fly itself, if that version has one;
  2. a CSV the user builds by selecting the item grid and copying it into Excel
     (the item screen shows code, name, price, supplier, quantity);
  3. a slow, read-only UI walk of the item screen.
This module implements (2) and the CSV shape used by (1). Option (3) lives in
`ui_collector.py` and is deliberately not automated yet: it must be driven on
the real machine first.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Dict, List, Optional

from ..parsing.normalize import strip_control
from .store import CatalogItem, CatalogStore
from .xlsx import XlsxError, rows as sheet_rows

# header aliases, Arabic and English, as they appear in a copied grid
FIELD_ALIASES: Dict[str, List[str]] = {
    "code": ["code", "item code", "كود", "كود الصنف", "رقم الصنف", "الكود"],
    "name_en": ["name", "item name", "description", "اسم الصنف", "الصنف",
                "الاسم", "name en"],
    "name_ar": ["arabic name", "اسم عربي", "الاسم العربي", "name ar"],
    "strength": ["strength", "التركيز"],
    "form": ["form", "dosage form", "الشكل الدوائي", "النوع"],
    "pack_size": ["pack", "pack size", "حجم العبوة", "الوحدات بالعبوة"],
    "supplier": ["supplier", "المورد", "المصنع"],
    "sell_price": ["sell price", "price", "سعر البيع", "السعر", "سعر الجمهور"],
    "cost_price": ["cost", "cost price", "سعر التكلفة", "التكلفة"],
    "qty_on_hand": ["qty", "quantity", "on hand", "الكمية", "الرصيد"],
    "barcodes": ["barcode", "barcodes", "باركود", "الباركود"],
}


def _norm(h: str) -> str:
    return (h or "").strip().lower().replace("_", " ")


def map_headers(headers: List[str]) -> Dict[str, str]:
    """Map the CSV's own header names onto our field names.

    Exact matches win first, then word-boundary containment, so a "barcode"
    column is never mistaken for the "code" column.
    """
    out: Dict[str, str] = {}
    taken: set[str] = set()

    def assign(field: str, header: str) -> None:
        out[field] = header
        taken.add(header)

    # pass 1: exact matches
    for h in headers:
        nh = _norm(h)
        for field, aliases in FIELD_ALIASES.items():
            if field in out:
                continue
            if any(nh == _norm(a) for a in aliases):
                assign(field, h)
                break
    # pass 2: containment on whole words
    for h in headers:
        if h in taken:
            continue
        nh = _norm(h)
        best = (0, "")
        for field, aliases in FIELD_ALIASES.items():
            if field in out:
                continue
            for a in aliases:
                na = _norm(a)
                if na and re.search(r"(?<!\w)" + re.escape(na) + r"(?!\w)", nh):
                    if len(na) > best[0]:
                        best = (len(na), field)
        if best[1]:
            assign(best[1], h)
    return out


def _num(v: Optional[str]) -> Optional[float]:
    if v is None or str(v).strip() == "":
        return None
    try:
        return float(str(v).replace(",", "").strip())
    except ValueError:
        return None


def import_csv(store: CatalogStore, path: str | Path,
               delimiter: Optional[str] = None) -> Dict[str, int]:
    p = Path(path)
    raw = p.read_text(encoding="utf-8-sig", errors="replace")
    if delimiter is None:
        delimiter = "\t" if raw.count("\t") > raw.count(",") else ","
    rows = list(csv.DictReader(raw.splitlines(), delimiter=delimiter))
    return import_dicts(store, rows)


def import_xlsx(store: CatalogStore, path: str | Path) -> Dict[str, int]:
    """Import the first sheet of the workbook his Excel export produced.

    Book1.xlsx is what Pharma Fly's report writes, so this is the file he
    already has: no Save As, no conversion step on the pharmacy PC.
    """
    try:
        table = sheet_rows(path)
    except XlsxError as exc:
        raise ValueError(str(exc))
    if not table:
        return {"imported": 0, "skipped": 0}
    # a report often prints a title and a date above the table, so the header is
    # the first row that actually maps an item column, not simply the first row
    start = 0
    for i, line in enumerate(table[:20]):
        header = [strip_control(h).strip() for h in line]
        mapping = map_headers(header)
        if "code" in mapping or "name_en" in mapping:
            start = i
            break
    header = [strip_control(h).strip() for h in table[start]]
    rows = [dict(zip(header, [strip_control(c) for c in line]))
            for line in table[start + 1:]]
    return import_dicts(store, rows)


def import_dicts(store: CatalogStore, rows: List[Dict[str, str]]) -> Dict[str, int]:
    """One code path for every file shape: header mapping, then the rows."""
    if not rows:
        return {"imported": 0, "skipped": 0}
    mapping = map_headers(list(rows[0].keys()))
    if "code" not in mapping and "name_en" not in mapping:
        raise ValueError(
            "could not recognise the item columns; expected at least a code or "
            "name column. Found: " + ", ".join(list(rows[0].keys())[:8]))

    imported = skipped = 0
    for r in rows:
        # his export writes U+200F after every barcode and inside the stock
        # cell; a stored code or barcode must be the digits and nothing else
        code = strip_control(r.get(mapping.get("code", ""), "") or "").strip()
        name = strip_control(r.get(mapping.get("name_en", ""), "") or "").strip()
        if not code and not name:
            skipped += 1
            continue
        if not code:
            code = f"NOCODE-{imported + 1:05d}"
        pack = _num(r.get(mapping.get("pack_size", "")))
        bcs = (r.get(mapping.get("barcodes", ""), "") or "").replace(";", ",")
        # his export writes a zero or a dash in the barcode cell for "none"
        bcs = ",".join(b for b in bcs.split(",")
                       if strip_control(b).strip().lower()
                       not in ("", "0", "-", "none"))
        item = CatalogItem(
            code=code,
            name_en=name,
            name_ar=(r.get(mapping.get("name_ar", ""), "") or "").strip(),
            strength=(r.get(mapping.get("strength", ""), "") or "").strip(),
            form=(r.get(mapping.get("form", ""), "") or "").strip(),
            pack_size=int(pack) if pack else None,
            supplier=(r.get(mapping.get("supplier", ""), "") or "").strip(),
            sell_price=_num(r.get(mapping.get("sell_price", ""))),
            cost_price=_num(r.get(mapping.get("cost_price", ""))),
            qty_on_hand=_num(r.get(mapping.get("qty_on_hand", ""))),
            barcodes=[strip_control(b).strip() for b in bcs.split(",")
                      if strip_control(b).strip()],
        )
        store.upsert_item(item, commit=False)
        imported += 1
    # one transaction for the whole file. A commit per row cost about 42 ms per
    # row on Windows, 26 minutes for his 36,772-row catalog, and the first
    # launch looked frozen for all of it.
    store.commit()
    return {"imported": imported, "skipped": skipped, "mapped": mapping}
