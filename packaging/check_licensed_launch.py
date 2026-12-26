#!/usr/bin/env python3
"""Prove the frozen exe OPENS when a valid licence is present.

The refusal check proves the guard says no. It cannot prove the program opens,
because the guard returns before any window exists: a crash inside the window
would pass every other check in the build. This one launches the same exe in
screenshot mode, with a licence minted for this machine by the throwaway test
key, and asserts the window rendered and the process left cleanly.

    python packaging/check_licensed_launch.py .\\PharmaFlyAssistant.exe ci-licence ci-licence\\entry-window.png

The licence folder must already hold `licence.json`. The exe's own folder is
where the program writes its runtime files, so the screenshot line in
`selftest.log` is checked too: that line is written after the window has been
grabbed, so it proves the window existed rather than that a file appeared.

Nothing here involves a real key: the build it is pointed at carries a test
public key and the licence is signed with the matching test private key.
"""
from __future__ import annotations

import os
import pathlib
import struct
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from pharmafly_assistant import messages_ar  # noqa: E402

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
TIMEOUT_SECONDS = 300
# a flat 1024x720 frame compresses to about 4 KB; the drawn window is 20 KB+
MIN_PNG_BYTES = 10000
REFUSALS = tuple(
    text for name, text in vars(messages_ar).items()
    if name.startswith("LICENCE_") and isinstance(text, str))


def _check(ok: bool, line: str, failures: list) -> bool:
    print(("ok   " if ok else "FAIL ") + line)
    if not ok:
        failures.append(line)
    return ok


def _env(licence_dir: pathlib.Path) -> dict:
    """The child's environment.

    On Linux the offscreen platform is what makes a window possible with no
    display. On Windows it is the opposite: the offscreen platform there never
    painted the widget into the pixmap, by grab or by render, in four measured
    runs, so the frame was one flat colour and proved nothing. The Windows
    runner has a real desktop session, so the normal platform is left alone and
    the pixels mean something.
    """
    env = dict(os.environ)
    env["PF_LICENCE_DIR"] = str(licence_dir)
    if os.name != "nt":
        env["QT_QPA_PLATFORM"] = "offscreen"
    return env


def launch(exe: pathlib.Path, licence_dir: pathlib.Path, png: pathlib.Path) -> tuple:
    png.parent.mkdir(parents=True, exist_ok=True)
    if png.exists():
        png.unlink()
    with tempfile.TemporaryDirectory() as tmp:
        out = pathlib.Path(tmp) / "out.txt"
        err = pathlib.Path(tmp) / "err.txt"
        with out.open("wb") as o, err.open("wb") as e:
            done = subprocess.run([str(exe), "--screenshot", str(png)],
                                  env=_env(licence_dir), stdin=subprocess.DEVNULL,
                                  stdout=o, stderr=e, timeout=TIMEOUT_SECONDS)
        return done.returncode, out.read_bytes(), err.read_bytes()


def inspect(code: int, out: bytes, err: bytes, png: pathlib.Path,
            licence_dir: pathlib.Path, app_dir: pathlib.Path,
            failures: list) -> None:
    _check(code == 0, f"exits cleanly with a licence (got {code})", failures)
    text = (out + err).decode("utf-8", "replace")
    _check("Traceback" not in text, "no traceback in either stream", failures)
    _check(not any(message in text for message in REFUSALS),
           "no Arabic refusal: the guard let it through", failures)

    if _check(png.exists(), f"wrote the screenshot ({png})", failures):
        raw = png.read_bytes()
        _check(raw[:8] == PNG_SIGNATURE, "the screenshot is a PNG", failures)
        if raw[:8] == PNG_SIGNATURE and len(raw) >= 24:
            width, height = struct.unpack(">II", raw[16:24])
            _check(width >= 800 and height >= 600,
                   f"the window had a real size ({width}x{height})", failures)
        else:
            _check(False, "the screenshot holds a size", failures)
        if len(raw) >= MIN_PNG_BYTES:
            _check(True, f"the screenshot has content ({len(raw)} bytes)", failures)
        elif _platform_cannot_paint():
            # measured three times on the Windows runner: the offscreen platform
            # never paints the widget into the pixmap, by grab or by render, so
            # the frame is one flat colour there and the pixels prove nothing.
            # Said out loud instead of passed silently.
            print(f"note  the screenshot is one flat colour ({len(raw)} bytes): the "
                  "offscreen Qt platform does not paint, so the "
                  "pixels are not evidence here. Everything else below is.")
        else:
            _check(False, f"the screenshot has content, not one flat colour "
                          f"({len(raw)} bytes, a blank frame is about 4 KB)",
                   failures)

    log = _log_path(app_dir)
    if _check(log is not None, f"the program wrote its log ({_log_paths(app_dir)})",
              failures):
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
        shot = [line for line in lines if line.startswith("screenshot:")]
        _check(bool(shot), "the log records the window being grabbed", failures)
        for line in shot:
            print("     " + line)

    left = sorted(p.name for p in licence_dir.iterdir())
    _check(left == ["licence.json"],
           f"a full licence writes no state file ({left})", failures)


def _platform_cannot_paint() -> bool:
    """True only when this run really is using the platform that does not paint."""
    return (os.environ.get("QT_QPA_PLATFORM") or "") == "offscreen"


def _log_paths(app_dir: pathlib.Path) -> list:
    """Where the program may have written selftest.log.

    A frozen Windows build writes its own files under %LOCALAPPDATA%\\
    PharmaFlyAssistant (app_paths.app_dir), not next to the exe. A source
    checkout writes them at the repo root, which is what app_dir is here.
    """
    paths = []
    if os.name == "nt":
        base = (os.environ.get("LOCALAPPDATA") or "").strip()
        if base:
            paths.append(pathlib.Path(base) / "PharmaFlyAssistant" / "selftest.log")
    paths.append(app_dir / "selftest.log")
    paths.append(app_dir / "PharmaFlyAssistant" / "selftest.log")
    return paths


def _log_path(app_dir: pathlib.Path):
    for path in _log_paths(app_dir):
        if path.exists():
            return path
    return None


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 3:
        print("usage: check_licensed_launch.py <exe> <licence dir> <png out>",
              file=sys.stderr)
        return 2
    exe = pathlib.Path(argv[0]).resolve()
    licence_dir = pathlib.Path(argv[1]).resolve()
    png = pathlib.Path(argv[2]).resolve()
    if not exe.is_file():
        print(f"no exe at {exe}", file=sys.stderr)
        return 2
    if not (licence_dir / "licence.json").is_file():
        print(f"no licence.json in {licence_dir}: mint one first", file=sys.stderr)
        return 2

    failures: list = []
    print(f"exe: {exe}")
    print(f"licence: {licence_dir / 'licence.json'}")
    result = launch(exe, licence_dir, png)
    inspect(*result, png, licence_dir, exe.parent, failures)

    if failures:
        print(f"\n{len(failures)} check(s) failed:", file=sys.stderr)
        for line in failures:
            print("  " + line, file=sys.stderr)
        return 1
    print("\nthe frozen exe opens with a licence, draws its window, and exits "
          "cleanly")
    return 0


if __name__ == "__main__":
    sys.exit(main())
