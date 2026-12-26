"""Measure the item-name read on a real photo, line by line.

The point of this tool is to make a claim checkable. It takes one photo, one
name-column strip, and the names as a human reads them off the paper, then
prints what the read produced for each line and how close it came.

  python tools/measure_name_read.py --image PHOTO --truth truth.json \
      --strip x0,y0,x1,y1 [--scale 3] [--pre close_otsu|raw|close_only]

`truth.json` is a list of the names, top line first. The tool does not care
where the list came from; it only scores against it.

Bands are found from the ink itself: the strip is projected onto the vertical
axis, and a band is a run of rows with ink separated by a gap. That survives the
uneven line spacing of a dot-matrix invoice and does not depend on the page OCR,
which is the part that fails on these photos.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import unicodedata
from pathlib import Path

import cv2
import numpy as np
import pytesseract

_AR_DIACRITICS = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]")


def normalise(text: str, arabic: bool = False) -> str:
    t = unicodedata.normalize("NFKC", text or "")
    t = _AR_DIACRITICS.sub("", t)
    if arabic:
        t = t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
        t = t.replace("ى", "ي").replace("ة", "ه")
    t = re.sub(r"[^\w\u0600-\u06ff ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip().upper()


def ratio(read: str, truth: str) -> float:
    a = normalise(read, arabic=any("\u0600" <= ch <= "\u06ff" for ch in truth))
    b = normalise(truth, arabic=any("\u0600" <= ch <= "\u06ff" for ch in truth))
    if not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def find_bands(gray: np.ndarray, min_ink: int = 3, gap: int = 4,
               rule_ratio: float = 0.9) -> list[tuple[int, int]]:
    """Runs of rows that carry ink, separated by blank gaps.

    A row whose ink covers almost the whole strip width is a table rule, not
    text, so it counts as a separator. Without this a bordered table bands as
    one block, which is what happened on both of his invoices.
    """
    w = gray.shape[1]
    ink = (gray < 160).sum(axis=1)
    rows = (ink >= min_ink) & (ink < rule_ratio * w)
    bands, start, blank = [], None, 0
    for y, has_ink in enumerate(rows):
        if has_ink:
            if start is None:
                start = y
            blank = 0
        elif start is not None:
            blank += 1
            if blank >= gap:
                if y - blank - start >= 6:
                    bands.append((start, y - blank))
                start, blank = None, 0
    if start is not None and len(rows) - start >= 6:
        bands.append((start, len(rows)))
    return bands


def bands_from_tokens(path: str, col: str | None, tol: float) -> list[tuple[int, int]]:
    """Row bands taken from a page OCR pass, so wrapped names stay one row."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    toks = data["tokens"]
    if col:
        x0, x1 = [float(v) for v in col.split(",")]
        toks = [t for t in toks if x0 <= (t["b"][0] + t["b"][2]) / 2 <= x1]
    rows: list[dict] = []
    for t in sorted(toks, key=lambda t: (t["b"][1] + t["b"][3]) / 2):
        cy = (t["b"][1] + t["b"][3]) / 2
        for r in rows:
            if abs(r["cy"] - cy) <= tol:
                r["y0"] = min(r["y0"], t["b"][1]); r["y1"] = max(r["y1"], t["b"][3])
                r["cy"] = (r["y0"] + r["y1"]) / 2
                break
        else:
            rows.append({"cy": cy, "y0": t["b"][1], "y1": t["b"][3]})
    rows.sort(key=lambda r: r["cy"])
    return [(int(r["y0"]) - 4, int(r["y1"]) + 4) for r in rows]


def prepare(big: np.ndarray, mode: str) -> np.ndarray:
    if mode == "raw":
        return big
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2))
    closed = cv2.morphologyEx(big, cv2.MORPH_CLOSE, k)
    if mode == "close_only":
        return closed
    return cv2.threshold(closed, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--truth", required=True, help="JSON list of names, top first")
    ap.add_argument("--strip", required=True, help="x0,y0,x1,y1 in image pixels")
    ap.add_argument("--scale", type=float, default=3.0)
    ap.add_argument("--pre", default="close_otsu",
                    choices=["raw", "close_only", "close_otsu"])
    ap.add_argument("--psm", type=int, default=6)
    ap.add_argument("--gap", type=int, default=4,
                    help="blank rows that separate two table lines")
    ap.add_argument("--min-ink", type=int, default=3)
    ap.add_argument("--rule-ratio", type=float, default=0.9,
                    help="a row with ink across this much of the strip is a table "
                         "rule, not text, and separates bands")
    ap.add_argument("--merge", type=int, default=0,
                    help="merge bands closer than this many rows (wrapped names)")
    ap.add_argument("--geo", default=None,
                    help="geo json from make_synthetic_invoice.py: measure each "
                         "name cell on its own instead of banding the strip")
    ap.add_argument("--rows", default=None,
                    help="explicit row y ranges in image pixels, e.g. 335-382,390-452")
    ap.add_argument("--rows-from", default=None,
                    help="tokens.json from a page pass: take row bands from it")
    ap.add_argument("--row-tol", type=float, default=80.0,
                    help="pixels within which two words share a table row")
    ap.add_argument("--col", default=None,
                    help="x0,x1 of the name column, to keep only its rows")
    ap.add_argument("--lang", default="ara+eng")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    truth = json.loads(Path(args.truth).read_text(encoding="utf-8"))
    gray = cv2.imread(args.image, cv2.IMREAD_GRAYSCALE)
    if gray is None:
        print(f"cannot read {args.image}", file=sys.stderr)
        return 2
    if args.geo:
        geo = json.loads(Path(args.geo).read_text(encoding="utf-8"))
        out = []
        for item in geo:
            cx0, cx1, cy0, cy1 = [int(v) for v in item["box"]]
            cell = gray[cy0 + 4:cy1 - 4, cx0 + 4:cx1 - 4]
            big = cv2.resize(cell, None, fx=args.scale, fy=args.scale,
                             interpolation=cv2.INTER_CUBIC)
            img = prepare(big, args.pre)
            text = pytesseract.image_to_string(
                img, config=f"--psm {args.psm} -l {args.lang}").strip()
            text = re.sub(r"\s+", " ", text.replace("\n", " ")).strip()
            out.append({"band": [cy0, cy1], "read": text, "truth": item["truth"],
                        "ratio": round(ratio(text, item["truth"]), 3), "conf": 0.0})
        return _report(out, len(out), args)

    x0, y0, x1, y1 = [int(v) for v in args.strip.split(",")]
    strip = gray[y0:y1, x0:x1]
    if args.rows:
        bands = []
        for part in args.rows.split(","):
            a, b = part.split("-")
            bands.append((int(a), int(b)))
    elif args.rows_from:
        bands = bands_from_tokens(args.rows_from, args.col, args.row_tol)
    else:
        bands = find_bands(strip, min_ink=args.min_ink, gap=args.gap,
                           rule_ratio=args.rule_ratio)
        if args.merge:
            merged = [list(bands[0])] if bands else []
            for b in bands[1:]:
                if b[0] - merged[-1][1] < args.merge:
                    merged[-1][1] = b[1]
                else:
                    merged.append(list(b))
            bands = [tuple(b) for b in merged]
    out = []
    h_strip = strip.shape[0]
    for i, (b0, b1) in enumerate(bands):
        # bands are page coordinates when they come from the page pass
        b0, b1 = int(b0 - y0), int(b1 - y0)
        b0, b1 = max(0, b0), min(h_strip, b1)
        if b1 - b0 < 6:
            continue
        cell = strip[max(0, b0 - 2):b1 + 2, :]
        big = cv2.resize(cell, None, fx=args.scale, fy=args.scale,
                         interpolation=cv2.INTER_CUBIC)
        img = prepare(big, args.pre)
        text = pytesseract.image_to_string(
            img, config=f"--psm {args.psm} -l {args.lang}").strip()
        text = re.sub(r"\s+", " ", text.replace("\n", " ")).strip()
        conf = 0.0
        try:
            data = pytesseract.image_to_data(
                img, config=f"--psm {args.psm} -l {args.lang}",
                output_type=pytesseract.Output.DICT)
            vals = [float(c) for c, w in zip(data["conf"], data["text"]) if w.strip()]
            conf = round(sum(vals) / len(vals), 1) if vals else 0.0
        except Exception:
            pass
        truth_line = truth[i] if i < len(truth) else ""
        out.append({"band": [b0, b1], "read": text,
                    "truth": truth_line, "ratio": round(ratio(text, truth_line), 3),
                    "conf": conf})

    return _report(out, len(bands), args)


def _report(out: list[dict], nbands: int, args) -> int:
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    print(f"{args.image}  pre={args.pre} scale={args.scale} "
          f"bands={nbands} truth_lines={len(out)}")
    for i, row in enumerate(out, 1):
        flag = "OK " if row["ratio"] >= 0.99 else ("~  " if row["ratio"] >= 0.85 else "BAD")
        print(f"  {i} {flag} {row['ratio']:.2f} conf={row['conf']:5.1f} "
              f"read={row['read'][:70]!r}")
        if row["ratio"] < 0.99:
            print(f"      truth={row['truth'][:70]!r}")
    got = sum(1 for r in out if r["ratio"] >= 0.85)
    exact = sum(1 for r in out if r["ratio"] >= 0.99)
    print(f"  --> {exact}/{len(out)} exact, {got}/{len(out)} usable (>=0.85), "
          f"{nbands} bands")
    return 0


if __name__ == "__main__":
    sys.exit(main())
