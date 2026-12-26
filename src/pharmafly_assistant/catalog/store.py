"""Local Pharma Fly item catalog (module 7 of the brief).

The catalog is a local SQLite file so matching works with no internet. It is
filled from Pharma Fly itself - never by writing to Pharma Fly's own database.
The safe ways to fill it are in `importer.py` and docs/windows_checklist.md.
"""
from __future__ import annotations

import sqlite3
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

from ..models import CatalogItem  # noqa: F401  (re-exported: older imports use this path)


SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE,
    name_en TEXT DEFAULT '',
    name_ar TEXT DEFAULT '',
    strength TEXT DEFAULT '',
    form TEXT DEFAULT '',
    pack_size INTEGER,
    units_per_pack INTEGER,
    supplier TEXT DEFAULT '',
    sell_price REAL,
    cost_price REAL,
    qty_on_hand REAL,
    tracks_expiry INTEGER DEFAULT 1,
    tax_rate REAL,
    active INTEGER DEFAULT 1,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS barcodes (
    barcode TEXT PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS aliases (
    alias TEXT NOT NULL,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    PRIMARY KEY (alias, item_id)
);
CREATE INDEX IF NOT EXISTS idx_items_name_en ON items(name_en);
CREATE INDEX IF NOT EXISTS idx_items_name_ar ON items(name_ar);
CREATE INDEX IF NOT EXISTS idx_items_code ON items(code);
CREATE INDEX IF NOT EXISTS idx_barcodes_item ON barcodes(item_id);
CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
    name, item_id UNINDEXED, code UNINDEXED, tokenize="unicode61 remove_diacritics 2"
);
"""


class CatalogStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def commit(self) -> None:
        """Commit the open transaction.

        Exists so a bulk caller can write thousands of rows in one transaction
        instead of one commit per row: on Windows a commit costs about 42 ms
        per row (Defender re-scans the growing file), which turned a 36,772-row
        catalog import into a 26-minute window that looked frozen.
        """
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "CatalogStore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def upsert_item(self, item: CatalogItem, commit: bool = True) -> int:
        """Insert or update one item.

        commit=False leaves the transaction open for a bulk caller; the caller
        then calls commit() once. A single caller keeps the default.
        """
        now = datetime.now().isoformat(timespec="seconds")
        cur = self.conn.execute("SELECT id FROM items WHERE code = ?", (item.code,))
        row = cur.fetchone()
        if row:
            item_id = row["id"]
            self.conn.execute(
                """UPDATE items SET name_en=?, name_ar=?, strength=?, form=?,
                   pack_size=?, units_per_pack=?, supplier=?, sell_price=?,
                   cost_price=?, qty_on_hand=?, tracks_expiry=?, tax_rate=?,
                   active=?, updated_at=? WHERE id=?""",
                (item.name_en, item.name_ar, item.strength, item.form,
                 item.pack_size, item.units_per_pack, item.supplier,
                 item.sell_price, item.cost_price, item.qty_on_hand,
                 int(item.tracks_expiry), item.tax_rate, int(item.active),
                 now, item_id))
        else:
            cur = self.conn.execute(
                """INSERT INTO items (code, name_en, name_ar, strength, form,
                   pack_size, units_per_pack, supplier, sell_price, cost_price,
                   qty_on_hand, tracks_expiry, tax_rate, active, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (item.code, item.name_en, item.name_ar, item.strength, item.form,
                 item.pack_size, item.units_per_pack, item.supplier,
                 item.sell_price, item.cost_price, item.qty_on_hand,
                 int(item.tracks_expiry), item.tax_rate, int(item.active), now))
            item_id = int(cur.lastrowid)
        for bc in item.barcodes:
            if bc:
                self.conn.execute(
                    "INSERT OR REPLACE INTO barcodes (barcode, item_id) VALUES (?,?)",
                    (bc, item_id))
        if commit:
            self.conn.commit()
        item.id = item_id
        return item_id

    def add_alias(self, alias: str, item_id: int) -> None:
        if alias.strip():
            self.conn.execute(
                "INSERT OR IGNORE INTO aliases (alias, item_id) VALUES (?,?)",
                (alias.strip(), item_id))
            self.conn.commit()

    def find_by_barcode(self, barcode: str) -> Optional[CatalogItem]:
        row = self.conn.execute(
            """SELECT i.* FROM barcodes b JOIN items i ON i.id = b.item_id
               WHERE b.barcode = ?""", (barcode.strip(),)).fetchone()
        return self._to_item(row) if row else None

    # An item can carry more than one barcode: when a second barcode arrives
    # on an invoice it is added beside the first, on the same item.
    def add_barcode(self, barcode: str, item_id: int) -> str:
        """Attach one barcode to an item.

        Returns "added", "already" (it was already on this item) or
        "conflict:<other item code>" when the barcode belongs to another item.
        A conflict never moves the barcode and never creates an item.
        """
        barcode = (barcode or "").strip()
        if not barcode:
            return "empty"
        row = self.conn.execute(
            """SELECT i.id, i.code FROM barcodes b JOIN items i ON i.id = b.item_id
               WHERE b.barcode = ?""", (barcode,)).fetchone()
        if row is not None:
            if int(row["id"]) == int(item_id):
                return "already"
            return f"conflict:{row['code'] or row['id']}"
        self.conn.execute(
            "INSERT INTO barcodes (barcode, item_id) VALUES (?,?)",
            (barcode, int(item_id)))
        self.conn.commit()
        return "added"

    def attach_barcodes(self, item_id: int, barcodes: Iterable[str]) -> Dict[str, str]:
        return {bc: self.add_barcode(bc, item_id) for bc in barcodes if bc}

    def barcodes_for(self, item_id: int) -> List[str]:
        return [r["barcode"] for r in self.conn.execute(
            "SELECT barcode FROM barcodes WHERE item_id = ? ORDER BY rowid",
            (int(item_id),))]

    def all_items(self, active_only: bool = True) -> List[CatalogItem]:
        q = "SELECT * FROM items"
        if active_only:
            q += " WHERE active = 1"
        rows = self.conn.execute(q).fetchall()
        return [self._to_item(r) for r in rows]

    def search_prefix(self, prefix: str, limit: int = 20) -> List[CatalogItem]:
        """Mirrors the Pharma Fly F2 behaviour: search by the first letters."""
        p = f"{prefix.strip()}%"
        rows = self.conn.execute(
            """SELECT * FROM items WHERE active = 1
               AND (name_en LIKE ? OR name_ar LIKE ? OR code LIKE ?)
               ORDER BY name_en LIMIT ?""", (p, p, p, limit)).fetchall()
        return [self._to_item(r) for r in rows]

    def search_contains(self, fragment: str, limit: int = 20) -> List[CatalogItem]:
        """Free search: the fragment anywhere in the name, the code or a barcode."""
        f = f"%{fragment.strip()}%"
        rows = self.conn.execute(
            """SELECT DISTINCT i.* FROM items i
               LEFT JOIN barcodes b ON b.item_id = i.id
               WHERE i.active = 1
                 AND (i.name_en LIKE ? OR i.name_ar LIKE ? OR i.code LIKE ?
                      OR b.barcode LIKE ?)
               ORDER BY i.name_en LIMIT ?""", (f, f, f, f, limit)).fetchall()
        return [self._to_item(r) for r in rows]

    # -- name index -----------------------------------------------------------
    # Twenty invoice rows against 36,772 catalog items is a scan where an index
    # belongs: walking the table costs seconds per row, a full-text lookup costs
    # milliseconds. The index is built once at import and reused by every page.
    def ensure_name_index(self, force: bool = False) -> int:
        """Build the name index if it is missing. Returns the number of rows in it."""
        cur = self.conn.execute("SELECT count(*) FROM items_fts")
        have = cur.fetchone()[0]
        cur = self.conn.execute("SELECT count(*) FROM items")
        total = cur.fetchone()[0]
        if have and not force and have >= total:
            return have
        self.conn.execute("DELETE FROM items_fts")
        self.conn.execute(
            "INSERT INTO items_fts (name, item_id, code) "
            "SELECT trim(coalesce(name_en,'') || ' ' || coalesce(name_ar,'')), id, code FROM items")
        self.conn.commit()
        return self.conn.execute("SELECT count(*) FROM items_fts").fetchone()[0]

    def candidates(self, name: str, limit: int = 60) -> List[CatalogItem]:
        """The catalog items worth scoring for this printed name.

        Full-text first on the printed words; when that finds nothing, a prefix
        lookup on the longest word, so a name the index does not know still gets
        a fair look instead of being declared new.
        """
        words = [w for w in re.split(r"\W+", name or "") if len(w) > 1][:8]
        if not words:
            return []
        query = " OR ".join(f'"{w}"*' for w in words)
        rows = self.conn.execute(
            "SELECT item_id FROM items_fts WHERE items_fts MATCH ? "
            "ORDER BY bm25(items_fts) LIMIT ?", (query, limit)).fetchall()
        ids = [r[0] for r in rows]
        if not ids:
            return []
        marks = ",".join("?" * len(ids))
        return self.items_by_ids(ids)

    def items_by_ids(self, ids: Sequence[int]) -> List[CatalogItem]:
        if not ids:
            return []
        marks = ",".join("?" * len(ids))
        cur = self.conn.execute(f"SELECT * FROM items WHERE id IN ({marks})", list(ids))
        return [self._to_item(r) for r in cur.fetchall()]

    def count(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) c FROM items").fetchone()["c"])

    def barcode_count(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) c FROM barcodes").fetchone()["c"])

    def _to_item(self, row: sqlite3.Row) -> CatalogItem:
        barcodes = [r["barcode"] for r in self.conn.execute(
            "SELECT barcode FROM barcodes WHERE item_id = ?", (row["id"],))]
        return CatalogItem(
            id=row["id"], code=row["code"] or "", name_en=row["name_en"] or "",
            name_ar=row["name_ar"] or "", strength=row["strength"] or "",
            form=row["form"] or "", pack_size=row["pack_size"],
            units_per_pack=row["units_per_pack"], supplier=row["supplier"] or "",
            sell_price=row["sell_price"], cost_price=row["cost_price"],
            qty_on_hand=row["qty_on_hand"], tracks_expiry=bool(row["tracks_expiry"]),
            tax_rate=row["tax_rate"], active=bool(row["active"]), barcodes=barcodes)


def apply_catalog_updates(store: "CatalogStore", updates: Sequence[dict]) -> Dict[str, str]:
    """Attach barcodes confirmed during review to the items they belong to.

    `updates` comes from an approved review: [{"item_id": 12, "barcodes": [...]}].
    A barcode already owned by another item is reported as a conflict and is
    not moved.
    """
    out: Dict[str, str] = {}
    for upd in updates or []:
        item_id = upd.get("item_id")
        if item_id is None:
            continue
        for bc in upd.get("barcodes") or []:
            out[bc] = store.add_barcode(bc, int(item_id))
    return out
