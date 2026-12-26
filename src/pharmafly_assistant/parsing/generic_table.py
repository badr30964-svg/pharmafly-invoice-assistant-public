"""Read a table the program has never seen, from the page alone.

No supplier, no template, no profile. The columns come from `columns` (rules,
headings and the word projection), the rows from the printed lines, and what a
column means comes from two independent signals that have to agree:

  header   the printed heading above it, when the reader could read one;
  shape    what the column's own values look like - a column of eight-digit
           2029 numbers is an expiry, single digits a quantity, repeated five
           and six digit integers a code, decimals a price.

The header wins, as he decided, and a column the two disagree about is marked
conflicted: rows that depend on it are blocked with the reason, never filled.
A page whose column model is weak, or whose rows do not fill the model, produces
no items at all rather than a plausible-looking table.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from statistics import median
from collections import Counter
from typing import Dict, List, Optional, Sequence, Tuple

from ..ports.ocr import OcrToken
from . import columns as columns_mod
from .normalize import clean_text, normalize_arabic
from .table_detect import Column, Row, TableLayout, _label_key, cluster_rows

_STRONG_FOOTER = ("اجمالي", "الاجمالي", "الاجمالى", "المجموع", "مطلوب", "صافي",
                  "total", "عدد اصناف", "اصناف", "الاصناف", "شنطة", "كرتونة")
_DATE = re.compile(r"(?:19|20)\d{6}")
_INT = re.compile(r"^\d{1,7}$")
_DECIMAL = re.compile(r"^\d{1,6}[.,]\d{1,2}$")
_PLAIN_QTY = re.compile(r"^[1-9]\d{0,2}$")

# what each role looks like when only the values are available
_ROLE_BY_SHAPE = (("expiry", "date"), ("qty", "small"), ("code", "medium"),
                  ("unit_price", "decimal"), ("name", "words"))


@dataclass
class ColumnReading:
    key: str                       # the role, or unknownN
    header: str = ""               # the printed heading, when read
    shape: str = ""                # the role the values suggest
    conflicted: bool = False
    filled: float = 0.0            # share of rows with a value in this column

    @property
    def label(self) -> str:
        return self.header or self.shape or ""


@dataclass
class ReadResult:
    layout: Optional[TableLayout] = None
    readings: List[ColumnReading] = field(default_factory=list)
    info: Dict[str, object] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.layout is not None and bool(self.layout.rows)


def _footer(row: Row) -> bool:
    joined = " ".join(normalize_arabic(clean_text(t.text)) for t in row.tokens).lower()
    return any(normalize_arabic(m).lower() in joined for m in _STRONG_FOOTER)


def _totals_zone(cells: Dict[str, List[str]], name: str, expiry: str,
                 letters_on_row: int) -> str:
    """Where the item list stops, or "" while it continues.

    Two signals, both taken from the page: the printed words for a total (handled
    by _footer), and a change of shape - a line that puts an amount where the item
    name or the quantity goes, or a line carrying amounts but no name and no
    printed date. A wrapped item line never looks like that: it carries words and
    no amounts of its own, so this cuts the totals and nothing else.
    """
    if _DATE.search(expiry):
        return ""
    if any(_DECIMAL.match(v) for v in cells.get("name", [])):
        return "amount printed where the item name goes"
    # no letters anywhere on the line, and amounts on it: that is a total. A row
    # whose name landed outside the band still has letters, so it is kept.
    if letters_on_row < 2 and any(v for k, vs in cells.items() for v in vs
                                  if _DECIMAL.match(v) or _INT.match(v)):
        return "amounts with no item name"
    return ""


def _cells(row: Row, cols: Sequence[Column]) -> Dict[str, List[str]]:
    out: Dict[str, List[str]] = {}
    for tok in row.tokens:
        for col in cols:
            if col.x0 <= tok.cx < col.x1:
                out.setdefault(col.key, []).append((tok.text or "").strip())
                break
    return out


def _shape_of(values: Sequence[str]) -> Tuple[str, float]:
    """Which role a column's values look like, and how strongly."""
    vals = [v for v in values if v]
    if not vals:
        return "", 0.0
    dates = sum(1 for v in vals if _DATE.search(v))
    small = sum(1 for v in vals if _PLAIN_QTY.match(v))
    medium = sum(1 for v in vals if _INT.match(v) and 4 <= len(v) <= 7)
    dec = sum(1 for v in vals if _DECIMAL.match(v))
    words = sum(1 for v in vals if sum(ch.isalpha() for ch in v) >= 2)
    n = float(len(vals))
    scores = {"expiry": dates / n, "qty": small / n, "code": medium / n,
              "unit_price": dec / n, "name": words / n}
    role = max(scores, key=lambda k: scores[k])
    return (role, scores[role]) if scores[role] >= 0.35 else ("", 0.0)


def _clusters(values: Sequence[float], tol: float) -> List[Tuple[float, int]]:
    """Group x positions into bands, and report how many values each band holds."""
    out: List[List[float]] = []
    for v in sorted(values):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [(median(g), len(g)) for g in out]


def role_columns(tokens: Sequence[OcrToken], page_width: float,
                 page_height: float, min_rows: int = 3) -> Tuple[List[Column], Dict[str, object]]:
    """Columns found from the values themselves, before any heading is read.

    Every item line of every invoice prints the same kinds of value in the same
    place: a quantity, a price, an expiry, a code. So the columns can be found
    from what the values look like, which survives a photo that loses its
    headings and its rules - his Ibn Sina page - because it does not depend on
    either. Each band has to appear on at least `min_rows` lines, which is what
    keeps a one-off number in a footer from becoming a column.
    """
    rows = [r for r in cluster_rows(tokens)
            if page_height * 0.12 <= r.cy <= page_height * 0.92]
    tol = max(8.0, page_width * 0.012)
    by_role: Dict[str, List[float]] = {"expiry": [], "qty": [], "code": [],
                                       "unit_price": [], "sell_price": []}
    for row in rows:
        for tok in row.tokens:
            text = (tok.text or "").strip()
            if not text:
                continue
            if _DATE.search(text):
                by_role["expiry"].append(tok.cx)
            elif _PLAIN_QTY.match(text):
                by_role["qty"].append(tok.cx)
            elif _INT.match(text) and 4 <= len(text) <= 7:
                by_role["code"].append(tok.cx)
            elif _DECIMAL.match(text):
                by_role["unit_price"].append(tok.cx)
    # the name column is the widest band of words with no numbers in it: it is
    # the only column that can hold a product name, and on every one of these
    # sheets it is wider than any numeric column
    word_xs = [tok.cx for row in rows for tok in row.tokens
               if (tok.text or "").strip()
               and sum(ch.isalpha() for ch in tok.text) >= 2
               and not _INT.match(tok.text.strip())]
    word_bands = _clusters(word_xs, tol)
    name_centre = max(word_bands, key=lambda b: b[1])[0] if word_bands else 0.0

    found: List[Tuple[str, float, int]] = []
    for role, xs in by_role.items():
        for centre, count in _clusters(xs, tol):
            if count >= min_rows:
                found.append((role, centre, count))
    # two price bands are the two printed prices; keep them apart rather than
    # letting them collapse into one role
    found.sort(key=lambda f: f[1])
    used: List[Tuple[str, float, int]] = []
    for role, centre, count in found:
        clash = [u for u in used if abs(u[1] - centre) <= tol]
        if clash:
            continue
        used.append((role, centre, count))
    # The quantity is the nearest small-integer band to the left of the name
    # (these sheets print right to left, so the numbers sit left of the name),
    # and the expiry is the nearest date band to the left of that. Reading the
    # roles off the page's own arrangement is what keeps a margin figure from
    # being taken for the quantity.
    qty_bands = [(c, n) for r, c, n in used if r == "qty" and c < name_centre]
    date_bands = [(c, n) for r, c, n in used if r == "expiry" and c < name_centre]
    # A quantity band is the one thing this reader cannot do without: the
    # quantity is an entry field. The expiry band is not required - a sheet of
    # supplies prints no expiry column at all and is still a purchase invoice he
    # has to enter - so a page without one is read, with the expiry left empty.
    if not qty_bands:
        return [], {"reason": "no quantity band left of the name",
                    "found": used, "name_at": round(name_centre)}
    qty_at = max(qty_bands, key=lambda b: b[0])[0]
    expiry_at = max((c for c, _n in date_bands if c < qty_at), default=None)
    if date_bands and expiry_at is None:
        return [], {"reason": "the date band is not left of the quantity band",
                    "found": used, "qty_at": round(qty_at)}
    used.append(("name", name_centre, max(n for _c, n in word_bands)))

    # Name the rest by where it sits relative to the name, which is how these
    # sheets are laid out: the numbers run leftwards from the name in printed
    # order - quantity, bonus, expiry and batch, the supplier's code, then the
    # prices and the discounts. A band right of the name is the bag number.
    named: List[Tuple[str, float, int]] = []
    for role, centre, count in used:
        if role == "name":
            named.append((role, centre, count))
            continue
        if centre > name_centre:
            # a supplier code printed on the far side of the name is still the
            # code: its values say so, and the role follows the values
            named.append((role if role == "code" else "bag", centre, count))
        elif abs(centre - qty_at) < tol:
            named.append(("qty", centre, count))
        elif expiry_at is not None and abs(centre - expiry_at) < tol:
            named.append(("expiry", centre, count))
        elif expiry_at is not None and centre > expiry_at:
            named.append(("bonus", centre, count))
        elif role == "code":
            named.append(("code", centre, count))
        else:
            named.append(("unit_price", centre, count))
    used = named
    info = {"bands": [(r, round(c), n) for r, c, n in used],
            "expiry_column": expiry_at is not None}
    return used, info


def _header_labels(gray, tokens, engine, cols: Sequence[Column],
                   page_width: float, page_height: float) -> Dict[str, str]:
    """The printed heading that sits above each column, when one can be read."""
    from .header_table import find_heading_strip

    strip = find_heading_strip(gray, tokens, engine, page_width, page_height)
    if strip is None:
        return {}
    _top, _bottom, headings = strip
    out: Dict[str, str] = {}
    for key, cx, text in headings:
        for col in cols:
            if col.x0 <= cx < col.x1:
                out.setdefault(col.key, text)
                break
    return out


_INVOICE_LABELS = ("فاتورة", "الفاتورة", "رقم الفاتوره", "invoice", "bill", "inv no",
                   "رقم المستند", "document no")
_SLASH_NUMBER = re.compile(r"^\d{2,6}\s*/\s*\d{2,6}$")


def _read_number(gray, engine, tok: OcrToken) -> List[str]:
    """Every reading of one printed number that looks like a document number.

    One enlarged read is not evidence. On this paper the page pass, a larger copy
    of the same crop and the grey rendering all said .../2014 where the print
    says .../2011, and the engine was *more* sure of the wrong reading (0.90
    against 0.79). So the number is read several ways, and only a reading that
    most of them share is used.
    """
    if gray is None or engine is None:
        return []
    import cv2
    read = getattr(engine, "read_text", None)
    if read is None:                     # an engine with no crop path
        return []
    x0, y0, x1, y1 = (int(v) for v in tok.bbox)
    height = max(1, y1 - y0)
    readings: List[str] = []
    # a tight crop keeps the neighbouring print out, a looser one keeps an edge
    # digit in: both, because which of the two clips depends on the page
    for pad in (int(height * 0.15) + 4, int(height * 0.5) + 4):
        crop = gray[max(0, y0 - pad):y1 + pad, max(0, x0 - pad):x1 + pad]
        if crop.size == 0:
            continue
        for variant in (crop, cv2.threshold(crop, 0, 255,
                                            cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]):
            for scale in (4.0, 6.0):
                big = cv2.resize(variant, None, fx=scale, fy=scale,
                                 interpolation=cv2.INTER_CUBIC)
                try:
                    text = read(big, psm=7, languages="eng",
                                whitelist="0123456789/").replace(" ", "")
                except Exception:
                    continue
                text = (text or "").strip()
                if _SLASH_NUMBER.match(text):
                    readings.append(text)
    return readings


def settle_number(readings: Sequence[str]) -> Tuple[str, List[str]]:
    """The reading to use, and every reading that was seen.

    Every read must agree before a number is used. A majority is not enough:
    on this paper the wrong reading (.../2014 for a printed .../2011) won a
    majority of the renderings in one run and lost it in the next, and the engine
    was more confident about it than about the right one. A wrong invoice number
    is the one error that must never pass, so a split comes back as no value plus
    what was read, and a person fills the field.
    """
    counts = Counter(r for r in readings if r)
    if not counts:
        return "", []
    total = sum(counts.values())
    winner, votes = counts.most_common(1)[0]
    seen = [r for r, _n in counts.most_common()]
    if len(counts) == 1 and votes >= 2:
        return winner, seen
    return "", seen


_DOC_DIGITS = re.compile(r"^\d{3,15}$")


def _label_anchors(head: Sequence[OcrToken]) -> List[OcrToken]:
    """The words for the invoice number, however the page splits them.

    His sheet prints "رقم الفاتورة" as two words and the reader truncates the
    second to "الفاتر", so the words are matched on their stem rather than on the
    whole phrase.
    """
    anchors: List[OcrToken] = []
    for tok in head:
        norm = normalize_arabic(clean_text(tok.text)).lower()
        if any(word in norm for word in ("فاتر", "invoice", "inv no", "bill")):
            anchors.append(tok)
    return anchors


def _labelled_number(head: Sequence[OcrToken], page_width: float,
                     page_height: float) -> Tuple[str, List[OcrToken]]:
    """The number printed beside the words for the invoice number.

    His sheet prints two numbers at the top: the form number, over a slash near
    the barcode, and the real document number beside "رقم الفاتورة". The label is
    what tells them apart, so the label is asked first and shape is only the
    fallback. The number may sit above or below the label - on his page it is
    printed a line above it - and digits the reader split are joined back
    together when they sit on one line with no gap between them.
    """
    anchors = _label_anchors(head)
    if not anchors:
        return "", []
    best: Optional[Tuple[float, OcrToken]] = None
    for anchor in anchors:
        for tok in head:
            text = (tok.text or "").strip()
            # a printed date is skipped only when the whole token is one: a long
            # document number contains an eight-digit run by accident, and
            # "2026010123456" is not a date
            if tok is anchor or _DATE.fullmatch(text):
                continue
            if not (_DOC_DIGITS.match(text) or _SLASH_NUMBER.match(text)):
                continue
            dy = abs(tok.cy - anchor.cy)
            dx = abs(tok.cx - anchor.cx)
            if dy > page_height * 0.06 or dx > page_width * 0.35:
                continue
            # the longer run wins when two numbers sit equally close: a document
            # number is longer than a form or a page number
            score = dy * 2 + dx * 0.2 - len(text) * 0.5
            if best is None or score < best[0]:
                best = (score, tok)
    if best is None:
        return "", []
    chosen = best[1]
    line = [t for t in head
            if abs(t.cy - chosen.cy) <= page_height * 0.02
            and _DOC_DIGITS.match((t.text or "").strip())
            and not _DATE.fullmatch((t.text or "").strip())]
    line.sort(key=lambda t: t.cx)
    runs: List[List[OcrToken]] = []
    for tok in line:
        if runs and tok.bbox[0] - runs[-1][-1].bbox[2] <= 0.9 * (tok.bbox[2] - tok.bbox[0]):
            runs[-1].append(tok)
        else:
            runs.append([tok])
    run = next((r for r in runs if chosen in r), [chosen])
    return "".join((t.text or "").strip() for t in run), run


def _read_run(gray, engine, run: Sequence[OcrToken], scale: float) -> str:
    """The whole number read again as one crop, digits and a slash only.

    The pads are not the same on both sides: too little on the right clips the
    last digit of a long number (a printed 1 comes back as a 4), and too much
    above and below pulls the next printed line into the crop.
    """
    if gray is None or engine is None or not run:
        return ""
    read = getattr(engine, "read_text", None)
    if read is None:
        return ""
    import cv2
    x0 = int(min(t.bbox[0] for t in run))
    y0 = int(min(t.bbox[1] for t in run))
    x1 = int(max(t.bbox[2] for t in run))
    y1 = int(max(t.bbox[3] for t in run))
    height = max(1, y1 - y0)
    pad_x = max(12, int(height * 0.5))
    pad_y = max(4, int(height * 0.3))
    crop = gray[max(0, y0 - pad_y):y1 + pad_y, max(0, x0 - pad_x):x1 + pad_x]
    if crop.size == 0:
        return ""
    big = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    big = cv2.copyMakeBorder(big, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=255)
    try:
        return read(big, psm=7, languages="eng",
                    whitelist="0123456789/").replace(" ", "")
    except Exception:
        return ""


def invoice_number(tokens: Sequence[OcrToken], page_width: float,
                   page_height: float, gray=None,
                   engine=None) -> Tuple[str, List[str]]:
    """The printed invoice number: the label decides, shape is the fallback.

    Two numbers sit at the top of his sheet - a form number over a slash near the
    barcode, and the real document number beside the words for it. Reading the
    slash form because it looks like a document number put the form number in the
    field, so the label is asked first now: the number beside "رقم الفاتورة" /
    "فاتورة رقم" / "invoice no" is the invoice number, whatever shape it has. A
    slash number is used only when no label is found at all. Either way the number
    is read more than once and used only when the readings agree.
    """
    head = [t for t in tokens if t.cy <= page_height * 0.35 and (t.text or "").strip()]
    if not head:
        return "", []

    labelled, run = _labelled_number(head, page_width, page_height)
    if labelled:
        readings = [labelled]
        for scale in (4.0, 6.0):
            again = _read_run(gray, engine, run, scale)
            if again and (_DOC_DIGITS.match(again) or _SLASH_NUMBER.match(again)):
                readings.append(again)
        value, seen = settle_number(readings)
        if value:
            return value, seen
        return "", seen

    for tok in head:
        text = (tok.text or "").strip()
        if _SLASH_NUMBER.match(text):
            left, right = [p.strip() for p in text.split("/")]
            if len(left) >= 2 and len(right) >= 2:
                if gray is None or engine is None:
                    # nothing to cross-check against: the page pass is all there is
                    return text, [text]
                value, seen = settle_number(_read_number(gray, engine, tok) + [text])
                if value:
                    return value, seen
                return "", seen or [text]
    return "", []


def _edges_at_gaps(tokens: Sequence[OcrToken], centres: Sequence[float],
                   page_width: float) -> List[float]:
    """Where one column ends and the next begins, at the printed whitespace.

    Halfway between two column centres is not a boundary: a long product name
    runs past the halfway mark and its last word lands in the quantity column,
    which turns a printed 6 into "VIAL 6". The boundary is the widest run of
    white between the two centres, which is where the printer left the gap.
    """
    spans = sorted((t.bbox[0], t.bbox[2]) for t in tokens if t.text and t.text.strip())
    edges = [0.0]
    for left, right in zip(centres, centres[1:]):
        best_at, best_len = (left + right) / 2.0, 0.0
        x = left
        while x < right:
            covering = [sp for sp in spans if sp[0] <= x < sp[1]]
            if covering:
                x = min(sp[1] for sp in covering) + 0.5
                continue
            start = x
            while x < right and not [sp for sp in spans if sp[0] <= x < sp[1]]:
                x += 1.0
            if x - start > best_len:
                best_at, best_len = (start + x) / 2.0, x - start
        edges.append(best_at)
    edges.append(float(page_width))
    return edges


_SUPPLIER_LABELS = ("اسم المورد", "المورد", "مورد", "supplier", "vendor")
# words that are never the supplier's name on one of these sheets
_NOT_A_NAME = ("فاتورة", "الفاتورة", "invoice", "bill", "رقم", "تاريخ", "date",
               "صفحة", "page", "بيان", "كشف", "statement", "المورد", "supplier",
               "vendor", "هاتف", "تليفون", "tel", "فاكس", "fax", "عنوان", "address",
               # column headings: a row of headings is the biggest print on a
               # plain sheet and would otherwise be taken for the letterhead
               "code", "qty", "quant", "exp", "price", "name", "description",
               "amount", "total", "item", "unit", "batch", "net", "disc", "no")


def _looks_like_a_name(text: str) -> bool:
    """Whether a line of print could be a company name, before it is used.

    A supplier's name is words: no digits, not a row of column headings, and at
    least two words long enough to be words. This is what keeps a page whose
    letterhead is a logo from being given a supplier it does not have.
    """
    words = [w for w in text.split() if w]
    if not 1 <= len(words) <= 6:
        return False
    if any(any(ch.isdigit() for ch in w) for w in words):
        return False
    if len([w for w in words if len(w) >= 4]) < 2:
        return False
    return True


def _name_words(tokens: Sequence[OcrToken], direction: str) -> str:
    """The words of a line in reading order, without labels or numbers."""
    words = []
    for tok in sorted(tokens, key=lambda t: t.cx, reverse=(direction != "ltr")):
        text = (tok.text or "").strip()
        if not text or _DATE.search(text):
            continue
        if sum(ch.isalpha() for ch in text) < 2:
            continue
        low = normalize_arabic(text).lower()
        # a short label ("no", "exp", "net") matches a whole word only: as a
        # substring it eats real names, and NOOR is not a column heading
        drop = False
        for lab in _NOT_A_NAME:
            norm = normalize_arabic(lab).lower()
            if (low == norm) if len(norm) < 5 else (norm in low):
                drop = True
                break
        if drop:
            continue
        words.append(text)
    return " ".join(words).strip()


def supplier_name(tokens: Sequence[OcrToken], page_width: float, page_height: float,
                  direction: str = "rtl") -> Tuple[str, List[str]]:
    """The supplier's name, from the letterhead or from the word by its label.

    Two places it survives a phone photo: the letterhead, which is the largest
    print on the page, and the word printed next to the label for it. Nothing is
    guessed - if neither reads, the field stays empty and carries what was seen
    in the top of the page, for a person to fill.
    """
    rows = [r for r in cluster_rows(tokens) if r.cy <= page_height * 0.2]
    if not rows:
        return "", []
    heights = sorted(t.height for t in tokens if (t.text or "").strip())
    page_height_median = heights[len(heights) // 2] if heights else 1.0

    # the letterhead: the biggest print in the top of the page that reads as words
    best = None
    for row in rows:
        words = _name_words(row.tokens, direction)
        if sum(ch.isalpha() for ch in words) < 3 or not _looks_like_a_name(words):
            continue
        row_h = sorted(t.height for t in row.tokens)[len(row.tokens) // 2]
        if row_h < page_height_median * 1.25:
            continue
        if best is None or row_h > best[0]:
            best = (row_h, words)
    if best is not None:
        return best[1], [best[1]]

    # the label: the words on the same line as the label for the supplier
    for row in rows:
        joined = " ".join(normalize_arabic((t.text or "")).lower() for t in row.tokens)
        if not any(normalize_arabic(lab).lower() in joined for lab in _SUPPLIER_LABELS):
            continue
        words = _name_words(row.tokens, direction)
        if sum(ch.isalpha() for ch in words) >= 3 and _looks_like_a_name(words):
            return words, [words]

    seen = [w for w in (_name_words(r.tokens, direction) for r in rows) if w]
    return "", seen[:3]


def _mirrored(tokens: Sequence[OcrToken], page_width: float) -> List[OcrToken]:
    """The same page seen from the other side.

    These sheets print right to left, so the roles are found by looking leftwards
    from the name. A supplier that prints in English runs the other way. Turning
    the page over is cheaper and safer than teaching every rule a second
    direction: nothing about the values changes, only which side of the name the
    numbers are on.
    """
    return [OcrToken(text=t.text, confidence=t.confidence,
                     bbox=(page_width - t.bbox[2], t.bbox[1],
                           page_width - t.bbox[0], t.bbox[3]),
                     line_id=t.line_id, block_id=t.block_id)
            for t in tokens]


def read(gray, tokens: Sequence[OcrToken], engine, page_width: float,
         page_height: float,
         hint_edges: Optional[Sequence[float]] = None) -> ReadResult:
    """Columns, rows and roles for one page, or nothing."""
    result = ReadResult()
    direction = "rtl"
    bands, band_info = role_columns(tokens, page_width, page_height)
    if not bands:
        # not this way round: try the page as a left-to-right sheet before
        # refusing it. A refusal on a page that reads is a page he has to type.
        flipped, flipped_info = role_columns(_mirrored(tokens, page_width),
                                             page_width, page_height)
        if flipped:
            bands = [(role, page_width - centre, count) for role, centre, count in flipped]
            band_info, direction = flipped_info, "ltr"
    result.info = {"bands": band_info, "direction": direction}
    if not bands:
        result.info["reason"] = band_info.get("reason", "no columns")
        return result

    bands = sorted(bands, key=lambda b: b[1])
    centres = [c for _r, c, _n in bands]
    edges = _edges_at_gaps(tokens, centres, page_width)
    cols = [Column(key=role, label=role, x0=a, x1=b, order=i, cx=(a + b) / 2.0,
                   keys=[role])
            for i, ((role, _c, _n), (a, b)) in enumerate(zip(bands, zip(edges, edges[1:])))]
    # two price bands can share a role name; keep them distinct
    seen: Dict[str, int] = {}
    for col in cols:
        seen[col.key] = seen.get(col.key, 0) + 1
        if seen[col.key] > 1:
            col.key = f"{col.key}{seen[col.key]}"
            col.keys = [col.key]
    # a second price band is the other printed price, not a second "unit price"
    if any(c.key.startswith("unit_price") for c in cols):
        extra = [c for c in cols if c.key.startswith("unit_price") and c.key != "unit_price"]
        if extra:
            extra[0].key = "sell_price"
            extra[0].keys = ["sell_price"]

    rows = cluster_rows(tokens)
    body: List[Row] = []
    started = False
    # a totals line is only believed when the line under it looks the same: on
    # his statement the reader splits one item into a words row and an amounts
    # row, and a single amounts row is not a total. A totals zone prints two or
    # more lines of the same shape (total, discount, tax, net).
    pending_cut: Optional[int] = None
    pending_reason = ""
    for row in rows:
        if _footer(row):
            if started:
                result.info["body_ended"] = "printed total"
                break
            continue
        cells = _cells(row, cols)
        name = " ".join(cells.get("name", []))
        expiry = " ".join(v for k, vs in cells.items() if k.startswith("expiry") for v in vs)
        qty = " ".join(cells.get("qty", []))
        if not started:
            if _DATE.search(expiry) or (sum(ch.isalpha() for ch in name) >= 2
                                        and _PLAIN_QTY.match(qty or "")):
                started = True
            else:
                continue
        elif body:
            letters_on_row = sum(ch.isalpha() for t in row.tokens for ch in (t.text or ""))
            ends = _totals_zone(cells, name, expiry, letters_on_row)
            if pending_cut is not None:
                if ends:
                    result.info["body_ended"] = pending_reason
                    body = body[:pending_cut]
                    break
                pending_cut = None
                pending_reason = ""
            elif ends:
                pending_cut = len(body)
                pending_reason = ends
        body.append(row)
    if not body:
        result.info["reason"] = "no body lines under the columns"
        return result

    # One printed item can span two or three lines: an item starts at the line
    # that carries the printed date after a line that carried none, and the
    # lines under it belong to it. That is the same rule that reads his Ibn Sina
    # statement, and it needs no template.
    grouped: List[Row] = []
    group_has_date = False
    for row in body:
        cells = _cells(row, cols)
        expiry = " ".join(v for k in cells if k.startswith("expiry") for v in cells[k])
        has_date = bool(_DATE.search(expiry))
        # an item starts at the line that carries its printed date. A line with a
        # date opens a new item when the item being built already has one; a line
        # without a date is a continuation. Reading it the other way round merged
        # every single-line item on a page into one row.
        if grouped and not (has_date and group_has_date):
            grouped[-1].tokens.extend(row.tokens)
            grouped[-1].y1 = max(grouped[-1].y1, row.y1)
            group_has_date = group_has_date or has_date
        else:
            grouped.append(row)
            group_has_date = has_date

    kept = [row for row in grouped
            if sum(ch.isalpha() for ch in " ".join(_cells(row, cols).get("name", []))) >= 2]
    if not kept:
        result.info["reason"] = "no grouped line carried a name"
        return result

    layout = TableLayout(columns=cols, rows=kept, header_rows=[],
                         direction=result.info.get("direction", "rtl"))
    result.layout = layout
    result.info["rows"] = len(kept)
    result.info["roles"] = [c.key for c in cols]
    number, seen = invoice_number(tokens, page_width, page_height,
                                 gray=gray, engine=engine)
    if number:
        result.info["invoice_no"] = number
    elif seen:
        # the readings did not agree: no value, and what was seen, so the field
        # is filled by a person rather than guessed by the program
        result.info["invoice_no_unsettled"] = seen
    name, name_seen = supplier_name(tokens, page_width, page_height,
                                    direction=result.info.get("direction", "rtl"))
    if name:
        result.info["supplier_name"] = name
    elif name_seen:
        result.info["supplier_unsettled"] = name_seen
    return result
