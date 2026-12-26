"""Take an image from anywhere on disk, read-only.

Drag and drop, the browse dialog and the watched folder all land here. A path
can be on a USB stick, in Downloads, on a network share. The file is checked and
read; nothing is created, moved or renamed beside it.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Tuple

from .watcher import IMAGE_SUFFIXES

NOT_FOUND_AR = "لم نجد الملف. ربما أُزيلت الذاكرة أو نُقل الملف."
BAD_TYPE_AR = "هذا ليس ملف صورة أو PDF. اختر صورة بصيغة JPG أو PNG أو PDF."
UNREADABLE_AR = "تعذّرت قراءة الملف. تأكد أنه غير مفتوح في برنامج آخر ثم أعد المحاولة."
EMPTY_AR = "الملف فارغ."


def check_source(path) -> Tuple[Optional[Path], str]:
    """(path, "") when usable, else (None, Arabic reason)."""
    if not path:
        return None, NOT_FOUND_AR
    p = Path(str(path))
    try:
        if not p.is_file():
            return None, NOT_FOUND_AR
        if p.suffix.lower() not in IMAGE_SUFFIXES:
            return None, BAD_TYPE_AR
        if p.stat().st_size == 0:
            return None, EMPTY_AR
        with p.open("rb") as fh:
            fh.read(16)
    except OSError:
        return None, UNREADABLE_AR
    return p, ""


def dropped_paths(urls) -> list:
    """Local file paths from a drop event's URLs, in order, files only."""
    out = []
    for u in urls:
        local = u.toLocalFile() if hasattr(u, "toLocalFile") else str(u)
        if local:
            out.append(local)
    return out
