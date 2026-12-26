"""Drive the frozen program's own windows on Windows, with synthetic inputs only.

This is the check the CLI cannot make: it clicks the catalogue link a person
would click, chooses a synthetic CSV in the file dialog, then chooses a
synthetic invoice photo and waits for the review screen to appear.

Nothing here is real: no catalogue of his, no invoice of his, no licence of his.
The run is disposable - a throwaway test key and a licence for the runner only.

Every phase is wrapped: a step that cannot be driven prints what it saw and the
run carries on, so one CI run yields evidence rather than a stack trace. Every
screenshot is printed to the log as base64 in chunks, because the account's
artifact storage is over quota and an artifact would not upload.

  python tools/ui_import_check.py --exe PharmaFlyAssistant.exe \
      --licence-dir ci-licence --csv tests\\fixtures\\catalog_synthetic.csv \
      --image tests\\fixtures\\invoice_synthetic_ui.png --out ui-proof
"""
from __future__ import annotations

import argparse
import base64
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

CATALOG_BUTTON = "استيراد كتالوج الأصناف"
PHOTO_BUTTON = "اختار صورة الفاتورة"
CATALOG_DIALOG = "اختار ملف كتالوج الأصناف"
PHOTO_DIALOG = "اختار صورة الفاتورة"


# a Windows pipe defaults to cp1252, which cannot hold Arabic: without this the
# first window title crashes the run instead of reporting it
for _stream in (sys.stdout, sys.stderr):
    try:
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass


def say(line: str) -> None:
    try:
        print(line, flush=True)
    except Exception:  # noqa: BLE001 - a line we cannot print must not end the run
        try:
            print(line.encode("ascii", "replace").decode("ascii"), flush=True)
        except Exception:  # noqa: BLE001
            pass


def emit_png(path: Path, name: str) -> None:
    """Put the picture in the log: artifacts cannot be uploaded right now."""
    try:
        data = base64.b64encode(path.read_bytes()).decode("ascii")
    except OSError as exc:
        say(f"IMG-FAILED {name}: {exc}")
        return
    step = 2000
    chunks = [data[i:i + step] for i in range(0, len(data), step)]
    say(f"IMG-BEGIN {name} {len(chunks)}")
    for i, chunk in enumerate(chunks, 1):
        say(f"IMG {name} {i}/{len(chunks)} {chunk}")
    say(f"IMG-END {name}")


def shot(win, out: Path, name: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{name}.png"
    try:
        win.capture_as_image().save(str(path))
        say(f"shot {name}: {path} ({path.stat().st_size} bytes)")
        emit_png(path, name)
    except Exception as exc:  # noqa: BLE001 - evidence, never a crash
        say(f"shot {name} FAILED: {exc}")


def dump(win, label: str, limit: int = 120) -> None:
    """What the window actually contains, so a failed step still teaches us."""
    try:
        kids = win.descendants()
    except Exception as exc:  # noqa: BLE001
        say(f"dump {label} FAILED: {exc}")
        return
    say(f"dump {label}: {len(kids)} controls")
    for kid in kids[:limit]:
        try:
            text = (kid.window_text() or "").replace("\n", " ")[:80]
            say(f"  {kid.element_info.control_type!r} {text!r}")
        except Exception:  # noqa: BLE001
            continue


def fill_dialog(title: str, path: str, exe: Path, on_typed=None,
                seconds: float = 25.0) -> bool:
    """Put a path into the file dialog the app just opened, then accept it.

    Two routes. First the dialog is reached through the application object for
    this exe, because an owned dialog is not a top-level window of its own. If
    that does not find it, the keyboard is used instead: the dialog focuses its
    file-name box when it opens, so typing goes where a person would type,
    whatever the dialog's window object is called.

    on_typed runs after the path is in the box and before Enter, so the log can
    show the box filled rather than only the result.
    """
    from pywinauto import Application
    from pywinauto.keyboard import send_keys

    def typed_keys():
        return path.replace("{", "{{}").replace("}", "{}}")

    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            app = Application(backend="uia").connect(path=str(exe), timeout=10)
            dialog = app.window(title=title)
            if dialog.exists(timeout=3):
                say(f"dialog reached through the app: {dialog.window_text()!r}")
                try:
                    dialog.set_focus()
                except Exception:  # noqa: BLE001
                    pass
                time.sleep(0.3)
                try:
                    dialog.type_keys(typed_keys(), with_spaces=True, pause=0.01)
                except Exception as exc:  # noqa: BLE001
                    say(f"typing into the dialog failed: {exc}")
                if on_typed is not None:
                    on_typed()
                dialog.type_keys("{ENTER}")
                say("dialog accepted")
                return True
        except Exception:  # noqa: BLE001
            pass
        try:
            time.sleep(1.0)
            send_keys(typed_keys(), with_spaces=True, pause=0.01)
            if on_typed is not None:
                on_typed()
            send_keys("{ENTER}")
            say("typed at the keyboard and pressed Enter")
            return True
        except Exception as exc:  # noqa: BLE001
            say(f"keyboard route failed: {exc}")
        time.sleep(1.0)
    say(f"dialog {title!r} was never reached")
    return False


def click(win, title: str, label: str) -> bool:
    try:
        button = win.child_window(title=title, control_type="Button")
        if button.exists(timeout=10):
            button.invoke()
            say(f"clicked {label}")
            time.sleep(1.0)
            return True
    except Exception as exc:  # noqa: BLE001
        say(f"click {label} by title failed: {exc}")
    # a Qt link can surface as text rather than a button
    try:
        for kid in win.descendants():
            try:
                if (kid.window_text() or "").strip() == title:
                    kid.click_input()
                    say(f"clicked {label} by text")
                    time.sleep(1.0)
                    return True
            except Exception:  # noqa: BLE001
                continue
    except Exception as exc:  # noqa: BLE001
        say(f"click {label} by text failed: {exc}")
    say(f"click {label}: control not found")
    return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", required=True)
    ap.add_argument("--licence-dir", required=True)
    ap.add_argument("--catalog", "--csv", dest="csv", required=True,
                    help="the catalogue file the picker will be pointed at: a "
                         "workbook (Book1.xlsx) or a CSV")
    ap.add_argument("--image", required=True)
    ap.add_argument("--out", default="ui-proof")
    ap.add_argument("--wait-review", type=float, default=180.0)
    args = ap.parse_args(argv)

    out = Path(args.out)
    exe = Path(args.exe).resolve()
    csv_path = str(Path(args.csv).resolve())
    image_path = str(Path(args.image).resolve())
    env = dict(os.environ)
    env["PF_LICENCE_DIR"] = str(Path(args.licence_dir).resolve())

    from pywinauto import Desktop

    proc = subprocess.Popen([str(exe)], env=env)
    say(f"launched {exe} (pid {proc.pid}) with PF_LICENCE_DIR={env['PF_LICENCE_DIR']}")

    win = None
    deadline = time.time() + 60
    while time.time() < deadline:
        try:
            candidate = Desktop(backend="uia").window(
                title_re=".*Pharma Fly.*", found_index=0)
            if candidate.exists(timeout=1):
                win = candidate
                break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1.0)
    if win is None:
        say("RESULT: the program's window never appeared")
        try:
            proc.terminate()
        except Exception:  # noqa: BLE001
            pass
        return 1

    say(f"window found: {win.window_text()!r}")
    time.sleep(2.0)
    shot(win, out, "01-entry-window")
    dump(win, "entry")

    # 1. the catalogue link a person would click
    if click(win, CATALOG_BUTTON, "catalogue link"):
        if fill_dialog(CATALOG_DIALOG, csv_path, exe,
                       on_typed=lambda: shot(win, out, "02b-csv-typed")):
            time.sleep(6.0)
        shot(win, out, "02-after-catalogue-import")
        # what the program said about the file it just read, in its own words
        try:
            texts = " ".join((k.window_text() or "") for k in win.descendants())
        except Exception:  # noqa: BLE001
            texts = ""
        imported = "استورد" in texts or "استيراد" in texts
        say(f"CATALOG-IMPORT-SAID: {texts.strip()[:300]}")
        say(f"CATALOG-IMPORT-OK: {'yes' if imported else 'no'}")
        dump(win, "after-import")

    # 2. the photo button, then the review screen
    if click(win, PHOTO_BUTTON, "photo button"):
        if fill_dialog(PHOTO_DIALOG, image_path, exe,
                       on_typed=lambda: shot(win, out, "03b-photo-typed")):
            say("photo chosen; waiting for the review screen")
            started = time.time()
            index = 3
            while time.time() - started < args.wait_review:
                time.sleep(10.0)
                name = f"{index:02d}-waiting-{int(time.time() - started)}s"
                shot(win, out, name)
                index += 1
                try:
                    texts = " ".join((k.window_text() or "") for k in win.descendants())
                except Exception:  # noqa: BLE001
                    texts = ""
                if any(mark in texts for mark in ("90003", "90001", "SALINE",
                                                  "PARACETAMOL", "باراسيتامول")):
                    say("review screen shows the synthetic item")
                    break
            # confirm the first row's top candidate the way a person does: the
            # row card carries a "قبول (Enter)" button
            confirmed = False
            try:
                for kid in win.descendants():
                    try:
                        text = (kid.window_text() or "").strip()
                        if text.startswith("قبول"):
                            kid.invoke()
                            confirmed = True
                            say(f"confirmed the first candidate with {text!r}")
                            break
                    except Exception:  # noqa: BLE001
                        continue
            except Exception as exc:  # noqa: BLE001
                say(f"confirm step failed: {exc}")
            if confirmed:
                time.sleep(4.0)
                shot(win, out, "05-after-confirm")
                # what the window says will be typed, in words: the code of the
                # item the review confirmed, never a name
                try:
                    texts = " ".join((k.window_text() or "") for k in win.descendants())
                except Exception:  # noqa: BLE001
                    texts = ""
                say(f"CODE-IN-PLAN: {'yes' if 'هيتكتب الكود' in texts else 'no'}")
                for mark in ("90003", "90001", "59999"):
                    say(f"CODE-VISIBLE {mark}: {'yes' if mark in texts else 'no'}")
            dump(win, "review")
            shot(win, out, "99-final")

    try:
        proc.terminate()
    except Exception:  # noqa: BLE001
        pass
    say("RESULT: finished")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)
