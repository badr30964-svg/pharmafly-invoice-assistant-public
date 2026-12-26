"""Columns cut from the page's own heading row.

The supplier templates guess a column order from the letterhead. This reader
does not guess: it finds the printed heading row, takes each heading's own
horizontal position, and cuts the columns at the midpoints between them. That
is the way a person reads the sheet, and it needs no per-supplier knowledge, so
it covers the supplier nobody has templated yet.

Three things it will not do:

  * invent a column. A heading the vocabulary does not know is kept as
    ``unknown`` and its words are never used as a name, a quantity or a price.
  * read past the footer. The totals block at the bottom of these sheets prints
    "مطلوب مبلغ ..." and "اجمالي" in the same columns as the items; on his Ibn
    Sina statement that line became an invoice line, which is the exact failure
    this reader exists to stop.
  * read a row with no name and no code. A rule of dots, a pen mark or a
    handwritten note between two items is not an item.
"""
from __future__ import annotations

from statistics import median
from typing import Dict, List, Optional, Sequence, Tuple

from ..ports.ocr import OcrToken
from .headers import FOOTER_MARKERS
from .normalize import clean_text, normalize_arabic
import re

import cv2

from .table_detect import Column, Row, TableLayout, _label_key, cluster_rows

# a heading may sit one line above or below its neighbours (these sheets print
# two-line headings), so the heading band is gathered across a few rows
_BAND_ROWS = 2

# a printed expiry (20290901), a batch number or an item code: the long numbers
# that only ever appear on an item line, never in a heading
_LONG_NUMBER = re.compile(r"\d{5,8}")


# The words that end the body. Only the strong ones: "خصم" and "علبة" are
# printed in the heading row and inside product names, so using the whole footer
# list ended the body at the headings and turned the table into nothing.
_STRONG_FOOTER = ("اجمالي", "الاجمالي", "الاجمالى", "المجموع", "مطلوب", "صافي",
                  "total", "عدد اصناف")


def _footer_line(row: Row) -> bool:
    """True when this row is the summary block, not an item line."""
    words = [normalize_arabic(clean_text(t.text)) for t in row.tokens]
    joined = " ".join(w for w in words if w)
    if not joined:
        return False
    for marker in _STRONG_FOOTER:
        needle = normalize_arabic(marker)
        if needle and needle in joined:
            return True
    return False


def _header_band(rows: Sequence[Row], page_height: float) -> Optional[int]:
    """Index of the row that names the most columns, or None.

    Scored on distinct known headings, then on whether the two columns every
    item table must have - a name and a quantity - are both named.
    """
    limit = page_height * 0.75 if page_height else float("inf")
    best: Optional[Tuple[int, int, int]] = None
    for idx, row in enumerate(rows):
        if row.cy > limit:
            continue
        keys = {_label_key(t.text) for t in row.tokens}
        keys.discard(None)
        if len(keys) < 3:
            continue
        score = (len(keys), int("name" in keys) + int("qty" in keys))
        if best is None or score > best[0]:
            best = (score, idx)
    return best[1] if best else None


def _heading_words(rows: Sequence[Row], header_at: int) -> List[Tuple[str, float, str]]:
    """(key, x centre, printed label) for every heading in the band."""
    words: List[Tuple[str, float, str]] = []
    seen: Dict[str, List[float]] = {}
    for row in rows[header_at:header_at + _BAND_ROWS]:
        for tok in row.tokens:
            key = _label_key(tok.text)
            if not key:
                continue
            # the same heading printed on two lines ("سعر" / "الصيدلى") is one
            # column, so a repeated key keeps the position of its first word
            seen.setdefault(key, []).append(tok.cx)
            words.append((key, tok.cx, tok.text))
    out: List[Tuple[str, float, str]] = []
    used = set()
    for key, cx, text in words:
        if key in used:
            continue
        used.add(key)
        out.append((key, median(seen[key]), text))
    out.sort(key=lambda w: w[1])
    return out


def _columns(headings: Sequence[Tuple[str, float, str]], page_width: float) -> List[Column]:
    """One column per heading, cut halfway to its neighbours."""
    columns: List[Column] = []
    for i, (key, cx, label) in enumerate(headings):
        left = 0.0 if i == 0 else (headings[i - 1][1] + cx) / 2.0
        right = (page_width if i == len(headings) - 1
                 else (cx + headings[i + 1][1]) / 2.0)
        columns.append(Column(key=key, label=label, x0=left, x1=right, order=i,
                              cx=cx, keys=[key]))
    return columns


def _role_of(token: OcrToken, columns: Sequence[Column]) -> Optional[Column]:
    for col in columns:
        if col.x0 <= token.cx < col.x1:
            return col
    return columns[-1] if columns and token.cx >= columns[-1].x1 else None


def find_heading_strip(gray, tokens: Sequence[OcrToken], engine,
                       page_width: float, page_height: float,
                       max_tries: int = 8
                       ) -> Optional[Tuple[float, float, List[Tuple[str, float, str]]]]:
    """Read the printed heading row on its own, as a strip.

    A whole-page pass reads the headings badly: on his Ibn Sina statement it
    merged the heading row into the first item line, and on the Healthy sheet
    the headings came back as noise. The headings are legible on the paper - I
    can read them in the photo - so the fix is to stop asking one pass to read a
    whole page: crop the band around a likely heading line, enlarge it, and read
    that alone. Returns the band's top in page coordinates and its headings, or
    None when no band names a name column and a quantity column.
    """
    from ..ports.ocr import recognize_words

    rows = cluster_rows(tokens)
    if not rows:
        return None
    heights = sorted(r.height for r in rows)
    line_h = heights[len(heights) // 2] or 20.0

    # The heading row is found from the paper's own structure, not from the
    # words in it: it is the last line above the first line that carries a long
    # printed number (an expiry 20290901 or an item code 700123). That is true
    # of every one of his sheets, and it does not depend on the heading text
    # surviving a page pass - which it does not.
    first_item = None
    for idx, row in enumerate(rows):
        if row.cy < page_height * 0.08:
            continue
        if any(_LONG_NUMBER.match((t.text or "").strip()) for t in row.tokens):
            first_item = idx
            break
    if first_item is None:
        return None
    candidate = None
    for idx in range(first_item - 1, -1, -1):
        row = rows[idx]
        if row.cy < page_height * 0.08:
            break
        if len(row.tokens) >= 3:
            candidate = row
            break
    if candidate is None:
        return None
    top = int(max(0, candidate.y0 - line_h * 0.9))
    bottom = int(min(gray.shape[0], candidate.y1 + line_h * 0.9))
    crop = gray[top:bottom]
    if crop.size == 0:
        return None
    big = cv2.resize(crop, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
    found = recognize_words(engine, big)
    headings: List[Tuple[str, float, str]] = []
    seen = set()
    for tok in found.tokens:
        key = _label_key(tok.text)
        if not key or key in seen:
            continue
        seen.add(key)
        headings.append((key, tok.cx / 2.0, tok.text))
    keys = {k for k, _, _ in headings}
    if "name" not in keys or "qty" not in keys or len(keys) < 4:
        return None
    headings.sort(key=lambda h: h[1])
    return float(top), float(bottom), headings


def read(tokens: Sequence[OcrToken], page_width: float,
         page_height: float, gray=None, engine=None) -> Tuple[Optional[TableLayout], Dict[str, object]]:
    """The item table as a layout of columns taken from the heading row."""
    rows = cluster_rows(tokens)
    if not rows:
        return None, {"reason": "no lines"}
    header_at = _header_band(rows, page_height)
    headings: List[Tuple[str, float, str]] = []
    if header_at is not None:
        headings = _heading_words(rows, header_at)
    if gray is not None and engine is not None:
        keys_now = {k for k, _, _ in headings}
        # a real item table names more than four columns; a page-level pass that
        # comes back with four has usually caught an item line, not the headings
        if len(keys_now) < 5 or "name" not in keys_now or "qty" not in keys_now:
            strip = find_heading_strip(gray, tokens, engine, page_width, page_height)
            if strip is not None:
                strip_top, strip_bottom, headings = strip
                # the body starts below the strip the headings were read from
                header_at = next((i for i, r in enumerate(rows)
                                  if r.cy > strip_bottom), len(rows)) - 1
    if header_at is None or not headings:
        return None, {"reason": "no heading row with three known columns"}
    keys = [k for k, _, _ in headings]
    if "name" not in keys or "qty" not in keys:
        return None, {"reason": "heading row has no name or no quantity column",
                      "headings": keys}
    columns = _columns(headings, page_width)

    body: List[Row] = []
    footer_at = None
    for row in rows[header_at + 1:]:
        if _footer_line(row):
            footer_at = row.cy
            break
        body.append(row)
    if not body:
        return None, {"reason": "no rows below the heading", "headings": keys}

    name_col = next(c for c in columns if c.key == "name")
    kept: List[Row] = []
    for row in body:
        by_role: Dict[str, List[OcrToken]] = {}
        for tok in row.tokens:
            col = _role_of(tok, columns)
            if col is not None:
                by_role.setdefault(col.key, []).append(tok)
        named = " ".join(t.text for t in by_role.get("name", []))
        coded = " ".join(t.text for t in by_role.get("code", []))
        if sum(ch.isalpha() for ch in named) < 2 and not coded:
            continue
        kept.append(row)
    if not kept:
        return None, {"reason": "no row carried a name or a code", "headings": keys}

    layout = TableLayout(columns=columns, rows=kept,
                         header_rows=[rows[header_at]], direction="rtl")
    return layout, {"headings": keys, "rows": len(kept),
                    "footer_at": footer_at, "header_cy": rows[header_at].cy}
