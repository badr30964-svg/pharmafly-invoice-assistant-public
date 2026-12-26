"""Runtime state: when the trial started, and when the program was last seen.

Two stores, so deleting one does not hand out a fresh three days:

  * `%PROGRAMDATA%\\PharmaFlyAssistant\\state.json`
  * `HKCU\\Software\\PharmaFlyAssistant\\state` (a file next to the first one off
    Windows, which is only ever a development machine)

Reads take the earliest `first_run` and the latest `last_seen` across both.
Writes go to both, best effort: on a machine where the program runs as a
standard user the registry store is the one that always accepts a write, and a
store that cannot be written is the known hole in docs/licensing.md section 7,
not a refusal.

The state file is never signed. It is written by the program on the machine, so
a signature there would prove nothing; it is only ever compared against itself,
and the trial's expiry is derived from it on every launch, never stored.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from .licence import format_utc, parse_utc

APP_FOLDER = "PharmaFlyAssistant"
LICENCE_FILE = "licence.json"
STATE_FILE = "state.json"
MIRROR_FILE = "state.mirror.json"
REG_SUBKEY = r"Software\PharmaFlyAssistant\state"

# Automated self-tests point this at a throwaway directory, which must not be
# inside the package: a build that starts the pharmacy's three days has already
# spent them.
DIR_ENV = "PF_LICENCE_DIR"


def data_dir() -> Path:
    """Where the licence file and the state stores live."""
    override = (os.environ.get(DIR_ENV) or "").strip()
    if override:
        return Path(override)
    if sys.platform.startswith("win"):
        base = (os.environ.get("PROGRAMDATA") or "").strip() or r"C:\ProgramData"
        return Path(base) / APP_FOLDER
    return Path.home() / ".pharmafly-assistant"


def licence_path(directory: Optional[Path] = None) -> Path:
    return Path(directory) / LICENCE_FILE if directory else data_dir() / LICENCE_FILE


def state_path(directory: Optional[Path] = None) -> Path:
    return Path(directory) / STATE_FILE if directory else data_dir() / STATE_FILE


def _earliest(values: List[Optional[datetime]]) -> Optional[datetime]:
    known = [v for v in values if v is not None]
    return min(known) if known else None


def _latest(values: List[Optional[datetime]]) -> Optional[datetime]:
    known = [v for v in values if v is not None]
    return max(known) if known else None


@dataclass(frozen=True)
class State:
    first_run_utc: Optional[datetime] = None
    last_seen_utc: Optional[datetime] = None

    @property
    def empty(self) -> bool:
        return self.first_run_utc is None and self.last_seen_utc is None


def _to_record(state: State) -> Dict[str, Any]:
    return {"first_run_utc": format_utc(state.first_run_utc) if state.first_run_utc else None,
            "last_seen_utc": format_utc(state.last_seen_utc) if state.last_seen_utc else None}


def _from_record(record: Any) -> State:
    if not isinstance(record, dict):
        return State()
    try:
        return State(parse_utc(record.get("first_run_utc")),
                     parse_utc(record.get("last_seen_utc")))
    except (ValueError, TypeError):
        return State()                      # a mangled store reads as empty


class FileMirror:
    """The second store as a file: used off Windows, and by the tests."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def read(self) -> State:
        try:
            return _from_record(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return State()

    def write(self, state: State) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        staging = self.path.with_name(self.path.name + ".tmp")
        staging.write_text(json.dumps(_to_record(state), ensure_ascii=False),
                           encoding="utf-8")
        os.replace(staging, self.path)


class RegistryMirror:
    """HKCU\\Software\\PharmaFlyAssistant\\state: writable by any user."""

    def read(self) -> State:
        try:
            import winreg
        except ImportError:                  # pragma: no cover - Windows only
            return State()
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_SUBKEY) as key:
                record = {}
                for name in ("first_run_utc", "last_seen_utc"):
                    try:
                        record[name] = winreg.QueryValueEx(key, name)[0]
                    except OSError:
                        record[name] = None
                return _from_record(record)
        except OSError:
            return State()

    def write(self, state: State) -> None:
        import winreg
        record = _to_record(state)
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, REG_SUBKEY, 0,
                                winreg.KEY_WRITE) as key:
            for name, value in record.items():
                if value:
                    winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)


def default_mirror(directory: Path):
    if (os.environ.get(DIR_ENV) or "").strip():
        # a redirected folder is a throwaway one: both stores stay inside it, so
        # an automated run never writes the machine-wide registry store
        return FileMirror(Path(directory) / MIRROR_FILE)
    if sys.platform.startswith("win"):
        return RegistryMirror()
    return FileMirror(Path(directory) / MIRROR_FILE)


class StateStore:
    """Both stores behind one read and one write."""

    def __init__(self, directory: Path, mirror=None):
        self.directory = Path(directory)
        self.path = self.directory / STATE_FILE
        self.mirror = mirror if mirror is not None else default_mirror(self.directory)

    def read(self) -> State:
        parts = [self._read_file(), self.mirror.read()]
        return State(_earliest([p.first_run_utc for p in parts]),
                     _latest([p.last_seen_utc for p in parts]))

    def write(self, state: State) -> List[str]:
        """Write both stores. Returns the names of the stores that refused."""
        failed: List[str] = []
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            staging = self.path.with_name(self.path.name + ".tmp")
            staging.write_text(json.dumps(_to_record(state), ensure_ascii=False),
                               encoding="utf-8")
            os.replace(staging, self.path)
        except OSError:
            failed.append("file")
        try:
            self.mirror.write(state)
        except Exception:                    # noqa: BLE001 - a store, not a decision
            failed.append("mirror")
        return failed

    def _read_file(self) -> State:
        try:
            return _from_record(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return State()
