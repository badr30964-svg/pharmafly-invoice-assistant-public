#!/usr/bin/env python3
"""Packaged entry point: double-click opens an Arabic window, no terminal.

  PharmaFlyAssistant.exe                  the window
  PharmaFlyAssistant.exe --selftest       check the bundle (Tesseract, engines)
  PharmaFlyAssistant.exe --process IMG    read one photo, no window
  PharmaFlyAssistant.exe --screenshot F   draw the window to a PNG and exit
  PharmaFlyAssistant.exe --import-catalog FILE       load a catalogue copy
                                                    (Book1.xlsx or a CSV)

Every one of those paths needs a valid licence file for this machine, checked
before anything else happens: there is no flag, argument or mode here that runs
without one, and none that prints a machine fingerprint. A refusal is one Arabic
sentence and a clean non-zero exit, never a traceback.

The program only ever types into Pharma Fly's own screens after review. It
never writes a Pharma Fly file, database or setting.
"""
from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
_SRC = ROOT / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from pharmafly_assistant import app_paths  # noqa: E402

# the licence decision for this run, kept for the heartbeat in gui()
_DECISION = None


def _refuse(message: str) -> int:
    """One Arabic sentence, then a clean non-zero exit. Never a traceback."""
    stream = sys.stderr if sys.stderr is not None else sys.stdout
    if stream is not None:
        try:
            # a pipe or a file on Windows defaults to the locale code page, which
            # cannot hold Arabic and prints \uXXXX escapes instead of the sentence
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
        try:
            print(message, file=stream)
        except Exception:
            pass
    if sys.stdout is None:
        # a windowed exe has no console: a printed line would reach nobody. One
        # box, one Arabic sentence, one Arabic button, then the process exits.
        try:
            from pharmafly_assistant.review.qt_compat import QtWidgets
            app = (QtWidgets.QApplication.instance()
                   or QtWidgets.QApplication(sys.argv[:1]))
            box = QtWidgets.QMessageBox()
            box.setIcon(QtWidgets.QMessageBox.Critical)
            box.setWindowTitle("الترخيص")
            box.setText(message)
            box.addButton("موافق", QtWidgets.QMessageBox.AcceptRole)
            box.exec_() if hasattr(box, "exec_") else box.exec()
            del app
        except Exception:
            pass
    return 1


def _licence_refusal(argv) -> "int | None":
    """The first thing main() does. None means this machine may run the program.

    A diagnostic run (--selftest, --screenshot) needs the licence just the same,
    but it does not start or move the trial clock: checking a machine must not
    spend the pharmacy's three days.
    """
    global _DECISION
    from pharmafly_assistant.licensing import guard
    diagnostic = bool({"--selftest", "--screenshot", "--find-pharmafly-db",
                       "--catalogue-from-pharmafly"} & set(argv))
    _DECISION = guard.check(write_state=not diagnostic)
    if _DECISION.ok:
        return None
    return _refuse(_DECISION.message_ar)


def read_failure_message(exc) -> str:
    """The sentence he reads when a photo does not come back as an invoice.

    As specific as the failure allows: a file that is not an image, a page whose
    table was not found, a supplier we do not know, and a page that is a price
    list each say something he can act on. Only a failure we cannot name falls
    back to the generic sentence.
    """
    from pharmafly_assistant import messages_ar as msgs

    message = getattr(exc, "message_ar", "") or ""
    if message:
        return message
    if isinstance(exc, ValueError) and "cannot read image" in str(exc):
        return msgs.IMAGE_UNREADABLE_AR
    return msgs.READ_FAILED_AR


def _configure() -> tuple[Path, Path]:
    """Point every path at our own folders and at the bundled Tesseract."""
    bundle = app_paths.bundle_dir()
    app = app_paths.app_dir()
    app.mkdir(parents=True, exist_ok=True)
    app_paths.seed_files(app, bundle)
    os.environ.update(app_paths.env_overrides(app, bundle))
    cmd = app_paths.bundled_tesseract(bundle)
    if cmd is not None:
        try:
            import pytesseract
            pytesseract.pytesseract.tesseract_cmd = str(cmd)
        except Exception:
            pass
    return app, bundle


def _settings(app: Path):
    from pharmafly_assistant.config import load_settings
    return load_settings(app_paths.config_path(app), project_root=app)


def _say(app: Path, line: str) -> None:
    """Print when there is a console, and always append to selftest.log."""
    try:
        with open(app / "selftest.log", "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass
    stream = sys.stdout
    if stream is not None:
        try:
            print(line)
        except Exception:
            pass


def selftest() -> int:
    app, bundle = _configure()
    log = app / "selftest.log"
    if log.exists():
        log.unlink()
    _say(app, f"python: {sys.version.split()[0]} ({sys.platform})")
    _say(app, f"app dir: {app}")
    _say(app, f"bundle dir: {bundle}")
    _say(app, f"bundled tesseract: {app_paths.bundled_tesseract(bundle)}")
    _say(app, f"bundled tessdata: {app_paths.bundled_tessdata(bundle)}")
    settings = _settings(app)
    ok = True
    try:
        import pytesseract
        _say(app, f"tesseract version: {pytesseract.get_tesseract_version()}")
    except Exception as exc:
        ok = False
        _say(app, f"tesseract FAILED: {exc}")
    try:
        # an invoice read with no Arabic data comes back as nothing at all, and
        # "no lines" is indistinguishable from "bad photo" unless we say so
        import pytesseract
        langs = set(pytesseract.get_languages(config=""))
        _say(app, f"tesseract languages: {sorted(langs)}")
        if "ara" not in langs:
            ok = False
            _say(app, "Arabic data missing (ara.traineddata): Arabic invoices "
                      "would read as nothing")
    except Exception:
        ok = False
        _say(app, "language check FAILED:\n" + traceback.format_exc())
    try:
        from pharmafly_assistant.ocr.registry import engine_report
        report = engine_report(settings)
        for name, info in report.items():
            _say(app, f"engine {name}: available={info.get('available')} "
                      f"{info.get('why') or ''}".rstrip())
        ok = ok and bool(report.get("tesseract", {}).get("available"))
    except Exception:
        ok = False
        _say(app, "engine_report FAILED:\n" + traceback.format_exc())
    try:
        from pharmafly_assistant.review import qt_compat
        _say(app, f"qt backend: {qt_compat.QT_API} {qt_compat.QT_NOTE}".rstrip())
    except Exception as exc:
        ok = False
        _say(app, f"qt FAILED: {exc}")
    try:
        info = ensure_catalog(app, settings)
        _say(app, f"catalog: {info.get('items')} items, "
                  f"{info.get('barcodes')} barcodes "
                  f"(imported {info.get('imported')} from {info.get('source', '-')})")
        if not info.get("items"):
            ok = False
            _say(app, "catalog is empty: " + str(info.get("error", "")))
    except Exception:
        ok = False
        _say(app, "catalog FAILED:\n" + traceback.format_exc())
    _say(app, "RESULT: " + ("OK" if ok else "FAILED"))
    return 0 if ok else 1


def process_once(image: str) -> int:
    app, _bundle = _configure()
    settings = _settings(app)
    from pharmafly_assistant.logging_setup import log_failure, setup_logging
    from pharmafly_assistant.bootstrap import process_file
    setup_logging(settings.logs_dir)
    try:
        res = process_file(image, settings)
    except Exception as exc:
        log_failure("process_once", exc)
        raise
    _say(app, f"job {res.job_id}: {len(res.invoice.items)} items, "
              f"{len(res.validation.blocking)} blocking, "
              f"{len(res.validation.warnings)} warnings")
    _say(app, f"review file: {res.review_json}")
    return 0


def import_catalog(path: str, delimiter: str | None = None) -> int:
    """Load a catalogue copy he picked (Book1.xlsx or CSV), with no Python.

    The copy is his own export; Pharma Fly and its database are never touched.
    A file we cannot use is one Arabic sentence and a non-zero exit, the same
    shape as every other refusal here.
    """
    app, _bundle = _configure()
    settings = _settings(app)
    from pharmafly_assistant.catalog.entry_import import (CatalogImportError,
                                                          import_catalog_file)
    from pharmafly_assistant.messages_ar import CATALOG_IMPORT_OK_AR
    try:
        stats = import_catalog_file(settings.catalog_db, path, delimiter)
    except CatalogImportError as exc:
        return _refuse(exc.message_ar)
    _say(app, CATALOG_IMPORT_OK_AR.format(**stats))
    return 0


def catalog_status(app: Path, settings) -> dict:
    """What the entry screen says about the catalogue, importing nothing.

    Called on every launch: counting rows in our own SQLite file costs
    milliseconds, and it is the only way the screen can say "loaded, 36,772
    items" instead of asking him to import a catalogue he already has.
    """
    from pharmafly_assistant.catalog import state as cat_state
    from pharmafly_assistant.catalog.store import CatalogStore

    state = cat_state.load(app)
    db = Path(settings.catalog_db)
    items = barcodes = 0
    if db.exists():
        try:
            with CatalogStore(db) as store:
                items, barcodes = store.count(), store.barcode_count()
        except Exception:
            items = 0
    if items:
        state.items = items
        state.barcodes = barcodes
    return {"items": items, "barcodes": barcodes, "state": state,
            "text_ar": state.summary_ar if items else "الكتالوج مش محمّل لسه."}


def ensure_catalog(app: Path, settings) -> dict:
    """Make sure a catalogue is there, and re-read it only when it changed.

    The catalogue lives next to the program (see app_paths.app_dir) and the
    record beside it remembers where it came from. A launch with a catalogue
    already in place imports nothing: it is re-read only when the source file
    it came from has been rewritten since, which is what a fresh Reports export
    does. Pharma Fly's own table, once found, replaces the file as the source.
    """
    from pharmafly_assistant.catalog import state as cat_state
    from pharmafly_assistant.catalog.refresh import rebuild_from_file

    db = Path(settings.catalog_db)
    status = catalog_status(app, settings)
    state = status["state"]
    if status["items"]:
        if state.origin == cat_state.ORIGIN_FILE and cat_state.source_changed(state):
            try:
                stats = rebuild_from_file(db, state.source)
                state = cat_state.remember_file(app, state.source, stats)
                return {**stats, "refreshed": True, "items": state.items,
                        "barcodes": state.barcodes}
            except Exception as exc:
                # a file that is half-written or open in Excel must not empty a
                # catalogue that already works: keep what we have and say so
                _say(app, f"catalog refresh skipped: {type(exc).__name__}: {exc}")
        return {"items": status["items"], "barcodes": status["barcodes"],
                "imported": 0, "refreshed": False,
                "source": state.source or db.name}

    source = app / "data" / "catalog_full.csv"
    if not source.exists():
        candidates = sorted((app / "data").glob("catalog*.csv"))
        if not candidates:
            return {"items": 0, "barcodes": 0, "imported": 0, "refreshed": False,
                    "error": f"no catalog CSV under {app / 'data'}"}
        source = candidates[0]
    stats = rebuild_from_file(db, source)
    state = cat_state.remember_file(app, source, stats)
    return {**stats, "refreshed": False}


def find_pharmafly_db(app: Path | None = None) -> int:
    """What is reachable on this machine, written to selftest.log.

    Nothing is imported and nothing is written on Pharma Fly's side: this is
    the one run that turns "read the item list from the database" into facts -
    which instance answered, which databases it holds, and which tables look
    like the item list, with the columns that make them look that way.
    """
    app = app or _configure()[0]
    from pharmafly_assistant import pharmafly_db

    _say(app, "pharma fly database discovery")
    try:
        report = pharmafly_db.discover(log=lambda line: _say(app, line))
    except Exception as exc:
        _say(app, f"discovery FAILED: {type(exc).__name__}: {exc}")
        return 1
    _say(app, "odbc drivers: " + (", ".join(report["drivers"]) or "none reported"))
    found = report.get("candidates") or []
    if not found:
        _say(app, "no item table found")
        return 1
    for cand in found[:5]:
        cols = ", ".join(f"{role}={col}" for role, col in (cand["columns"] or {}).items())
        _say(app, f"candidate: {cand.get('instance')}/{cand.get('database')}"
                  f".{cand['schema']}.{cand['table']} score={cand['score']} ({cols})")
    best = found[0]
    _say(app, "best: " + str(best))
    # record it, import nothing: the entry screen then offers the refresh, and
    # a click does the read. Discovery alone must not spend two minutes of his
    # time on an import he did not ask for.
    from pharmafly_assistant.catalog import state as cat_state
    state = cat_state.load(app)
    state.db_instance = best.get("instance", "")
    state.db_database = best.get("database", "")
    state.db_schema = best.get("schema", "dbo")
    state.db_table = best.get("table", "")
    state.db_columns = dict(best.get("columns") or {})
    cat_state.save(app, state)
    _say(app, f"recorded: {state.db_instance}/{state.db_database}.{state.db_table}")
    return 0


def catalogue_from_pharmafly(app: Path, settings, candidate: dict | None = None) -> dict:
    """Read the item list straight out of Pharma Fly's own table, read-only.

    With no candidate given, the best table found by discovery is used. The
    query is a single SELECT built from the columns the database reported, and
    the connection is opened with autocommit off and only ever rolled back.
    """
    from pharmafly_assistant import pharmafly_db
    from pharmafly_assistant.catalog import state as cat_state
    from pharmafly_assistant.catalog.refresh import rebuild_from_pharmafly

    state = cat_state.load(app)
    if candidate is None:
        if state.has_db:
            candidate = {"instance": state.db_instance, "database": state.db_database,
                         "schema": state.db_schema, "table": state.db_table,
                         "columns": dict(state.db_columns)}
        else:
            report = pharmafly_db.discover()
            found = report.get("candidates") or []
            if not found:
                raise pharmafly_db.DbError(
                    "مش لاقي جدول الأصناف في قاعدة بيانات Pharma Fly",
                    "discovery found no candidate table")
            candidate = found[0]
    instance = candidate.get("instance") or state.db_instance
    with pharmafly_db.connect(instance, candidate.get("database")) as conn:
        stats = rebuild_from_pharmafly(settings.catalog_db, conn, candidate)
    new = cat_state.remember_db(app, instance, candidate, stats)
    return {**stats, "state": new}


def gui(screenshot: str | None = None) -> int:
    """The window he sees: invoice entry, then the review screen.

    There is no diagnostics window on this path. The catalog loads once in the
    background, the photo button opens the file dialog, the OCR run happens off
    the UI thread, and the review screen is the one that was designed for him.
    """
    app_dir, bundle = _configure()
    settings = _settings(app_dir)
    from pharmafly_assistant.ocr import tessdata
    directory = Path(settings.ocr.tessdata_dir) if settings.ocr.tessdata_dir else None
    tessdata.apply_to_environment(directory)
    data_refusal = tessdata.check(directory, app_paths.bundled_tesseract(bundle))
    if data_refusal:
        return _refuse(data_refusal)

    from pharmafly_assistant.logging_setup import log_failure, setup_logging
    setup_logging(settings.logs_dir)
    from pharmafly_assistant.bootstrap import process_file
    from pharmafly_assistant.review.entry_window import EntryWindow
    from pharmafly_assistant.review.qt_compat import QtCore, QtGui, QtWidgets, Signal
    from pharmafly_assistant.review.viewmodel import ReviewSession
    from pharmafly_assistant.catalog import state as cat_state

    class Job(QtCore.QThread):
        done = Signal(object)
        # the traceback and the exception itself: the sentence he sees depends on
        # which failure it was, and a file that is not an image should not be
        # reported as a photo the reader could not make sense of
        failed = Signal(object)

        def __init__(self, fn):
            super().__init__()
            self._fn = fn

        def run(self) -> None:
            try:
                self.done.emit(self._fn())
            except Exception as exc:
                log_failure("background job", exc)
                self.failed.emit((traceback.format_exc(), exc))

    def hook(exc_type, exc, tb):
        log_failure("unhandled error", exc)
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            (app_dir / "crash.log").write_text(text, encoding="utf-8")
        except Exception:
            pass
        sys.__excepthook__(exc_type, exc, tb)
        try:
            QtWidgets.QMessageBox.critical(
                None, "خطأ غير متوقع",
                f"حُفظ التقرير في:\n{app_dir / 'crash.log'}\n\n{exc}")
        except Exception:
            pass

    sys.excepthook = hook
    qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
    win = EntryWindow()
    win.setWindowTitle("مساعد فواتير Pharma Fly")

    def pick_and_import_catalog() -> None:
        """The button on the entry screen: choose his export, import the copy.

        A file he picks is read once and imported into our own catalogue; the
        original is never modified, and Pharma Fly is never opened.
        """
        from pharmafly_assistant.catalog.entry_import import (CatalogImportError,
                                                              import_catalog_file)
        from pharmafly_assistant.messages_ar import CATALOG_IMPORT_OK_AR
        path, _filter = QtWidgets.QFileDialog.getOpenFileName(
            win, "اختار ملف كتالوج الأصناف", "",
            "كتالوج (*.xlsx *.xlsm *.csv *.txt);;كل الملفات (*)")
        if not path:
            return
        try:
            stats = import_catalog_file(settings.catalog_db, path)
        except CatalogImportError as exc:
            win.set_status(exc.message_ar)
            return
        # remember the file, so the next launch re-reads it only if it changed
        state = cat_state.remember_file(app_dir, path, stats)
        win.set_catalog_status(state.summary_ar)
        win.set_status(CATALOG_IMPORT_OK_AR.format(**stats))

    def refresh_from_pharmafly() -> None:
        """One click, one SELECT: the item list straight out of Pharma Fly."""
        win.set_busy(True)
        win.set_status("بقرا الأصناف من Pharma Fly. ممكن ياخد دقيقة.")

        def done(info) -> None:
            _say(app_dir, f"catalog from pharmafly: {info}")
            win.set_catalog_status(info["state"].summary_ar)
            win.set_status(CATALOG_IMPORT_OK_AR.format(
                imported=info["imported"], source=info["source"],
                items=info["items"], barcodes=info["barcodes"]))
            win.set_busy(False)

        def failed(payload) -> None:
            text, exc = payload if isinstance(payload, tuple) else (str(payload), None)
            _say(app_dir, "catalog from pharmafly FAILED:\n" + text)
            win.set_status(getattr(exc, "message_ar", "")
                           or "مقدرتش أقرا الأصناف من Pharma Fly. "
                              "استخدم استيراد ملف الأصناف.")
            win.set_busy(False)

        start(lambda: catalogue_from_pharmafly(app_dir, settings), done, failed)

    win.on_import_catalog = pick_and_import_catalog
    win.on_refresh_catalog = refresh_from_pharmafly
    win.show()

    # a trial or an expiring licence keeps last_seen fresh while the window is
    # open; an owner or full licence has no date, so no timer is started
    if _DECISION is not None and _DECISION.store is not None:
        from pharmafly_assistant.licensing import guard
        beat = QtCore.QTimer(win)
        beat.timeout.connect(lambda: guard.touch(_DECISION))
        beat.start(int(guard.HEARTBEAT.total_seconds() * 1000))

    running = []      # keep the threads alive while they work

    def start(fn, on_done, on_fail) -> None:
        job = Job(fn)
        job.done.connect(on_done)
        job.failed.connect(on_fail)
        running.append(job)
        job.start()

    # first run: the catalog is imported once, in the background
    def catalog_done(info) -> None:
        _say(app_dir, f"catalog: {info}")
        state = cat_state.load(app_dir)
        win.set_busy(False)
        if info.get("items"):
            win.set_catalog_status(state.summary_ar)
            win.set_refresh_available(state.has_db)
            win.status.setText("الكتالوج اتحدّث." if info.get("refreshed") else "")
        else:
            win.set_catalog_status("الكتالوج مش محمّل لسه.")
            win.status.setText("الكتالوج مش جاهز. استورد ملف الأصناف من تحت.")

    def catalog_failed(payload) -> None:
        text = payload[0] if isinstance(payload, tuple) else str(payload)
        _say(app_dir, "catalog FAILED:\n" + text)
        win.status.setText("الكتالوج مش جاهز. اقفل البرنامج وافتحه تاني.")
        win.set_busy(False)

    # nothing is imported on a launch that already has a catalogue, and the
    # screen says how many items it holds instead of asking again
    loaded = catalog_status(app_dir, settings)
    win.set_catalog_status(loaded["text_ar"])
    win.set_refresh_available(loaded["state"].has_db)
    pending = (not loaded["items"]) or (
        loaded["state"].origin == cat_state.ORIGIN_FILE
        and cat_state.source_changed(loaded["state"]))
    if pending:
        win.set_busy(True)
        win.status.setText("بجهز الكتالوج أول مرة. ممكن ياخد دقيقتين."
                           if not loaded["items"] else "الكتالوج اتغيّر، بحدّثه...")
        start(lambda: ensure_catalog(app_dir, settings), catalog_done, catalog_failed)

    # one photo in, the review screen out
    def picked(path: str) -> None:
        win.set_busy(True)
        win.status.setText(f"بقرأ الصورة: {Path(path).name}")

        def done(res) -> None:
            try:
                session = ReviewSession.load(res.review_json, settings)
            except Exception:
                _say(app_dir, "review load FAILED:\n" + traceback.format_exc())
                win.status.setText("مقدرتش أفتح نتيجة القراءة.")
                win.set_busy(False)
                return
            win.load_session(session)
            win.status.setText("")
            win.set_busy(False)

        def failed(payload) -> None:
            text, exc = payload if isinstance(payload, tuple) else (str(payload), None)
            _say(app_dir, "process FAILED:\n" + text)
            win.status.setText(read_failure_message(exc))
            win.set_busy(False)

        start(lambda: process_file(path, settings), done, failed)

    def pick() -> None:
        start_dir = Path(settings.inbox)
        start_dir.mkdir(parents=True, exist_ok=True)
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            win, "اختار صورة الفاتورة", str(start_dir),
            "صور (*.jpg *.jpeg *.png *.bmp *.tif *.tiff)")
        if path:
            picked(path)

    win.set_pick_handler(pick)

    if screenshot:
        # QWidget.grab() reads the platform's backing store, and the offscreen
        # platform on the Windows runner never filled one: two CI runs came back
        # with a 1024x720 frame of one flat colour, which proves nothing about
        # whether the window drew. render() asks the widget to paint itself into
        # the pixmap, which needs no compositor and no mapped window.
        for _ in range(5):
            qt_app.processEvents()
        # a widget that has never been polished has no style and no layout
        # geometry yet, so painting it yields a flat rectangle
        win.ensurePolished()
        layout = win.layout()
        if layout is not None:
            layout.activate()
        win.repaint()
        qt_app.processEvents()
        pix = QtGui.QPixmap(win.size())
        pix.fill()
        win.render(pix)
        Path(screenshot).parent.mkdir(parents=True, exist_ok=True)
        pix.save(screenshot)
        _say(app_dir, f"screenshot: {screenshot} ({pix.width()}x{pix.height()})")
        return 0
    return qt_app.exec()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    refused = _licence_refusal(args)
    if refused is not None:
        return refused
    if "--selftest" in args:
        return selftest()
    if "--screenshot" in args:
        i = args.index("--screenshot")
        if i + 1 >= len(args):
            return 2
        return gui(screenshot=args[i + 1])
    if "--process" in args:
        i = args.index("--process")
        if i + 1 >= len(args):
            return 2
        return process_once(args[i + 1])
    if "--find-pharmafly-db" in args:
        return find_pharmafly_db()
    if "--catalogue-from-pharmafly" in args:
        app, _bundle = _configure()
        settings = _settings(app)
        from pharmafly_assistant.messages_ar import CATALOG_IMPORT_OK_AR
        try:
            info = catalogue_from_pharmafly(app, settings)
        except Exception as exc:
            return _refuse(getattr(exc, "message_ar", "")
                           or "مقدرتش أقرا الأصناف من Pharma Fly.")
        _say(app, CATALOG_IMPORT_OK_AR.format(
            imported=info["imported"], source=info["source"],
            items=info["items"], barcodes=info["barcodes"]))
        return 0
    if "--import-catalog" in args:
        i = args.index("--import-catalog")
        if i + 1 >= len(args):
            return 2
        delimiter = None
        if "--delimiter" in args:
            j = args.index("--delimiter")
            if j + 1 < len(args):
                delimiter = args[j + 1]
        return import_catalog(args[i + 1], delimiter)
    return gui()


if __name__ == "__main__":
    sys.exit(main())
