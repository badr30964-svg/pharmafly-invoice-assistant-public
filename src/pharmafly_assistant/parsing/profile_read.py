"""Read an item table with a supplier's own layout profile.

His work runs on about five suppliers and each prints a different table. The
heading row that would tell us the columns does not survive a phone photo (see
docs/notes/reader.md), but the columns themselves are fixed per supplier: the
item name always sits at the same fraction of the page width, the quantity
always sits next to it, and so on.

A profile is that layout and nothing else: a role per column and the range of
page width it occupies, plus the words that identify the supplier. It holds no
product names, no values and no row counts. Nothing is learned at run time.

What it will not do: a page that matches no profile, or a row whose cells do not
read, produces a blocked row or no row at all. A profile can be wrong about a
column boundary; it may never turn that into a line he did not buy.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from ..ports.ocr import OcrToken
from .agreement import agree
from .normalize import clean_text, normalize_arabic
from .table_detect import Column, Row, TableLayout, cluster_rows

_STRONG_FOOTER = ("اجمالي", "الاجمالي", "الاجمالى", "المجموع", "مطلوب", "صافي",
                  "total", "عدد اصناف", "اصناف", "الاصناف", "شنطة", "كرتونة")
_DATE_LIKE = re.compile(r"\d{6,8}")


def profiles_dir() -> Path:
    """Where the shipped profiles live: inside the bundle, or beside the program.

    A frozen build keeps them in the unpacked bundle; a source checkout keeps
    them in the repo. Both are tried, so the same code finds them either way.
    """
    candidates = [Path(__file__).resolve().parents[3] / "data" / "profiles"]
    # the launcher points this at the bundle's copy when it is frozen; parsing
    # may not import the app's path layer itself (docs/architecture.md)
    import os
    override = (os.environ.get("PF_PROFILES_DIR") or "").strip()
    if override:
        candidates.insert(0, Path(override))
    for candidate in candidates:
        try:
            if candidate.is_dir() and any(candidate.glob("*.json")):
                return candidate
        except OSError:
            continue
    return candidates[0]


def load_profiles(directory: Optional[str | Path] = None) -> List[dict]:
    """Every profile on disk, read once. A broken file is skipped, not fatal."""
    folder = Path(directory) if directory else profiles_dir()
    out: List[dict] = []
    if not folder.is_dir():
        return out
    for path in sorted(folder.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if data.get("columns") and data.get("id"):
            out.append(data)
    return out


def match(tokens: Sequence[OcrToken], profiles: Sequence[dict]) -> Optional[dict]:
    """The profile whose supplier name appears on the page, if exactly one does."""
    haystack = " ".join(normalize_arabic(t.text).lower() + " " + (t.text or "").lower()
                        for t in tokens)
    hits = [p for p in profiles
            if any(normalize_arabic(m).lower() in haystack for m in p.get("markers") or [])]
    return hits[0] if len(hits) == 1 else None


def _footer(row: Row) -> bool:
    joined = " ".join(normalize_arabic(clean_text(t.text)) for t in row.tokens)
    return any(normalize_arabic(m) in joined for m in _STRONG_FOOTER)


def _cells(row: Row, columns: Sequence[Column]) -> Dict[str, List[OcrToken]]:
    out: Dict[str, List[OcrToken]] = {}
    for tok in row.tokens:
        for col in columns:
            if col.x0 <= tok.cx < col.x1:
                out.setdefault(col.key, []).append(tok)
                break
    return out


class PhotoUnclear(Exception):
    """The supplier is known but this photo is too poor to cut a table out of."""

    def __init__(self, message: str = ""):
        from .. import messages_ar
        self.message_ar = message or messages_ar.PHOTO_UNCLEAR_AR
        super().__init__(self.message_ar)


_PLAIN_NUMBER = re.compile(r"^\d{1,3}$")
_DATE_ANY = re.compile(r"\d{6,8}")

# two sizes: one keeps a stroke, the other keeps the gap between two thin ones
_CELL_SCALES = (3.0, 5.0)
# a name is a whole line, not a figure: these are the sizes that read it
_NAME_SCALES = (3.0, 3.5, 4.0)


_LATIN_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9./%+-]*")
_ARABIC_WORD = re.compile(r"[\u0600-\u06FF0-9./%+-]+")


def _name_score(text: str) -> int:
    """How much a line of print looks like one product name.

    A name is words in one script with the odd number or unit: a Latin name with
    an Arabic fragment inside it is a misread, and so is a word carrying two
    scripts at once. This is what chooses between two readings of the same line.
    """
    words = [w for w in (text or "").split() if any(ch.isalnum() for ch in w)]
    if not words:
        return -1
    latin = sum(1 for w in words if _LATIN_WORD.fullmatch(w))
    arabic = sum(1 for w in words if _ARABIC_WORD.fullmatch(w))
    mixed = len(words) - latin - arabic
    return latin * 2 + arabic - mixed * 2


def _word_score(word: str) -> int:
    """How much one word looks like part of a product name.

    "1000MG" is a dose, "1000116" is two glyphs the reader ran together, and a
    lone Arabic fragment inside a Latin name is a misread of a unit. This is what
    settles a word the readings disagree on. A single character is the other
    common dispute: in "SACROFER 5 ML" the 5 is a volume and the S is a misread
    of it, so a lone digit beats a lone letter.
    """
    if len(word) == 1:
        if word in ("0", "\u0660", "O", "o"):
            # a lone zero is what the reader leaves behind when it loses a digit
            return 1
        return 3 if word.isdigit() else 1
    has_alpha = any(ch.isalpha() for ch in word)
    has_digit = any(ch.isdigit() for ch in word)
    if _LATIN_WORD.fullmatch(word):
        if has_alpha and has_digit:
            return 4
        return 3 if has_alpha else 2
    if _ARABIC_WORD.fullmatch(word) and has_alpha:
        return 1
    return 0


def _vote_names(readings: List[str]) -> str:
    """Three readings of one name, settled word by word.

    Where two of three agree the word is settled; where all three differ the word
    that reads as part of a name wins. When the readings do not even agree on how
    many words there are, they are merged two at a time instead.
    """
    parts = [r.split() for r in readings]
    if not parts:
        return ""
    if len({len(p) for p in parts}) == 1:
        out: List[str] = []
        for i in range(len(parts[0])):
            words = [p[i] for p in parts]
            counts = Counter(w.upper() for w in words)
            ranked = counts.most_common()
            if len(ranked) == 1 or ranked[0][1] > ranked[1][1]:
                winner = next(w for w in words if w.upper() == ranked[0][0])
            else:
                top = {w for w, n in ranked if n == ranked[0][1]}
                winner = max((w for w in words if w.upper() in top), key=_word_score)
            out.append(winner)
        return " ".join(out)
    merged = readings[0]
    for other in readings[1:]:
        merged = _merge_names(merged, other)
    return merged


def _merge_names(first: str, second: str) -> str:
    """Two readings of one printed name, word by word.

    Where they agree the word is settled; where they differ the word that reads
    as a name wins - a dose over a run of digits, Latin over a stray fragment.
    """
    left, right = first.split(), second.split()
    if len(left) != len(right):
        return first if _name_score(first) >= _name_score(second) else second
    out = []
    for a, b in zip(left, right):
        if a.upper() == b.upper():
            out.append(a)
        else:
            out.append(a if _word_score(a) >= _word_score(b) else b)
    return " ".join(out)


def _clean_name(text: str) -> str:
    """The same line with the punctuation crumbs taken out."""
    words = [w for w in (text or "").split() if any(ch.isalnum() for ch in w)]
    return " ".join(words).strip()


def _read_name(gray, engine, row, col) -> Tuple[str, List[str]]:
    """The item name read from its own crop, cleaned and enlarged.

    The whole-page pass reads a name across the printed columns and comes back
    with fragments - "ctucopHa GEXR د 30" for GLUCOPHA GE XR 1000MG 30 TAB -
    because the columns either side of the name print into the same line. The
    name column, cut to the words the page pass found and then enlarged,
    denoised and binarised, reads the printed line instead.
    """
    if gray is None or engine is None or col is None:
        return "", []
    read = getattr(engine, "read_text", None)
    if read is None:
        return "", []
    import cv2
    toks = [t for t in row.tokens if col.x0 <= t.cx < col.x1]
    if not toks:
        return "", []
    # a cell also picks up a stray figure from the line above it - a quantity or
    # a price printed at the cell's edge - and that figure drags the crop up into
    # the neighbouring column, where "SACROFER 5 ML 5 AMP" read as "SACROFER S ML
    # 5 AMP". The name is what sits over the name's own letters.
    letters = [t for t in toks if any(ch.isalpha() for ch in (t.text or ""))]
    if letters:
        left = min(t.bbox[0] for t in letters)
        right = max(t.bbox[2] for t in letters)
        kept = [t for t in toks if t.bbox[2] > left and t.bbox[0] < right]
        if kept:
            toks = kept
    # a little air on every side: a clipped edge glyph is read as another letter,
    # and the first character of a name is where the row is tightest. The air has
    # to stay small: widened to a quarter of the line height it reached into the
    # column beside the name and "SACROFER 5 ML 5 AMP" read as "SACROFER 2 ML 5 AMP"
    pad = 5
    x0 = max(0, int(min(t.bbox[0] for t in toks)) - pad)
    y0 = max(0, int(min(t.bbox[1] for t in toks)) - 6)
    x1 = int(max(t.bbox[2] for t in toks)) + pad
    y1 = int(max(t.bbox[3] for t in toks)) + 6
    crop = gray[y0:y1, x0:x1]
    if crop.size == 0:
        return "", []
    readings: List[str] = []
    for scale in _NAME_SCALES:
        big = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        big = cv2.medianBlur(big, 3)
        big = cv2.copyMakeBorder(big, 25, 25, 25, 25, cv2.BORDER_CONSTANT, value=255)
        bw = cv2.threshold(big, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
        try:
            text = read(bw, psm=6).replace("\n", " ")
        except Exception:
            continue
        text = " ".join(text.split())
        if text:
            readings.append(text)
    if not readings:
        return "", []
    # the readings of a name differ in a character or two; they are voted on word
    # by word rather than one of them being trusted whole
    best = _clean_name(_vote_names(readings)) if len(readings) > 1 else _clean_name(readings[0])
    return best, readings


def _printed_date(texts: Sequence[str]) -> str:
    """A printed expiry, and only a printed expiry.

    An eight-digit date is a calendar date (20290901). A six-digit number in the
    same column is the batch (263547), and a batch entered as an expiry is
    exactly the wrong value he would have to notice and undo - so a six-digit
    number is accepted only when its month is a real one.
    """
    for candidate in _DATE_ANY.findall(" ".join(texts)):
        if candidate[:2] in ("19", "20"):
            return candidate
        if len(candidate) == 6 and 1 <= int(candidate[:2]) <= 12:
            return candidate
    return ""


def _read_around(gray, engine, tok, scale: float, whitelist: str = "") -> str:
    """One printed figure read again, cut around the token that holds it.

    A whole column band is wide enough to read as nothing at all; the figure's own
    box, with a little air on each side so an edge stroke is not clipped, is the
    crop that actually reads.
    """
    if gray is None or engine is None or tok is None:
        return ""
    read = getattr(engine, "read_text", None)
    if read is None:
        return ""
    import cv2
    x0, y0, x1, y1 = (int(v) for v in tok.bbox)
    pad = max(4, (y1 - y0) // 3)
    crop = gray[max(0, y0 - pad):y1 + pad, max(0, x0 - pad):x1 + pad]
    if crop.size == 0:
        return ""
    big = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    try:
        return read(big, psm=7, languages="eng",
                    whitelist=whitelist or None).strip()
    except Exception:
        return ""


def _read_cell(gray, engine, row, col, scale: float, whitelist: str = "") -> str:
    """One cell read on its own and enlarged.

    The cell is small and clean, so it is read the way the grid reader reads every
    cell: cut to its column a few pixels inside the boundary, then blown up.
    """
    if gray is None or engine is None or col is None:
        return ""
    read = getattr(engine, "read_text", None)
    if read is None:
        return ""
    import cv2
    y0 = max(0, int(row.y0) - 4)
    y1 = int(row.y1) + 4
    x0 = max(0, int(col.x0) + 3)
    x1 = int(col.x1) - 3
    if y1 <= y0 or x1 <= x0:
        return ""
    crop = gray[y0:y1, x0:x1]
    if crop.size == 0:
        return ""
    big = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    try:
        return read(big, psm=7, languages="eng",
                    whitelist=whitelist or None).strip()
    except Exception:
        return ""


def items(layout: TableLayout, gray=None, engine=None):
    """One invoice line per printed item, taken from the cells themselves.

    The shared item parser groups rows into items, because on Pharma Fly's own
    screen a name sits above its numbers. In a profile layout the grouping has
    already happened - one row is one printed item - so handing each row to that
    parser again split and reordered them. Here each row becomes one line, and
    a value that is not a plain number is left empty so the guards block the row
    instead of a guess being typed.
    """
    from ..models import InvoiceItem

    qty_col = next((c for c in layout.columns if c.key == "qty"), None)
    expiry_col = next((c for c in layout.columns if c.key == "expiry"), None)
    name_col = next((c for c in layout.columns if c.key == "name"), None)
    out = []
    for i, row in enumerate(layout.rows, 1):
        cells: Dict[str, List[OcrToken]] = {}
        for tok in row.tokens:
            for col in layout.columns:
                if col.x0 <= tok.cx < col.x1:
                    cells.setdefault(col.key, []).append(tok)
                    break
        name = " ".join(t.text.strip() for t in
                        sorted(cells.get("name", []), key=lambda t: -t.cx)).strip()
        # the name gets its own crop; the page pass alone reads it across the
        # neighbouring columns and returns fragments
        read_name, name_readings = _read_name(gray, engine, row, name_col)
        if read_name and _name_score(read_name) > _name_score(name):
            name = read_name
        item = InvoiceItem(line_no=i, raw_name=name)
        qty = " ".join(t.text.strip() for t in cells.get("qty", [])).strip()
        # The quantity, read more than once: the page pass on a small figure can
        # be confident and wrong, and a wrong quantity is stock he has to notice
        # and undo. Used only when the readings agree.
        qty_readings = [qty] if _PLAIN_NUMBER.match(qty) else []
        if qty_readings:
            # the crop may only confirm what the page pass read; it may never
            # supply a quantity the page pass did not see. On his statement the
            # quantity is a printed digit with his pen circled round it, and the
            # crop reads the circle as a 4: a supplied quantity would be stock he
            # did not buy.
            qty_tok = (cells.get("qty") or [None])[0]
            for scale in _CELL_SCALES:
                text = _read_around(gray, engine, qty_tok, scale,
                                    whitelist="0123456789").replace(" ", "")
                if _PLAIN_NUMBER.match(text):
                    qty_readings.append(text)
        value, seen = agree(qty_readings)
        if value:
            item.quantity = float(value)
        elif qty or seen:
            # he circles the quantity on the paper, and the pen marks read as
            # extra digits. The row stays blocked - nothing is typed from this -
            # but what the reader saw is kept, so the screen can show it beside
            # the printed figure and he can settle the row with one tap.
            item.notes.append("كمية غير مؤكدة - لم تُسجَّل")
            shown = seen or re.findall(r"\d+", qty)
            if shown:
                item.notes.append("قرأتها: " + " / ".join(shown[:4]))
        # The expiry, read the same way: the printed date in the expiry column,
        # the same date found anywhere on the row, and the cell on its own at two
        # sizes. The column also carries the batch on a second line, and the
        # reader splits the date across cells on a curled photo, which is why the
        # whole row is one of the readings.
        expiry_readings: List[str] = []
        for texts in ([t.text for t in cells.get("expiry", [])],
                      [t.text for t in row.tokens]):
            found = _printed_date(texts)
            if found:
                expiry_readings.append(found)
        expiry_tokens = cells.get("expiry") or []
        date_tok = next((t for t in expiry_tokens if _printed_date([t.text])), None)
        if date_tok is None and expiry_tokens:
            date_tok = max(expiry_tokens, key=lambda t: len(re.findall(r"\d", t.text or "")))
        for scale in _CELL_SCALES:
            found = _printed_date([_read_around(gray, engine, date_tok, scale)])
            if found:
                expiry_readings.append(found)
        value, seen = agree(expiry_readings)
        if value:
            item.expiry = value
        elif seen:
            item.notes.append("صلاحية غير مؤكدة - لم تُسجَّل")
            item.notes.append("قرأتها: " + " / ".join(seen[:3]))
        for role, field in (("unit_price", "unit_price"), ("sell_price", "sell_price"),
                            ("discount", "discount_primary")):
            value = " ".join(t.text.strip() for t in cells.get(role, [])).strip()
            number = re.match(r"^\d+(?:[.,]\d+)?$", value)
            if number:
                setattr(item, field, float(number.group(0).replace(",", ".")))
        out.append(item)
    return out


def invoice_number(gray, profile: dict, engine, page_width: float,
                   page_height: float) -> str:
    """The printed invoice number, from the box the profile declares.

    The whole-page pass reads this statement's letterhead as noise, so the
    number is read from its own crop, enlarged, and kept only when it looks like
    the number the page prints (digits, optionally over a slash).
    """
    box = profile.get("invoice_no")
    if not box or gray is None or engine is None:
        return ""
    import cv2
    from ..ports.ocr import recognize_words

    x0 = int(float(box["x0"]) * page_width)
    x1 = int(float(box["x1"]) * page_width)
    y0 = int(float(box["y0"]) * page_height)
    y1 = int(float(box["y1"]) * page_height)
    crop = gray[max(0, y0):y1, max(0, x0):x1]
    if crop.size == 0:
        return ""
    big = cv2.resize(crop, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
    found = recognize_words(engine, big)
    text = " ".join(t.text.strip() for t in found.tokens)
    match = re.search(r"\d{2,5}\s*/\s*\d{2,5}", text)
    if match:
        return re.sub(r"\s+", "", match.group(0))
    digits = re.findall(r"\d{5,}", text)
    return digits[0] if len(digits) == 1 else ""


def read(tokens: Sequence[OcrToken], profile: dict, page_width: float,
         page_height: float) -> Tuple[Optional[TableLayout], Dict[str, object]]:
    """The item rows of one page, cut by the profile's own column ranges."""
    columns = [Column(key=c["role"], label=c.get("label", ""),
                      x0=float(c["x0"]) * page_width, x1=float(c["x1"]) * page_width,
                      order=i, cx=(float(c["x0"]) + float(c["x1"])) * page_width / 2.0,
                      keys=[c["role"]])
               for i, c in enumerate(profile["columns"])]
    roles = {c.key for c in columns}
    rows = cluster_rows(tokens)

    body: List[Row] = []
    started = False
    for row in rows:
        if _footer(row):
            if started:
                break
            continue
        cells = _cells(row, columns)
        name = " ".join(t.text for t in cells.get("name", []))
        expiry = " ".join(t.text for t in cells.get("expiry", []))
        qty = " ".join(t.text for t in cells.get("qty", []))
        if not started:
            # the body begins at the first line that carries an item: a name and
            # a printed date or quantity beside it. Everything above is letterhead.
            # the body starts at the first line that belongs to an item: a
            # printed date in the expiry column, or a name with a quantity beside
            # it. The date alone is enough because this supplier prints the date
            # on the line above the product name.
            if (_DATE_LIKE.search(expiry)
                    or (sum(ch.isalpha() for ch in name) >= 2
                        and re.fullmatch(r"\s*\d{1,3}\s*", qty or ""))):
                started = True
            else:
                continue
        kept = [t for role in roles for t in cells.get(role, [])]
        if not kept:
            continue
        body.append(Row(tokens=kept, y0=min(t.bbox[1] for t in kept),
                        y1=max(t.bbox[3] for t in kept)))
    line_cells = []
    for row in body:
        cells = _cells(row, columns)
        line_cells.append((round(row.cy),
                           " ".join(t.text for t in cells.get("name", []))[:22],
                           " ".join(t.text for t in cells.get("qty", []))[:10],
                           " ".join(t.text for t in cells.get("expiry", []))[:12]))
    if body:
        # One item is printed over two or three lines: on his statement
        # SACROFER's name takes two lines, its batch sits on the first and its
        # price on the second. Neither the line pitch nor which cells are filled
        # separates the items - measured on his photo the gaps inside an item and
        # between items overlap (24 to 56 px), and the price column reads as
        # noise on half the lines. What does separate them is the printed date:
        # every item prints its expiry once, on its first line, and the lines
        # under it carry no date at all. So an item starts where a long number
        # appears in the expiry column and the line above it had none.
        grouped: List[Row] = []
        previous_had_date = True
        for row in body:
            cells = _cells(row, columns)
            expiry = " ".join(t.text for t in cells.get("expiry", []))
            # a calendar date, not any long number: the batch printed under the
            # date is six digits, and treating it as a date split SACROFER's own
            # two lines into two items
            has_date = bool(re.search(r"(?:19|20)\d{6}", expiry))
            if grouped and not (has_date and not previous_had_date):
                grouped[-1].tokens.extend(row.tokens)
                grouped[-1].y1 = max(grouped[-1].y1, row.y1)
            else:
                grouped.append(row)
            previous_had_date = has_date
        body = grouped
        kept_groups: List[Row] = []
        for row in body:
            cells = _cells(row, columns)
            if sum(ch.isalpha() for ch in " ".join(t.text for t in cells.get("name", []))) >= 2:
                kept_groups.append(row)
        body = kept_groups
    if not body:
        return None, {"profile": profile.get("id"), "reason": "no item line matched the profile"}
    layout = TableLayout(columns=columns, rows=body, header_rows=[], direction="rtl")
    return layout, {"profile": profile.get("id"), "supplier": profile.get("title", ""),
                    "rows": len(body),
                    "groups": len(body), "line_cells": line_cells}
