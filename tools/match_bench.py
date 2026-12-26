"""Matcher benchmark on the real catalog: the seven hand-read lines, plus an
untuned false-positive pass over catalog rows that were used to tune nothing.

    python tools/match_bench.py --catalog /path/catalog.xlsx --fp 200

The false-positive pass feeds each sampled row's own name in as if it were an
invoice line. A high or medium answer that points at a different item is a
mis-match; a different row carrying the same name is reported separately,
because his catalog really does hold duplicates.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from pharmafly_assistant.catalog.store import CatalogItem  # noqa: E402
from pharmafly_assistant.config import MatchingSettings  # noqa: E402
from pharmafly_assistant.matching.matcher import ProductMatcher  # noqa: E402
from pharmafly_assistant.matching.normalizer import normalize_name  # noqa: E402
from pharmafly_assistant.parsing.normalize import strip_control  # noqa: E402
from match_report import INVOICE_LINES, load_catalog  # noqa: E402

# the catalog row each hand-read line should land on; None means the item is
# genuinely absent from his catalog and the right answer is "new item"
EXPECTED_CODE = {0: "25645", 1: "33073", 2: "6311", 3: "7111",
                 4: None, 5: "12050", 6: None}


def cached_catalog(path: str, cache: str) -> list[CatalogItem]:
    if cache and Path(cache).exists():
        raw = json.loads(Path(cache).read_text())
        return [CatalogItem(**r) for r in raw]
    items = load_catalog(path)
    if cache:
        Path(cache).write_text(json.dumps(
            [{"id": i.id, "code": i.code, "name_en": i.name_en,
              "barcodes": i.barcodes, "supplier": i.supplier,
              "sell_price": i.sell_price} for i in items], ensure_ascii=False))
    return items


_MATCHER: ProductMatcher | None = None


def _init(items):
    global _MATCHER
    _MATCHER = ProductMatcher(items, MatchingSettings())


def _run_one(row):
    name, code = row
    res = _MATCHER.match(name)
    # a medium answer carries the candidate in suggested_code, not in code
    return (code, res.band, res.score, res.code or res.suggested_code,
            res.name or res.suggested_name)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--cache", default="/tmp/catalog_cache.json")
    ap.add_argument("--fp", type=int, default=200, help="rows per script sample")
    ap.add_argument("--show", type=int, default=0, help="print alternatives for line N")
    ap.add_argument("--workers", type=int, default=0)
    ap.add_argument("--offset", type=int, default=0, help="start row of the sample")
    ap.add_argument("--limit", type=int, default=0, help="run only this many rows")
    ap.add_argument("--json-out", default="")
    args = ap.parse_args()

    items = cached_catalog(args.catalog, args.cache)
    by_code = {i.code: i for i in items}
    def has_ar(text):
        return any('\u0600' <= c <= '\u06ff' for c in (text or ''))

    n_ar = sum(1 for i in items if has_ar(i.name_en))
    n_bc = sum(1 for i in items if i.barcodes)
    print(f"catalog rows: {len(items)}  with barcode: {n_bc}  Arabic names: {n_ar}")
    matcher = ProductMatcher(items, MatchingSettings())

    report = {"lines": [], "fp": {}}
    print("\n--- the seven hand-read lines ---")
    ok = 0
    for idx, (supplier, line) in enumerate(INVOICE_LINES):
        res = matcher.match(line, supplier=supplier)
        want = EXPECTED_CODE[idx]
        want_name = by_code[want].display_name if want in by_code else "(new item)"
        got_code = res.code or res.suggested_code
        hit = (got_code == want) if want else (res.band in ("low", "none"))
        ok += 1 if hit else 0
        print(f"{'OK ' if hit else 'MISS'} {res.band:7s} {res.score:.3f} "
              f"{line[:40]:42s} -> {res.name or res.suggested_name or '(new item)'}"
              f"   [want: {want_name}]")
        alts = [(a.code, a.name, a.score) for a in res.alternatives[:3]]
        report["lines"].append({"line": line, "band": res.band,
                                "score": res.score, "code": res.code,
                                "name": res.name or res.suggested_name,
                                "want": want_name, "hit": hit,
                                "alternatives": alts})
        if args.show == idx + 1:
            for a in alts:
                print(f"       alt {a[0]} {a[1]} {a[2]}")
    print(f"top-1 correct on {ok} of {len(INVOICE_LINES)} lines")

    latin = [i for i in items if not has_ar(i.name_en)]
    arabic = [i for i in items if has_ar(i.name_en)]
    rng = random.Random(20261208)
    sample = (rng.sample(latin, min(args.fp, len(latin)))
              + rng.sample(arabic, min(args.fp, len(arabic))))
    jobs = [(strip_control(i.name_en), i.code) for i in sample]
    if args.offset or args.limit:
        jobs = jobs[args.offset:(args.offset + args.limit) if args.limit else None]

    import multiprocessing as mp
    workers = args.workers or max(1, (mp.cpu_count() or 2) - 1)
    print(f"\n--- untuned false-positive pass: {len(jobs)} rows "
          f"({args.fp} Latin + {args.fp} Arabic), {workers} workers ---")
    if workers <= 1:
        _init(items)
        results = [_run_one(j) for j in jobs]
    else:
        with mp.Pool(workers, initializer=_init, initargs=(items,)) as pool:
            results = pool.map(_run_one, jobs, chunksize=8)

    by_code_norm = {i.code: normalize_name(i.name_en) for i in items}
    bands = Counter()
    wrong = Counter()
    wrong_examples = []
    dup = 0
    for src_code, band, score, got_code, got_name in results:
        bands[band] += 1
        if band in ("high", "medium"):
            if got_code != src_code:
                if got_code and by_code_norm.get(got_code) == by_code_norm.get(src_code):
                    dup += 1
                else:
                    wrong[band] += 1
                    if len(wrong_examples) < 12:
                        wrong_examples.append(
                            (band, round(score, 3), src_code,
                             by_code_norm.get(src_code, "")[:34], got_code, got_name))
    total = len(results)
    for band in ("high", "medium", "low", "none"):
        print(f"  {band:7s} {bands[band]:4d}")
    pct = 100.0 * (wrong["high"] + wrong["medium"]) / total if total else 0.0
    print(f"  wrong at high/medium: {wrong['high']} / {wrong['medium']} of {total}"
          f"  ({pct:.1f}%)")
    print(f"  same name, different row (catalog duplicates): {dup}")
    for w in wrong_examples:
        print(f"   x {w[0]:6s} {w[1]:.3f} {w[2]} {w[3]} -> {w[4]} {w[5]}")
    report["fp"] = {"total": total, "bands": dict(bands),
                    "wrong": dict(wrong), "duplicates": dup,
                    "examples": wrong_examples}
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
