"""Folder intake (module 1 of the brief).

Inbox -> Processing -> Review -> Processed / Errors. The original photo is
never deleted; a duplicate photo is recognised by its SHA-256 so the same
invoice cannot be entered twice without a warning.
"""
from __future__ import annotations

import hashlib
import shutil
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp", ".pdf"}


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class IntakeItem:
    path: Path
    sha256: str
    duplicate_of: Optional[str] = None


class FolderIntake:
    """Watch any folder he picks. His folder is read, never written to.

    `processing` is only used by the legacy claim() that moves a file; the
    watcher and the drop/browse paths use `register()`, which leaves the file
    exactly where it is.
    """

    def __init__(self, inbox: Path, processing: Optional[Path], jobs_db: Path,
                 create_inbox: bool = True):
        self.inbox = Path(inbox)
        self.processing = Path(processing) if processing else None
        if create_inbox:
            self.inbox.mkdir(parents=True, exist_ok=True)
        if self.processing:
            self.processing.mkdir(parents=True, exist_ok=True)
        Path(jobs_db).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(jobs_db))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS seen (
                sha256 TEXT PRIMARY KEY,
                path TEXT,
                first_seen TEXT
            );
        """)
        self.conn.commit()

    def scan(self) -> List[IntakeItem]:
        found: List[IntakeItem] = []
        for p in sorted(self.inbox.iterdir()):
            if not p.is_file() or p.suffix.lower() not in IMAGE_SUFFIXES:
                continue
            digest = sha256_of(p)
            row = self.conn.execute("SELECT path FROM seen WHERE sha256 = ?",
                                    (digest,)).fetchone()
            found.append(IntakeItem(path=p, sha256=digest,
                                    duplicate_of=row["path"] if row else None))
        return found

    def inspect(self, path: Path) -> IntakeItem:
        """Hash one file, wherever it is, and say if it was entered before."""
        path = Path(path)
        digest = sha256_of(path)
        row = self.conn.execute("SELECT path FROM seen WHERE sha256 = ?",
                                (digest,)).fetchone()
        return IntakeItem(path=path, sha256=digest,
                          duplicate_of=row["path"] if row else None)

    def register(self, item: IntakeItem) -> Path:
        """Remember the hash and leave the file where he keeps it."""
        self.conn.execute(
            "INSERT OR REPLACE INTO seen (sha256, path, first_seen) VALUES (?,?,?)",
            (item.sha256, str(item.path), datetime.now().isoformat(timespec="seconds")))
        self.conn.commit()
        return item.path

    def claim(self, item: IntakeItem) -> Path:
        """Move the file into Processing and remember its hash."""
        if self.processing is None:
            raise ValueError("claim() moves files; this intake has no Processing folder")
        dest = self.processing / item.path.name
        shutil.move(str(item.path), str(dest))
        self.conn.execute(
            "INSERT OR REPLACE INTO seen (sha256, path, first_seen) VALUES (?,?,?)",
            (item.sha256, str(dest), datetime.now().isoformat(timespec="seconds")))
        self.conn.commit()
        return dest

    def wait_for_new(self, poll_seconds: float = 5.0, callback=None) -> None:
        """Blocking watch loop. Ctrl+C stops it; nothing is deleted."""
        seen_names: set[str] = set()
        while True:
            for item in self.scan():
                if item.path.name in seen_names:
                    continue
                seen_names.add(item.path.name)
                if callback:
                    callback(item)
            time.sleep(poll_seconds)
