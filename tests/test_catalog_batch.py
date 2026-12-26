"""The catalog import must be one transaction, not one per row.

Measured on the Windows runner: a commit per row cost about 42 ms per row,
25 min 51 s for his 36,772-row catalog, and the first launch sat on a window
that looked frozen for all of it. These tests pin the shape of the fix.
"""
import csv
import sqlite3

from pharmafly_assistant.catalog.importer import import_csv
from pharmafly_assistant.catalog.store import CatalogItem, CatalogStore


class _CountingConn:
    """Delegates to the real connection and counts commit() calls."""

    def __init__(self, conn):
        self._conn = conn
        self.commits = 0

    def commit(self):
        self.commits += 1
        return self._conn.commit()

    def __getattr__(self, name):
        return getattr(self._conn, name)


def _write_csv(tmp_path, rows):
    path = tmp_path / "catalog.csv"
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["code", "name_en", "barcode"])
        for row in rows:
            writer.writerow(row)
    return path


def test_import_commits_once_for_the_whole_file(tmp_path):
    path = _write_csv(
        tmp_path, [[f"C{i}", f"ITEM {i}", f"6221{i:07d}"] for i in range(50)])
    with CatalogStore(tmp_path / "catalog.sqlite3") as store:
        counter = _CountingConn(store.conn)
        store.conn = counter
        stats = import_csv(store, path)
        assert counter.commits == 1, f"expected one commit, got {counter.commits}"
        assert stats["imported"] == 50
        assert store.count() == 50
        assert store.barcode_count() == 50


def test_imported_rows_are_visible_to_another_connection(tmp_path):
    db = tmp_path / "catalog.sqlite3"
    path = _write_csv(tmp_path, [["A1", "AMOXIL 500MG", "6221001"]])
    with CatalogStore(db) as store:
        import_csv(store, path)
    other = sqlite3.connect(str(db))
    try:
        assert other.execute("SELECT count(*) FROM items").fetchone()[0] == 1
        assert other.execute("SELECT count(*) FROM barcodes").fetchone()[0] == 1
    finally:
        other.close()


def test_single_upsert_still_commits_by_default(tmp_path):
    db = tmp_path / "catalog.sqlite3"
    with CatalogStore(db) as store:
        store.upsert_item(CatalogItem(code="Z9", name_en="ZINC 20MG",
                                      barcodes=["6221999"]))
    other = sqlite3.connect(str(db))
    try:
        assert other.execute("SELECT name_en FROM items WHERE code='Z9'").fetchone()[0] \
            == "ZINC 20MG"
    finally:
        other.close()


def test_uncommitted_import_leaves_nothing_behind(tmp_path):
    """A bulk caller that never commits must not leave a half-written catalog."""
    db = tmp_path / "catalog.sqlite3"
    with CatalogStore(db) as store:
        store.upsert_item(CatalogItem(code="Q1", name_en="QUININE"), commit=False)
    other = sqlite3.connect(str(db))
    try:
        assert other.execute("SELECT count(*) FROM items").fetchone()[0] == 0
    finally:
        other.close()
