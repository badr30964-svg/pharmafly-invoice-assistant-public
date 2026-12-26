#!/usr/bin/env python3
"""Prove the frozen exe starts, refuses without a licence, and says so in Arabic.

This is the only launch of the program anywhere in the build, and it is the only
safe one: with no licence in a throwaway folder the guard refuses before it
writes a state file, so no trial clock starts. Check 5 asserts exactly that.

    python packaging/check_refusal.py .\\PharmaFlyAssistant.exe

Checks, one line each, and every failure is reported at the end:

  1. the process exits non-zero
  2. stderr carries the missing-licence sentence, byte for byte
  3. the sentence is real UTF-8 Arabic, not \\uXXXX escapes. A redirected stream
     on Windows falls back to the locale code page, which cannot hold Arabic, and
     the first Windows build printed escapes here. Only this check runs on the
     platform where that happens.
  4. no traceback anywhere in the output
  5. the throwaway folder holds no licence file and no state file afterwards
  6. the same through a pipe instead of a file, because the two take different
     code paths inside Python

No key, no licence and nothing sensitive is involved: the exe is expected to
refuse, and the folder it is pointed at is a temporary one.
"""
from __future__ import annotations

import os
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from pharmafly_assistant import messages_ar  # noqa: E402

EXPECTED = messages_ar.LICENCE_MISSING_AR
ESCAPES = re.compile(r"\\u0[0-9a-fA-F]{3}")
TIMEOUT_SECONDS = 180


def _env(folder: pathlib.Path) -> dict:
    env = dict(os.environ)
    env["PF_LICENCE_DIR"] = str(folder)
    env["QT_QPA_PLATFORM"] = "offscreen"
    return env


def _check(ok: bool, line: str, failures: list) -> bool:
    print(("ok   " if ok else "FAIL ") + line)
    if not ok:
        failures.append(line)
    return ok


def _decode(raw: bytes) -> str:
    """UTF-8 or nothing: a code-page encoded refusal is a failure, not a warning."""
    return raw.decode("utf-8")


def run_to_files(exe: pathlib.Path, folder: pathlib.Path) -> tuple:
    with tempfile.TemporaryDirectory() as tmp:
        out = pathlib.Path(tmp) / "out.txt"
        err = pathlib.Path(tmp) / "err.txt"
        with out.open("wb") as o, err.open("wb") as e:
            done = subprocess.run([str(exe)], env=_env(folder),
                                  stdin=subprocess.DEVNULL, stdout=o, stderr=e,
                                  timeout=TIMEOUT_SECONDS)
        return done.returncode, out.read_bytes(), err.read_bytes()


def run_to_pipes(exe: pathlib.Path, folder: pathlib.Path) -> tuple:
    done = subprocess.run([str(exe)], env=_env(folder),
                          stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=TIMEOUT_SECONDS)
    return done.returncode, done.stdout, done.stderr


def inspect(code: int, out: bytes, err: bytes, failures: list, where: str) -> None:
    _check(code != 0, f"{where}: exits non-zero (got {code})", failures)
    try:
        text = _decode(err)
    except UnicodeDecodeError as exc:
        _check(False, f"{where}: stderr is UTF-8 ({exc})", failures)
        return
    _check(EXPECTED in text, f"{where}: stderr carries the missing-licence sentence",
           failures)
    _check(not ESCAPES.search(text),
           f"{where}: the sentence is not \\uXXXX escapes", failures)
    _check(any("\u0600" <= ch <= "\u06ff" for ch in text),
           f"{where}: the refusal is Arabic", failures)
    everything = text + _decode(out)
    _check("Traceback" not in everything, f"{where}: no traceback", failures)


def check_folder(folder: pathlib.Path, failures: list) -> None:
    left = sorted(p.name for p in folder.iterdir())
    _check(left == [], f"throwaway folder is still empty after the runs ({left})",
           failures)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("usage: check_refusal.py <path to the frozen exe>", file=sys.stderr)
        return 2
    exe = pathlib.Path(argv[0]).resolve()
    if not exe.is_file():
        print(f"no exe at {exe}", file=sys.stderr)
        return 2

    failures: list = []
    with tempfile.TemporaryDirectory() as box:
        folder = pathlib.Path(box) / "licence-nowhere"
        folder.mkdir()
        print(f"exe: {exe}")
        print(f"licence folder: {folder} (empty on purpose)")
        inspect(*run_to_files(exe, folder), failures, where="file")
        inspect(*run_to_pipes(exe, folder), failures, where="pipe")
        check_folder(folder, failures)

    if failures:
        print(f"\n{len(failures)} check(s) failed:", file=sys.stderr)
        for line in failures:
            print("  " + line, file=sys.stderr)
        return 1
    print("\nthe frozen exe starts, refuses without a licence, and says so in Arabic")
    return 0


if __name__ == "__main__":
    sys.exit(main())
