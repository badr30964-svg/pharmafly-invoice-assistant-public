"""Per-supplier column templates, read from the letterhead.

His work runs on about five suppliers, the same ones every day, so a handful of
layouts covers most of the volume. The item table's printed heading row does not
survive these phone photos (measured: "cllaaYi peak ual) Ayal Laluall" on a
Healthy sheet), but the letterhead does, and the column order for a given
supplier is fixed. So the template is the supplier's column order and nothing
else: no product names, no values, no row counts, nothing learned from a sample
page except which printed column means what.

Columns are located at run time from the x positions of the recognised words, so
a template is a list of meanings in printed order, not a list of pixel positions,
and it survives a different photo of the same sheet.

A supplier the program does not recognise is refused in Arabic, never guessed at.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from .. import messages_ar
from ..ports.ocr import OcrToken
from .normalize import normalize_arabic
from .table_detect import Column, Row, TableLayout, cluster_rows

# Printed right to left, as the sheet reads: the code is the rightmost column.
# Taken off the Healthy sheet's own heading row and the block headings above it,
# and from two suppliers' own sheets.
TEMPLATES = {
    "layout_c": ("code", "name", "qty", "qty_total", "bonus", "discount",
                "total", "margin", "pharmacist_discount"),
    "layout_a": ("name", "supplier", "qty", "price", "batch", "expiry",
                       "discount", "total"),
    "layout_b": ("code", "name", "qty", "unit_price", "sell_price", "batch",
                "expiry", "discount", "total"),
}

# Letterhead markers, as they come back from the OCR. Arabic is normalised, Latin
# is lower-cased. These are the supplier's own names, not a filename or a hint.
# Empty on purpose: this public copy carries no supplier's name or letterhead.
# Fill these in with the letterheads you work with, and `identify` starts
# recognising them; until then every page is read by the general reader.
MARKERS: Tuple[Tuple[str, Tuple[str, ...]], ...] = ()


class SupplierUnknown(Exception):
    """The page carries no letterhead the program knows: refuse, do not guess."""

    def __init__(self, message: str = messages_ar.SUPPLIER_UNKNOWN_AR):
        super().__init__(message)
        self.message_ar = message


def identify(tokens: Sequence[OcrToken], page_height: float = 0.0,
             top_ratio: float = 0.35) -> Optional[str]:
    """Which supplier this page belongs to, from its letterhead.

    Only the top of the page is read: the letterhead is there, and a supplier's
    name appearing lower down is more likely to be a product line.
    """
    limit = page_height * top_ratio if page_height else float("inf")
    head = [t for t in tokens if t.cy <= limit]
    haystack = " ".join(normalize_arabic(t.text).lower() + " " + t.text.lower()
                        for t in head)
    for key, markers in MARKERS:
        for marker in markers:
            needle = normalize_arabic(marker).lower()
            if needle and needle in haystack:
                return key
    return None


def _column_centres(rows: Sequence[Row], page_width: float,
                    gap_ratio: float = 0.010,
                    min_support: int = 2) -> List[Tuple[float, int]]:
    """Where the printed columns actually sit, from the words' x positions.

    A column is a run of word centres closer together than a fraction of the
    page width. The fraction is relative, so the same code works on a 3000 px
    photo and a 2480 px scan, and the result is a list of positions, never a
    stored pixel value.

    0.010 is the fraction at which the Healthy build page (image-053952a1) shows
    the nine printed columns its template names: 2850, 2624, 2387, 1918, 1410,
    1358, 1134, 903, 365. It was fixed on that page and then left alone, which is
    the point of a holdout.
    """
    toks = [t for r in rows for t in r.tokens if (t.text or "").strip()]
    if not toks:
        return []
    ordered = sorted(toks, key=lambda t: t.cx)
    gap = max(page_width * gap_ratio, 8.0)
    groups: List[List[OcrToken]] = [[ordered[0]]]
    for tok in ordered[1:]:
        if tok.cx - groups[-1][-1].cx <= gap:
            groups[-1].append(tok)
        else:
            groups.append([tok])
    centres = []
    for grp in groups:
        if len(grp) < min_support:
            continue
        centres.append((sum(t.cx for t in grp) / len(grp), len(grp)))
    return centres


def layout_from_template(tokens: Sequence[OcrToken], supplier: str,
                         page_width: float, page_height: float = 0.0
                         ) -> Optional[TableLayout]:
    """The table, with its columns keyed by the supplier's printed order.

    Returns None when the page does not show the number of columns the template
    names: a template that has to be stretched or squeezed to fit is not a
    template any more, and guessing which column is which is exactly what this
    must not do.
    """
    meanings = TEMPLATES.get(supplier)
    if not meanings:
        return None
    rows = cluster_rows(tokens)
    if len(rows) < 4:
        return None
    body = rows[1:]                      # the letterhead is not a table row
    centres = _column_centres(body, page_width)
    if len(centres) != len(meanings):
        return None
    # printed right to left: the rightmost column is the first meaning
    centres.sort(key=lambda kv: kv[0], reverse=True)
    columns: List[Column] = []
    for i, ((cx, support), key) in enumerate(zip(centres, meanings)):
        columns.append(Column(key=key, label=key, x0=cx, x1=cx, cx=cx,
                              order=i, keys=[key]))
    for i, col in enumerate(columns):
        right = page_width if i == 0 else (columns[i - 1].centre + col.centre) / 2.0
        left = 0.0 if i == len(columns) - 1 else (col.centre + columns[i + 1].centre) / 2.0
        col.x0, col.x1 = left, right
    return TableLayout(columns=columns, rows=body, header_rows=[rows[0]],
                       direction="rtl")


class TableNotFound(Exception):
    """A real invoice whose item table could not be located on the page."""

    def __init__(self, message: str = messages_ar.TABLE_NOT_FOUND_AR):
        super().__init__(message)
        # carried on the exception so the screen can show this sentence instead
        # of a generic one: he can act on "photograph the whole page"
        self.message_ar = message


class NotAPurchaseInvoice(Exception):
    """The page is a price list, not a purchase invoice."""

    def __init__(self, message: str = messages_ar.PRICE_LIST_AR):
        super().__init__(message)
        self.message_ar = message


# The document's own printed title, and nothing inferred from structure. A price
# sheet that reaches the reader would enter every line as a purchase, which is
# silent wrong work; an invoice that omits an expiry column must not be refused,
# so the title is the only signal used.
PRICE_LIST_TITLES = ("بيان اسعار", "بيان أسعار", "قائمة اسعار", "قائمة أسعار",
                     "عرض سعر", "عرض أسعار", "price list", "pricelist")


def _flat(text: str) -> str:
    t = normalize_arabic(text or "")
    return " ".join(t.split())


def document_title(tokens: Sequence[OcrToken], page_height: float) -> Optional[str]:
    """The printed title of the page, if it names a price list.

    Only the top third of the page is searched: a purchase invoice can mention a
    price list in its footer, and that is not the document's name. Words on one
    printed line are read right to left, as Arabic is, so "بيان" and "اسعار" on
    the same line become "بيان اسعار" rather than the other way round.
    """
    if page_height <= 0:
        return None
    top = [t for t in tokens if t.cy <= page_height * 0.33 and (t.text or "").strip()]
    if not top:
        return None
    top.sort(key=lambda t: t.cy)
    lines: List[List[OcrToken]] = [[top[0]]]
    for tok in top[1:]:
        # compare with the line's own centre, not with the last word added: the
        # words of a dense letterhead are a few pixels apart, so chaining would
        # walk down the page and call the whole band one line
        centre = sum(t.cy for t in lines[-1]) / len(lines[-1])
        if abs(tok.cy - centre) <= 18.0:
            lines[-1].append(tok)
        else:
            lines.append([tok])
    for line in lines:
        words = [_flat(t.text) for t in sorted(line, key=lambda t: -t.cx)]
        words = [w for w in words if w]
        joined = " ".join(words)
        for title in PRICE_LIST_TITLES:
            flat = _flat(title)
            if not flat:
                continue
            if flat in joined:
                return title
            # the printer puts other words on the same line ("... بيان 0 اسعار
            # العنوان"), so a title also matches when all of its words are on
            # that one line
            parts = flat.split()
            if len(parts) > 1 and all(p in words for p in parts):
                return title
    return None
