"""Import a catalogue CSV that he picks himself, on a machine with no Python.

The packaged program ships no catalogue: a pharmacy PC must never receive his
live item list (docs/licensing.md section 9). So the catalogue reaches the
program the same way it reaches anything else here - from a copy of an export
he already has, read once, never from Pharma Fly itself and never from its
database.

Two properties matter and both are tested:

  * a half-written catalogue is never the one the next launch trusts, so the
    import goes into a staging file and is swapped in only after it worked;
  * a file that cannot be read, or holds no items, says so in one Arabic
    sentence instead of leaving an empty catalogue behind.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, Optional

from ..messages_ar import (CATALOG_IMPORT_EMPTY_AR, CATALOG_IMPORT_UNREADABLE_AR)
from .importer import import_csv, import_xlsx
from .store import CatalogStore


class CatalogImportError(Exception):
    """A catalogue file that cannot be used, with the sentence he reads."""

    def __init__(self, message_ar: str, detail: str = ""):
        super().__init__(detail or message_ar)
        self.message_ar = message_ar
        self.detail = detail


XLSX_SUFFIXES = (".xlsx", ".xlsm")


def import_catalog_file(db_path: str | Path, path: str | Path,
                        delimiter: Optional[str] = None) -> Dict[str, object]:
    """Import one catalogue copy into the catalogue, atomically.

    The file is whatever he has: `Book1.xlsx`, the workbook Pharma Fly's Excel
    report writes, or a CSV he made himself. Both reach the same rows, so the
    column mapping and the checks below are shared.

    Returns {"imported", "skipped", "items", "barcodes", "source"}.
    Raises CatalogImportError with an Arabic sentence when the file is missing,
    unreadable, or holds no item at all.
    """
    db = Path(db_path)
    source = Path(path)
    if not source.is_file():
        raise CatalogImportError(CATALOG_IMPORT_UNREADABLE_AR,
                                 f"not a file: {source}")
    is_workbook = source.suffix.lower() in XLSX_SUFFIXES
    if not is_workbook:
        try:
            raw = source.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as exc:
            raise CatalogImportError(CATALOG_IMPORT_UNREADABLE_AR, str(exc))
        if not raw.strip():
            raise CatalogImportError(CATALOG_IMPORT_EMPTY_AR, "empty file")

    db.parent.mkdir(parents=True, exist_ok=True)
    staging = db.with_name(db.name + ".importing")
    if staging.exists():
        staging.unlink()
    try:
        with CatalogStore(staging) as store:
            try:
                stats = (import_xlsx(store, source) if is_workbook
                         else import_csv(store, source, delimiter))
            except ValueError as exc:
                # columns he does not recognise: his export, not our file
                raise CatalogImportError(CATALOG_IMPORT_UNREADABLE_AR, str(exc))
            items, barcodes = store.count(), store.barcode_count()
        if items == 0:
            raise CatalogImportError(CATALOG_IMPORT_EMPTY_AR, "no items imported")
        os.replace(staging, db)
    finally:
        # a failed import leaves no staging file behind for the next launch
        if staging.exists():
            try:
                staging.unlink()
            except OSError:
                pass
    return {"imported": stats["imported"], "skipped": stats.get("skipped", 0),
            "items": items, "barcodes": barcodes, "source": source.name}


def import_catalog_csv(db_path: str | Path, csv_path: str | Path,
                       delimiter: Optional[str] = None) -> Dict[str, object]:
    """Kept for the callers that name a CSV; the file decides how it is read."""
    return import_catalog_file(db_path, csv_path, delimiter)
