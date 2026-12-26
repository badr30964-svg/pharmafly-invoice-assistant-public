"""Where the packaged app reads its assets and writes its own files.

The pharmacy PC runs the frozen exe; the dev machine runs from a source
checkout. Both go through here so nothing else has to know which one it is.

Nothing in this module touches Pharma Fly: it only decides where *our* files
live, and on the frozen build that is a folder under %LOCALAPPDATA%.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_NAME = "PharmaFlyAssistant"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def bundle_dir(frozen: bool | None = None, meipass: str | None = None,
               executable: str | None = None) -> Path:
    """Read-only assets: the PyInstaller bundle, or the source checkout."""
    frozen = is_frozen() if frozen is None else frozen
    if frozen:
        mp = meipass if meipass is not None else getattr(sys, "_MEIPASS", None)
        if mp:
            return Path(mp)
        return Path(executable or sys.executable).parent
    return Path(__file__).resolve().parents[2]


def _writable(directory: Path) -> bool:
    """Can this process actually create a file here? A probe, not a guess."""
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / ".pf-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def _inside_temp(path: Path) -> bool:
    """A one-file exe unpacked from a zip runs from a temp folder that is wiped."""
    import tempfile
    try:
        root = Path(tempfile.gettempdir()).resolve()
        target = path.resolve()
    except OSError:
        return False
    return target == root or root in target.parents


def app_dir(frozen: bool | None = None, localappdata: str | None = None,
            executable: str | None = None, platform: str | None = None) -> Path:
    """Writable folder for our own data, logs and the imported catalog.

    Next to the program first: the catalogue is 37k items and he should not have
    to import it twice, nor wonder where it went. A folder he cannot write to
    (Program Files, a read-only stick) falls back to %LOCALAPPDATA%, which is
    still persistent; a run straight out of a zip's temp folder falls back the
    same way, because anything written there is gone by the next launch.
    """
    frozen = is_frozen() if frozen is None else frozen
    if not frozen:
        return Path(__file__).resolve().parents[2]
    exe_dir = Path(executable or sys.executable).parent
    plat = platform if platform is not None else sys.platform
    if plat.startswith("win"):
        if not _inside_temp(exe_dir) and _writable(exe_dir):
            return exe_dir
        base = localappdata if localappdata is not None else os.environ.get("LOCALAPPDATA")
        if base:
            # %LOCALAPPDATA% is the last persistent place we know of; probing it
            # here would only turn a path we cannot test into a different path
            return Path(base) / APP_NAME
    return exe_dir / APP_NAME


def bundled_tesseract(bundle: Path) -> Path | None:
    exe = bundle / "tesseract" / "tesseract.exe"
    return exe if exe.exists() else None


def bundled_tessdata(bundle: Path) -> Path | None:
    d = bundle / "tessdata"
    if d.is_dir() and any(d.glob("*.traineddata")):
        return d
    return None


def config_path(app: Path, frozen: bool | None = None) -> Path:
    """The editable config: next to the data when frozen, in config/ in a checkout."""
    frozen = is_frozen() if frozen is None else frozen
    return app / "config.json" if frozen else app / "config" / "config.json"


def seed_files(app: Path, bundle: Path) -> list[str]:
    """Copy the bundled config and data files into the writable folder once."""
    copied: list[str] = []
    example = bundle / "config" / "config.example.json"
    target = config_path(app)
    target.parent.mkdir(parents=True, exist_ok=True)
    if example.exists() and not target.exists():
        shutil.copyfile(example, target)
        copied.append(str(target))
    src_data = bundle / "data"
    if src_data.is_dir():
        dst_data = app / "data"
        dst_data.mkdir(parents=True, exist_ok=True)
        for item in src_data.iterdir():
            if item.is_file() and item.suffix.lower() in {".json", ".csv"}:
                out = dst_data / item.name
                if not out.exists():
                    shutil.copyfile(item, out)
                    copied.append(str(out))
    return copied


def env_overrides(app: Path, bundle: Path) -> dict[str, str]:
    """Environment the rest of the code reads, pointed at our own folders."""
    env = {
        "PF_DATA_ROOT": str(app / "data" / "runtime"),
        "PF_OCR_ENGINE": os.environ.get("PF_OCR_ENGINE") or "tesseract",
    }
    profiles = bundle / "data" / "profiles"
    if profiles.is_dir() and any(profiles.glob("*.json")):
        env["PF_PROFILES_DIR"] = str(profiles)
    td = bundled_tessdata(bundle)
    if td is not None:
        env["PF_TESSDATA_DIR"] = str(td)
        env["TESSDATA_PREFIX"] = str(td)
    return env
