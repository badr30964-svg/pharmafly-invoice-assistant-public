"""What the catalogue was built from, so it is re-read only when it changed.

The imported catalogue itself is a SQLite file next to the program. This small
record sits beside it and answers three questions on every launch:

  * is there a catalogue at all, and how many items does it hold;
  * where did it come from (a file he picked, or Pharma Fly's own database);
  * is that source newer than what was imported.

Only the third one is allowed to start an import on its own. It compares the
size and modification time of the source file, never its contents: reading 37k
rows to decide whether to read 37k rows is the cost we are avoiding.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional

STATE_FILE = "catalog_state.json"

ORIGIN_FILE = "file"
ORIGIN_PHARMAFLY = "pharmafly"


@dataclass
class CatalogState:
    source: str = ""
    source_mtime: float = 0.0
    source_size: int = 0
    items: int = 0
    barcodes: int = 0
    imported_at: str = ""
    origin: str = ORIGIN_FILE
    # the Pharma Fly table this came from, once one has been found and used:
    # with this recorded, a refresh is one query and needs no file from him
    db_instance: str = ""
    db_database: str = ""
    db_schema: str = "dbo"
    db_table: str = ""
    db_columns: Dict[str, str] = field(default_factory=dict)

    @property
    def has_db(self) -> bool:
        return bool(self.db_table and self.db_columns.get("code"))

    @property
    def imported_label(self) -> str:
        """`24/12 4:30 م` - short, Arabic, and never raises on a bad value."""
        try:
            when = datetime.fromisoformat(self.imported_at)
        except (TypeError, ValueError):
            return ""
        hour = when.hour % 12 or 12
        suffix = "ص" if when.hour < 12 else "م"
        return f"{when.day}/{when.month} {hour}:{when.minute:02d} {suffix}"

    @property
    def summary_ar(self) -> str:
        """One grey line on the entry screen: loaded, how many, and when."""
        if not self.items:
            return "الكتالوج مش محمّل لسه."
        when = self.imported_label
        tail = f" · آخر تحديث {when}" if when else ""
        return f"الكتالوج محمّل: {self.items:,} صنف{tail}".replace(",", "،")


def state_path(app: str | Path) -> Path:
    return Path(app) / STATE_FILE


def load(app: str | Path) -> CatalogState:
    try:
        raw = json.loads(state_path(app).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return CatalogState()
    if not isinstance(raw, dict):
        return CatalogState()
    known = {f: raw[f] for f in CatalogState.__dataclass_fields__ if f in raw}
    try:
        return CatalogState(**known)
    except TypeError:
        return CatalogState()


def save(app: str | Path, state: CatalogState) -> None:
    path = state_path(app)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        staging = path.with_name(path.name + ".tmp")
        staging.write_text(json.dumps(asdict(state), ensure_ascii=False, indent=1),
                           encoding="utf-8")
        os.replace(staging, path)
    except OSError:
        # a record we could not write costs a re-import, never a failed launch
        pass


def remember_file(app: str | Path, path: str | Path, stats: dict,
                  origin: str = ORIGIN_FILE) -> CatalogState:
    p = Path(path)
    try:
        info = p.stat()
        mtime, size = info.st_mtime, info.st_size
    except OSError:
        mtime, size = 0.0, 0
    state = CatalogState(
        source=str(p),
        source_mtime=mtime,
        source_size=size,
        items=int(stats.get("items") or 0),
        barcodes=int(stats.get("barcodes") or 0),
        imported_at=datetime.now().isoformat(timespec="seconds"),
        origin=origin)
    save(app, state)
    return state


def remember_db(app: str | Path, instance: str, candidate: dict,
                stats: dict) -> CatalogState:
    """Record the Pharma Fly table a refresh read, and what it produced."""
    state = CatalogState(
        source=f"{candidate.get('database', '')}.{candidate.get('table', '')}",
        items=int(stats.get("items") or 0),
        barcodes=int(stats.get("barcodes") or 0),
        imported_at=datetime.now().isoformat(timespec="seconds"),
        origin=ORIGIN_PHARMAFLY,
        db_instance=instance,
        db_database=candidate.get("database", ""),
        db_schema=candidate.get("schema", "dbo"),
        db_table=candidate.get("table", ""),
        db_columns=dict(candidate.get("columns") or {}))
    save(app, state)
    return state


def source_changed(state: CatalogState, path: Optional[str | Path] = None) -> bool:
    """True when the remembered source file is newer than the imported one."""
    target = Path(path) if path else (Path(state.source) if state.source else None)
    if target is None or not state.items:
        return False
    try:
        info = target.stat()
    except OSError:
        return False
    if not info.st_size:
        return False
    return (info.st_size != state.source_size
            or abs(info.st_mtime - state.source_mtime) > 1.0)
