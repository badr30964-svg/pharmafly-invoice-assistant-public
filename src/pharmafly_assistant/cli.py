"""Command line entry point.

Every command below needs a valid licence file for this machine first; a refusal
is one Arabic sentence on stderr and exit code 3.

  python run_assistant.py process <image> [--engine paddle] [--no-move]
  python run_assistant.py watch
  python run_assistant.py review <job.json>
  python run_assistant.py import-catalog <file.xlsx|file.csv>
  python run_assistant.py probe          (Windows: dump Pharma Fly controls)
  python run_assistant.py engines [--image PAGE]   (which OCR engine runs here)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .bootstrap import process_file
from .catalog.importer import import_csv
from .catalog.store import CatalogStore
from .config import load_settings
from .imaging.preprocess import OrientationUncertain
from .intake.watcher import FolderIntake
from .logging_setup import log_failure, setup_logging
from .messages_ar import ORIENTATION_REFUSAL_AR


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pharmafly-assistant")
    ap.add_argument("--config", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("process", help="process one invoice photo")
    p.add_argument("image")
    p.add_argument("--engine", default=None)
    p.add_argument("--orientation", type=int, default=None)
    p.add_argument("--json", action="store_true")

    w = sub.add_parser("watch", help="watch a folder (default: the Inbox)")
    w.add_argument("--folder", default=None,
                   help="any folder; it is only read, never written to")
    w.add_argument("--interval", type=float, default=5.0)

    sub.add_parser("app", help="open the window: drop, browse or watch any folder")

    r = sub.add_parser("review", help="open the review window for a job")
    r.add_argument("job_json")
    r.add_argument("--screenshot", default=None,
                   help="render to PNG instead of showing a window")

    c = sub.add_parser("import-catalog", help="load a catalog CSV")
    c.add_argument("csv")
    c.add_argument("--delimiter", default=None)

    sub.add_parser("probe", help="Windows: inspect Pharma Fly controls")

    e = sub.add_parser("engines", help="report which OCR engine runs on this machine")
    e.add_argument("--image", default=None,
                   help="time each available engine on this page")
    e.add_argument("--engine", action="append", default=None,
                   help="limit the timing to these engines (repeatable)")

    args = ap.parse_args(argv)

    # no command runs without a valid licence file for this machine
    from .licensing import guard
    refusal = guard.require()
    if refusal is not None:
        try:
            # a pipe on Windows cannot hold Arabic in the locale code page
            if hasattr(sys.stderr, "reconfigure"):
                sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
        print(refusal, file=sys.stderr)
        return 3

    # the reading data for Arabic must be present before any work: without it
    # the engine reads Arabic as Latin junk instead of refusing
    from .ocr import tessdata
    settings = load_settings(args.config)
    directory = Path(settings.ocr.tessdata_dir) if settings.ocr.tessdata_dir else None
    tessdata.apply_to_environment(directory)
    data_refusal = tessdata.check(directory)
    if data_refusal is not None:
        print(data_refusal, file=sys.stderr)
        return 4

    setup_logging(settings.logs_dir)

    if args.cmd == "process":
        try:
            res = process_file(args.image, settings, engine_name=args.engine,
                               orientation=args.orientation)
        except OrientationUncertain as exc:
            if args.json:
                print(json.dumps({"error": {"code": "orientation_uncertain",
                                            "message_ar": ORIENTATION_REFUSAL_AR,
                                            "detail": str(exc)}},
                                 ensure_ascii=False, indent=2))
            else:
                print(ORIENTATION_REFUSAL_AR)
            return 2
        if args.json:
            print(json.dumps(res.summary(), ensure_ascii=False, indent=2))
        else:
            print(f"job {res.job_id}: {len(res.invoice.items)} items, "
                  f"{len(res.validation.blocking)} blocking, "
                  f"{len(res.validation.warnings)} warnings")
            print(f"review file: {res.review_json}")
        return 0

    if args.cmd == "watch":
        settings.ensure_dirs()
        folder = Path(args.folder) if args.folder else settings.inbox
        intake = FolderIntake(folder, None, settings.jobs_db,
                              create_inbox=not args.folder)
        print(f"watching {folder} (Ctrl+C to stop)")

        def _handle(item):
            # this loop runs unattended on his PC: a page it cannot read is
            # reported in one line and the next file is still picked up, so it
            # must never end in a stack trace
            claimed = item.path          # read where it lies; never moved
            try:
                res = process_file(claimed, settings)
                intake.register(item)
                return res
            except OrientationUncertain as exc:
                print(f"{ORIENTATION_REFUSAL_AR}\n  {claimed} ({exc})")
            except Exception as exc:                       # noqa: BLE001
                log_failure("watch: process_file", exc)
                print(f"تعذر معالجة الملف {claimed}: {exc}")
            return None

        intake.wait_for_new(args.interval, _handle)
        return 0

    if args.cmd == "app":
        from .review.intake_window import run_intake
        return run_intake(settings)

    if args.cmd == "review":
        from .review.app import run_review
        return run_review(args.job_json, settings, screenshot=args.screenshot)

    if args.cmd == "import-catalog":
        with CatalogStore(settings.catalog_db) as store:
            stats = import_csv(store, args.csv, args.delimiter)
            print(f"imported {stats['imported']} items "
                  f"({store.count()} in catalog, {store.barcode_count()} barcodes)")
        return 0

    if args.cmd == "engines":
        from .ocr.registry import engine_report, time_engine
        report = engine_report(settings)
        print(f"default engine: {settings.ocr.engine}")
        for name, info in report.items():
            state = "متاح" if info.get("available") else "غير متاح"
            why = f" - {info['why']}" if info.get("why") else ""
            extra = ""
            if info.get("version"):
                extra = f" (tesseract {info['version']})"
            if info.get("cpu_has_avx") is not None:
                extra += f" [AVX: {'نعم' if info['cpu_has_avx'] else 'لا'}]"
            print(f"  {name:<10} {state}{extra}{why}")
        if args.image:
            wanted = args.engine or [n for n, i in report.items()
                                     if i.get("available")]
            for name in wanted:
                if not report.get(name, {}).get("available"):
                    print(f"  {name}: skipped (not available)")
                    continue
                try:
                    t = time_engine(settings, name, args.image)
                except Exception as exc:
                    print(f"  {name}: failed - {exc}")
                    continue
                print(f"  {name}: {t['total_seconds']}s per page "
                      f"(preprocess {t['preprocess_seconds']}s, OCR {t['ocr_seconds']}s, "
                      f"{t['tokens']} words)")
        return 0

    if args.cmd == "probe":
        from .automation.probe import main as probe_main
        return probe_main()

    return 2


if __name__ == "__main__":
    sys.exit(main())
