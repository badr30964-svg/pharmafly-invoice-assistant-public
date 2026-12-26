"""Arabic and English reading data, shipped with the program.

The engine needs two things to read an Arabic invoice: the language argument and
the data for that language. Without the data Tesseract does not fail loudly, it
reads Arabic as Latin junk ("ys ds a . 400 ane 30"), which looks like a bad photo
and is impossible to diagnose from the screen. So the data travels with the
program and is checked before any window opens.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import List, Optional

from .. import app_paths, messages_ar

REQUIRED = ("ara", "eng")


def bundled_dir() -> Path:
    """The reading data that ships inside the package."""
    if app_paths.is_frozen():
        return app_paths.bundle_dir() / "tessdata"
    return Path(__file__).resolve().parent / "tessdata"


def missing(directory: Optional[Path] = None) -> List[str]:
    """Which required languages have no data in this directory."""
    d = Path(directory) if directory else bundled_dir()
    out: List[str] = []
    for lang in REQUIRED:
        if not (d / f"{lang}.traineddata").is_file():
            out.append(lang)
    return out


def check(directory: Optional[Path] = None, executable: Optional[Path] = None) -> Optional[str]:
    """The Arabic sentence to show when the data cannot be read, else None."""
    d = Path(directory) if directory else bundled_dir()
    if missing(d):
        return messages_ar.TESSDATA_MISSING_AR
    if executable is None:
        executable = app_paths.bundled_tesseract(app_paths.bundle_dir())
    # Load each language separately: a combined request can fall back to English
    # when the Arabic data is corrupt. The image is blank and never written.
    probe = b"P5\n64 64\n255\n" + b"\xff" * (64 * 64)
    for language in REQUIRED:
        try:
            result = subprocess.run(
                [str(executable or "tesseract"), "stdin", "stdout", "--tessdata-dir",
                 str(d), "-l", language, "--oem", "1", "--psm", "6"],
                input=probe, capture_output=True, timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
        except (OSError, subprocess.SubprocessError):
            return messages_ar.TESSDATA_MISSING_AR
        if result.returncode:
            return messages_ar.TESSDATA_MISSING_AR
    return None


def apply_to_environment(directory: Optional[Path] = None) -> None:
    """Point Tesseract at the bundled data, unless the caller already did."""
    d = Path(directory) if directory else bundled_dir()
    if d.is_dir():
        os.environ["TESSDATA_PREFIX"] = str(d)
