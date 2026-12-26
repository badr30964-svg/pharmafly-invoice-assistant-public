"""Rebuild the local catalogue, from his export or from Pharma Fly's own table.

Every rebuild goes into a staging file and is swapped in at the end: a catalogue
that was half-written when the laptop slept must never be the one the next
launch trusts, and a refresh that removed items must not leave the old ones
behind. Pharma Fly's side is only ever read (see `pharmafly_db`).
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Optional

from .importer import import_csv, import_xlsx
from .store import CatalogItem, CatalogStore
from ..parsing.normalize import strip_control

# what a Pharma Fly item row must supply to be usable on an invoice line
_ROLE_SQL = {
    "code": "[{col}]",
    "name": "[{col}]",
    "sell_price": "[{col}]",
    "cost_price": "[{col}]",
    "barcode": "[{col}]",
    "supplier": "[{col}]",
}


def _swap_in(staging: Path, db: Path) -> None:
    db.parent.mkdir(parents=True, exist_ok=True)
    os.replace(staging, db)


def _staging(db: Path) -> Path:
    staging = db.with_name(db.name + ".importing")
    for leftover in (staging, Path(str(staging) + "-journal"), Path(str(staging) + "-wal")):
        try:
            leftover.unlink()
        except OSError:
            pass
    return staging


def rebuild_from_file(db: str | Path, source: str | Path,
                      delimiter: Optional[str] = None) -> Dict[str, Any]:
    """Import a CSV or the workbook his Reports menu writes, then swap it in."""
    db = Path(db)
    staging = _staging(db)
    src = Path(source)
    with CatalogStore(staging) as store:
        if src.suffix.lower() in (".xlsx", ".xlsm"):
            stats = import_xlsx(store, src)
        else:
            stats = import_csv(store, src, delimiter)
        items, barcodes = store.count(), store.barcode_count()
    _swap_in(staging, db)
    return {"items": items, "barcodes": barcodes,
            "imported": stats.get("imported", 0),
            "skipped": stats.get("skipped", 0), "source": src.name}


def item_select(candidate: Dict[str, Any]) -> str:
    """The SELECT for one discovered table: the roles it actually has.

    Only columns the database itself reported are named, so a table with no
    barcode column is read with four columns instead of failing.
    """
    columns = candidate.get("columns") or {}
    picks = [f"{_ROLE_SQL[role].format(col=col)} AS {role}"
             for role, col in columns.items() if role in _ROLE_SQL]
    if not picks:
        raise ValueError("no usable columns")
    table = f"[{candidate['schema']}].[{candidate['table']}]"
    return f"SELECT {', '.join(picks)} FROM {table}"


def rebuild_from_pharmafly(db: str | Path, conn, candidate: Dict[str, Any],
                           limit: Optional[int] = None) -> Dict[str, Any]:
    """Read the item table once, into a fresh catalogue file.

    `conn` is an open, read-only `pharmafly_db.OdbcConnection`. The SELECT is
    built from the columns the database reported, and goes through the same
    read-only guard as every other statement.
    """
    db = Path(db)
    sql = item_select(candidate)
    if limit:
        sql = sql.replace("SELECT ", f"SELECT TOP {int(limit)} ", 1)
    rows = conn.query(sql)
    staging = _staging(db)
    imported = skipped = 0
    with CatalogStore(staging) as store:
        for row in rows:
            record = dict(zip([c for c in (candidate.get("columns") or {})
                               if c in _ROLE_SQL], row))
            code = strip_control(record.get("code") or "").strip()
            name = strip_control(record.get("name") or "").strip()
            if not code and not name:
                skipped += 1
                continue
            if not code:
                code = f"NOCODE-{imported + 1:05d}"
            barcodes = [strip_control(b).strip()
                        for b in str(record.get("barcode") or "").replace(";", ",").split(",")
                        if strip_control(b).strip().lower() not in ("", "0", "-", "none")]
            store.upsert_item(CatalogItem(
                code=code,
                name_en=name,
                supplier=strip_control(record.get("supplier") or "").strip(),
                sell_price=_num(record.get("sell_price")),
                cost_price=_num(record.get("cost_price")),
                barcodes=barcodes), commit=False)
            imported += 1
        store.commit()
        items, barcodes_count = store.count(), store.barcode_count()
    _swap_in(staging, db)
    return {"items": items, "barcodes": barcodes_count, "imported": imported,
            "skipped": skipped,
            "source": f"{candidate.get('database', '')}.{candidate['table']}"}


def _num(value: Any) -> Optional[float]:
    if value is None or str(value).strip() == "":
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except ValueError:
        return None
