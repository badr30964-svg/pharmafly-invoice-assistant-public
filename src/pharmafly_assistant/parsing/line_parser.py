"""Turn a detected table into InvoiceItem objects.

Two things make this work on real photos:

* **Wrapped names.** A long product name wraps over three or four printed
  lines, while its quantity and price sit on one of them. So rows are grouped:
  a row that carries numbers closes the current item, a row without numbers
  continues it.
* **No guessing.** A value that is not readable stays None, and every field
  keeps the OCR confidence of the words it came from.
"""
from __future__ import annotations

import re
from unicodedata import bidirectional
from statistics import median
from typing import Dict, List, Optional, Sequence, Tuple

from ..models import InvoiceItem
from ..ports.ocr import OcrToken, recognize_words
from .normalize import (clean_text, parse_date, parse_number, parse_quantity,
                        to_ascii_digits)
from .table_detect import Row, TableLayout, is_footer

NUMERIC_KEYS = ("qty", "units", "unit_price", "sell_price", "discount",
                "discount_extra", "tax", "bonus", "total")

_FIELD_MAP = {
    "qty": "quantity",
    "units": "units",
    "unit_price": "unit_price",
    "sell_price": "sell_price",
    "discount": "discount_primary",
    "discount_extra": "discount_extra",
    "tax": "tax",
    "bonus": "bonus",
    "total": "line_total",
}


def _conf(tokens: Sequence[OcrToken]) -> float:
    return sum(t.confidence for t in tokens) / len(tokens) if tokens else 0.0


def name_reading_order(tokens: Sequence[OcrToken], rtl_default: bool = True) -> List[OcrToken]:
    """Order visual word boxes without reversing letters within a word."""
    visual = sorted(tokens, key=lambda token: token.cx)
    kinds = []
    for token in visual:
        classes = [bidirectional(c) for c in token.text if c.isalpha()]
        rtl = sum(c in ("R", "AL") for c in classes)
        ltr = classes.count("L")
        kinds.append("R" if rtl > ltr else "L" if ltr else
                     "N" if any(c.isdecimal() for c in token.text) else "")
    nrtl, nltr = kinds.count("R"), kinds.count("L")
    base = "R" if nrtl > nltr or (nrtl == nltr and rtl_default) else "L"
    # A digit beside a Latin word stays with its Latin run. An isolated number
    # retains its position relative to the Arabic words around it.
    for i, kind in enumerate(kinds):
        if kind not in ("N", ""):
            continue
        left = next((k for k in reversed(kinds[:i]) if k in ("L", "R")), base)
        right = next((k for k in kinds[i+1:] if k in ("L", "R")), base)
        if kind == "N" and (left == "L" or right == "L"):
            kinds[i] = "L"
        else:
            kinds[i] = left if left == right else base
    runs: List[Tuple[str, List[OcrToken]]] = []
    for tok, kind in zip(visual, kinds):
        if not runs or runs[-1][0] != kind:
            runs.append((kind, []))
        runs[-1][1].append(tok)
    if base == "R":
        runs.reverse()
    return [t for kind, run in runs for t in (reversed(run) if kind == "R" else run)]


def _by_key(cells: Dict[str, List[OcrToken]], base: str) -> List[OcrToken]:
    out: List[OcrToken] = []
    for k, toks in cells.items():
        if k == base or k.startswith(base + "#"):
            out.extend(toks)
    return out


ANCHOR_KEYS = ("unit_price", "sell_price", "qty", "total")


def group_item_rows(layout: TableLayout) -> List[List[Row]]:
    """Group visual rows into logical items.

    A printed item spans three or four lines: the product name wraps, and the
    quantity, price, batch and expiry sit on whichever of those lines the
    printer centred them on. The price is printed once per item, so the rows
    are cut at each price row and every row after it belongs to that item until
    the next price. Cutting on "a row with numbers after a row with numbers"
    closed items after their first line and truncated every name.
    """
    if layout.row_source == "receipt_spans":
        return [[r] for r in layout.rows]
    if getattr(layout, "row_source", "") == "code_column":
        # One item per printed item line. A line is an item line when the page
        # puts a code or a quantity on it; a line with neither is the wrapped
        # remainder of the name above it, so it joins that item. Nothing depends
        # on a code being readable: a row with a quantity starts an item whether
        # its code was read or not.
        def column(key):
            return next((c for c in layout.columns
                         if c.key == key or key in (c.keys or [])), None)
        code_col, qty_col = column("code"), column("qty")

        def carries(row, col) -> bool:
            return col is not None and any(col.x0 <= t.cx <= col.x1 for t in row.tokens)

        groups: List[List[Row]] = []
        current: List[Row] = []
        for row in layout.rows:
            if not row.tokens:
                continue
            if carries(row, code_col) or carries(row, qty_col):
                if current:
                    groups.append(current)
                current = [row]
            elif current:
                current.append(row)          # wrapped name line of the item above
        if current:
            groups.append(current)
        return groups

    def rows_with(keys) -> List[Row]:
        return [r for r in layout.rows
                if any(layout.cells_for(r).get(k) for k in keys)]

    price_rows = (rows_with(("unit_price",)) + rows_with(("sell_price",))
                  + rows_with(("expiry",)))
    anchors = sorted({id(r): r for r in price_rows}.values(), key=lambda r: r.cy)
    line_h = median([r.height for r in layout.rows]) if layout.rows else 40.0
    deduped: List[Row] = []
    for row in anchors:
        if all(abs(row.cy - other.cy) > 1.5 * line_h for other in deduped):
            deduped.append(row)
    anchors = deduped
    if len(anchors) < 2:
        anchors = rows_with(("qty",))
    if len(anchors) < 2:
        # last resort: any row carrying a number in a numeric column
        anchors = [r for r in layout.rows
                   if any(parse_number(t.text) is not None
                          for t in r.tokens
                          if t.text and t.text.strip()[:1].isdigit())]
    if not anchors:
        return []
    # a price that OCR missed leaves two items in one block: a quantity row
    # well clear of every price row is a second anchor
    line = median([r.height for r in layout.rows]) if layout.rows else 40.0
    for row in rows_with(("qty",)):
        if all(abs(row.cy - a.cy) > 2.5 * line for a in anchors):
            anchors.append(row)
    anchors.sort(key=lambda r: r.cy)

    index = {id(r): i for i, r in enumerate(layout.rows)}
    groups: List[List[Row]] = []
    rows = layout.rows
    anchor_positions = sorted(index[id(a)] for a in anchors)
    first = anchor_positions[0]
    bounds = anchor_positions + [len(rows)]
    for i, start in enumerate(anchor_positions):
        end = bounds[i + 1]
        block = rows[start:end]
        if i == 0:
            block = rows[:start] + block
        block = [r for r in block if not is_footer(r)]
        if block:
            groups.append(block)
    return groups


def _resolve_shared(layout: TableLayout, key: str,
                    toks: List[OcrToken]) -> List[OcrToken]:
    """Separate two fields the printer put in one column.

    On the Ibn Sina statement the batch number and the expiry date are printed
    about 20 px apart, which is finer than OCR can resolve, so one column
    carries both headings. Content tells them apart: a token that parses as a
    date is the expiry, the rest is the batch. Quantity and bonus are the same
    story; there the rightmost number is the quantity.
    """
    shared = layout.keys_of(key)
    if "expiry" in shared and "batch" in shared and len(shared) > 1:
        dates = [t for t in toks if parse_date(t.text)[0]]
        if key == "expiry":
            return dates
        if key == "batch":
            return [t for t in toks if t not in dates]
    # The quantity cell also collects whatever the printer stacked next to it:
    # on the Ibn Sina statement the batch number sits in the same column, and
    # the row parser was reading 263547 (a batch) as the quantity. Content
    # tells them apart: a date is the expiry, a number of six digits or more
    # is a batch or an item code, and a quantity on a pharmacy line is a small
    # count. Nothing is invented - a cell with no small number leaves the
    # quantity empty.
    if "qty" in shared and len(shared) > 1 and any(
            k in shared for k in ("batch", "expiry", "code", "units")):
        dates = [t for t in toks if parse_date(t.text)[0]]
        rest = [t for t in toks if t not in dates]
        nums = [t for t in rest if parse_number(t.text) is not None]
        small = [t for t in nums if 0 < (parse_number(t.text) or 0) < 1000]
        if key == "qty":
            return small[:1]
        if key == "batch":
            big = [t for t in rest if t not in small]
            return big
    if "qty" in shared and "bonus" in shared and len(shared) > 1:
        xs = [t.cx for t in toks]
        if len(xs) > 1 and max(xs) - min(xs) < 8:
            # both digits were read from the same cell crop: the upper one is
            # the quantity, the one printed under it is the bonus
            nums = sorted(toks, key=lambda t: t.cy)
        else:
            nums = sorted(toks, key=lambda t: -t.cx)
        if key == "qty":
            return nums[:1]
        if key == "bonus":
            return nums[1:2]
    return toks


def _cell_tokens(rows: Sequence[Row], layout: TableLayout, base: str,
                 rtl: bool = False) -> List[OcrToken]:
    out: List[OcrToken] = []
    for row in rows:
        cells = layout.cells_for(row)
        toks = _by_key(cells, base)
        if toks:
            if base == "name" and layout.row_source == "receipt_spans":
                # The item row can contain a wrapped name. Order each printed
                # line separately rather than interleaving different y levels.
                lines: List[List[OcrToken]] = []
                for token in sorted(toks, key=lambda t: t.cy):
                    if lines and abs(token.cy - median(t.cy for t in lines[-1])) <= .55 * median(
                            t.height for t in lines[-1]):
                        lines[-1].append(token)
                    else:
                        lines.append([token])
                for line in lines:
                    out.extend(name_reading_order(line, rtl_default=rtl))
            else:
                out.extend(name_reading_order(toks, rtl_default=rtl) if base == "name"
                           else sorted(toks, key=lambda t: t.cx, reverse=rtl))
    return out


def _clean_batch(text: str) -> Optional[str]:
    t = to_ascii_digits(clean_text(text)).replace(" ", "")
    t = re.sub(r"[^0-9A-Za-z/\-]", "", t)
    return t or None


def join_wrapped_names(items: List[InvoiceItem]) -> List[InvoiceItem]:
    """Fold a wrapped second line of a name back into the item it belongs to.

    Measured on his Healthy sheets: the name is printed over two lines, the code
    and the numbers on the first. Read one row at a time that gives a second
    "item" carrying half a name and no numbers at all, which is why a page with
    fifteen printed lines came out as twenty-two items.

    The test is evidence, not length: a row with no quantity, no price, no line
    total, no discount, no batch, no expiry and no barcode cannot be an invoice
    line of its own, so its text belongs to the line above. Nothing is merged on
    a guess about how long a name should be, and a fragment with a single number
    in it is left alone because it might be a real line whose numbers were read
    into another column.
    """
    merged: List[InvoiceItem] = []
    for item in items:
        has_numbers = any(v is not None for v in (
            item.quantity, item.units, item.unit_price, item.sell_price,
            item.discount_primary, item.discount_extra, item.tax, item.bonus,
            item.line_total))
        has_ids = any(bool(v) for v in (item.batch_no, item.expiry, item.barcode))
        if "code_present" in item.notes:
            has_ids = True
        text = (item.raw_name or "").strip()
        if merged and text and not has_numbers and not has_ids:
            previous = merged[-1]
            previous.raw_name = (previous.raw_name + " " + text).strip()
            previous.notes.append("name_wrapped")
            continue
        merged.append(item)
    for i, item in enumerate(merged, start=1):
        item.line_no = i
    return merged


def read_name_crop(image, engine, x0: float, x1: float, y0: float, y1: float) -> str:
    """Read one item row's name from its own crop.

    A page-wide pass asks one engine call to cope with a sheet whose left half is
    dimmer than its right; on the Healthy build page that turns the lower-left
    names into Latin junk ("ys ds a . 400 ane"). The row's own band is a small
    image, so its histogram is the right reference: equalise contrast on the crop
    and read it with Arabic and English. One bad row then cannot affect its
    neighbours either.
    """
    if image is None or engine is None:
        return ""
    import numpy as np
    h, w = image.shape[:2]
    ya, yb = int(max(0, y0 - 8)), int(min(h, y1 + 8))
    xa, xb = int(max(0, x0)), int(min(w, x1))
    if yb - ya < 4 or xb - xa < 8:
        return ""
    crop = image[ya:yb, xa:xb]
    try:
        import cv2
        crop = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(crop)
    except Exception:
        pass
    try:
        result = recognize_words(engine, np.asarray(crop))
    except Exception:
        return ""
    words = [t for t in result.tokens if (t.text or "").strip()]
    words = name_reading_order(words)
    return clean_text(" ".join(t.text for t in words))


def read_row_numbers(image, engine, y0: float, y1: float) -> List[Tuple[int, float]]:
    """Every integer printed on one row, with its x, from the row's own crop.

    The numbers on a row live in columns the name crop stops short of, so a second
    crop covers the whole row for the numbers only. Its own contrast is equalised
    first, for the same reason the name crop is.
    """
    if image is None or engine is None:
        return []
    import numpy as np
    h, w = image.shape[:2]
    ya, yb = int(max(0, y0 - 8)), int(min(h, y1 + 8))
    if yb - ya < 4:
        return []
    crop = image[ya:yb, :]
    try:
        import cv2
        crop = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(crop)
    except Exception:
        pass
    try:
        result = recognize_words(engine, np.asarray(crop))
    except Exception:
        return []
    out: List[Tuple[int, float]] = []
    for tok in result.tokens:
        txt = (tok.text or "").strip().replace(",", "")
        if re.fullmatch(r"\d{1,4}", txt):
            out.append((int(txt), tok.cx))
    return out


def read_row_crop(image, engine, y0: float, y1: float):
    """One crop per row, the full width, contrast equalised on that crop alone.

    The thing that rescued the Arabic was the local contrast on a small crop, not
    the narrow width: a row is still a small image next to a page. So one read
    serves both the name and the numbers, and the row's x coordinates are the
    page's own because the crop starts at the left edge.
    """
    if image is None or engine is None:
        return None
    import numpy as np
    h, w = image.shape[:2]
    ya, yb = int(max(0, y0 - 8)), int(min(h, y1 + 8))
    if yb - ya < 4:
        return None
    crop = image[ya:yb, :]
    try:
        import cv2
        crop = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(crop)
    except Exception:
        pass
    try:
        return recognize_words(engine, np.asarray(crop))
    except Exception:
        return None


def name_from_tokens(tokens) -> str:
    """The longest run of prose words, right to left, numbers kept in place."""
    words = sorted([t for t in tokens if (t.text or "").strip()], key=lambda t: -t.cx)
    def prose(t):
        return any(c.isalpha() for c in t.text)
    def numeric(t):
        return re.fullmatch(r"[\d.,]+", t.text.strip()) is not None
    best, i = [], 0
    while i < len(words):
        if prose(words[i]):
            cur, j = [words[i]], i + 1
            while j < len(words):
                if prose(words[j]):
                    cur.append(words[j]); j += 1
                elif numeric(words[j]) and j + 1 < len(words) and prose(words[j + 1]):
                    cur.append(words[j]); j += 1
                else:
                    break
            if len(cur) > len(best):
                best = cur
            i = j
        else:
            i += 1
    return clean_text(" ".join(t.text for t in best))


def _quantity_in_column(column, numbers: Sequence[Tuple[int, float]]) -> Optional[int]:
    """Return exactly one geometrically supported reading, not a best guess."""
    if column is None:
        return None
    values = [v for v, x in numbers if column.x0 <= x < column.x1]
    return values[0] if len(values) == 1 else None


def parse_items(layout: TableLayout, image=None, engine=None,
                numeric_refine: bool = True) -> List[InvoiceItem]:
    rtl = layout.direction == "rtl"
    layout_no_name = not any(c.key == "name" or "name" in (c.keys or [])
                             for c in layout.columns)
    items: List[InvoiceItem] = []
    for rows in group_item_rows(layout):
        name_tokens = _cell_tokens(rows, layout, "name", rtl=rtl)
        name = clean_text(" ".join(t.text for t in name_tokens))
        if not any(c.key == "name" or "name" in (c.keys or []) for c in layout.columns):
            # No name column was mapped, which is the case on a photo whose
            # headings never OCR. The printed name is a run of words read right
            # to left, and the numbers printed inside it ("1 400 جرام") stay in
            # their printed place: dropping them turns the name into words that
            # are not the product. The code itself is left out; it is not a name.
            code_col = next((c for c in layout.columns
                             if c.key == "code" or "code" in (c.keys or [])), None)
            qty_col = next((c for c in layout.columns
                            if c.key == "qty" or "qty" in (c.keys or [])), None)
            # the name is the run of words between the code column and the first
            # numeric column on its left. Words further left are the quantity,
            # the bonus and the discount, and they are not part of the name.
            left_limit = qty_col.x1 if qty_col is not None else 0.0
            right_limit = code_col.x0 if code_col is not None else float("inf")
            words = [t for r in rows for t in r.tokens
                     if (t.text or "").strip()
                     and left_limit <= t.cx < right_limit]
            words = name_reading_order(words, rtl_default=rtl)
            if words:
                name = clean_text(" ".join(t.text for t in words))
                name_tokens = words
            # the row's own crop, read on its own contrast, when the caller gave
            # us the image and an engine
            crop_name = read_name_crop(
                image, engine,
                left_limit, right_limit,
                min(r.y0 for r in rows), max(r.y1 for r in rows))
            if len(crop_name) > len(name):
                name = crop_name
                name_tokens = []
        if not name:
            alpha = [t for r in rows for t in r.tokens if any(c.isalpha() for c in t.text)]
            alpha.sort(key=lambda t: len(t.text), reverse=True)
            if not alpha:
                continue
            name, name_tokens = clean_text(alpha[0].text), [alpha[0]]
        if len(name) < 3:
            continue

        item = InvoiceItem(line_no=len(items) + 1, raw_name=name)
        item.field_confidence["raw_name"] = round(_conf(name_tokens), 2)
        code_col = next((c for c in layout.columns
                         if c.key == "code" or "code" in (c.keys or [])), None)
        if code_col is not None and any(
                code_col.x0 <= t.cx <= code_col.x1 for r in rows for t in r.tokens):
            # this printed line carries an item code, so it starts an item even
            # when none of its numbers were read
            item.notes.append("code_present")

        for col_key, field_name in _FIELD_MAP.items():
            toks = _resolve_shared(layout, col_key,
                                   _cell_tokens(rows, layout, col_key))
            if not toks:
                continue
            text = clean_text(" ".join(t.text for t in toks))
            value = parse_quantity(text) if col_key in ("qty", "units") else parse_number(text)
            if value is None:
                continue
            if col_key in ("qty", "units") and any(c.isalpha() for c in text):
                # a quantity is a bare number: "G034GD" is a batch that lost
                # its column, and reading 34 out of it puts a wrong count on
                # the invoice
                item.notes.append(f"كمية مقروءة من نص مختلط ({text}) - لم تُسجَّل")
                continue
            if col_key in ("qty", "units") and len(
                    [t for t in toks if parse_number(t.text) is not None]) > 1:
                # two numbers inside the quantity column for one line: the printed
                # quantity and the pharmacist's own mark beside it. Only he knows
                # which one was delivered, so the row is blocked rather than
                # guessed, which costs him a two-second correction instead of a
                # wrong entry discovered at stock take.
                item.notes.append(f"كمية غير مؤكدة (أكثر من رقم: {text}) - لم تُسجَّل")
                continue
            if col_key in ("qty", "units") and not re.fullmatch(r"\d{1,4}", text.strip()):
                # One integer and nothing else. "4 3" is two numbers that fell in
                # the same cell and reading it as 43 puts a number he never
                # bought into the invoice; a missing quantity he fixes in two
                # seconds, a wrong one he finds at stock take a week later.
                item.notes.append(f"كمية غير مؤكدة ({text}) - لم تُسجَّل")
                continue
            if col_key in ("qty", "units") and not (0 < value < 1000):
                # a quantity that large is a batch number or an item code
                # that landed in the wrong cell; it stays empty rather than
                # becoming a wrong number on the invoice
                item.notes.append(
                    f"كمية غير معقولة ({value:g}) - لم تُسجَّل")
                continue
            setattr(item, field_name, value)
            item.field_confidence[field_name] = round(_conf(toks), 2)

        # the page may print two quantity columns that must agree. When they
        # disagree the row is blocked: one of the two numbers is wrong and only
        # he can say which, so the row waits for him instead of carrying a number
        # he would find at stock take a week later.
        # the row's numbers, read from a crop of the whole row: the second
        # quantity column sits inside the name region, which the name crop
        # deliberately stops short of
        # Two crops per row, one job each: the prose crop for the name, the
        # full-row crop for the numbers. A single full-row crop was measured and
        # the names fell apart (9 right items down to 2), so the split stays.
        if getattr(layout, "row_source", "") == "code_column":
            qty_col = next((c for c in layout.columns
                            if c.key == "qty" or "qty" in (c.keys or [])), None)
            nums = read_row_numbers(image, engine,
                                    min(r.y0 for r in rows), max(r.y1 for r in rows))
            if item.quantity is not None:
                if _quantity_in_column(qty_col, nums) != item.quantity:
                    # Column rereading can write a token at the column centre.
                    # Require a separate read with real page coordinates to
                    # corroborate it. Missing, conflicting and multiple values
                    # are all review cases, including multiple equal numerals.
                    item.notes.append("كمية غير مؤكدة في عمود الكمية - لم تُسجَّل")
                    item.quantity = None
                    item.field_confidence.pop("quantity", None)
        total_toks = _cell_tokens(rows, layout, "qty_total")
        if total_toks and item.quantity is not None:
            total_text = clean_text(" ".join(t.text for t in total_toks)).strip()
            if re.fullmatch(r"\d{1,4}", total_text) and int(total_text) != int(item.quantity):
                item.notes.append(
                    f"الكمية واجمالي الكمية مختلفين ({item.quantity:g} / {int(total_text)}) - لم تُسجَّل")
                item.quantity = None
                item.field_confidence.pop("quantity", None)

        batch_tokens = _resolve_shared(layout, "batch",
                                       _cell_tokens(rows, layout, "batch"))
        if batch_tokens:
            if layout.row_source == "receipt_spans":
                batch_tokens.sort(key=lambda t: t.cy)
            item.batch_no = _clean_batch(" ".join(t.text for t in batch_tokens))
            item.field_confidence["batch_no"] = round(_conf(batch_tokens), 2)

        exp_tokens = _resolve_shared(layout, "expiry",
                                     _cell_tokens(rows, layout, "expiry"))
        if exp_tokens:
            raw = " ".join(t.text for t in exp_tokens)
            dt, reason = parse_date(raw)
            if dt:
                item.expiry = dt.isoformat()
                item.field_confidence["expiry"] = round(_conf(exp_tokens), 2)
            else:
                item.notes.append(f"تاريخ صلاحية غير واضح ({reason})")

        bc_tokens = _cell_tokens(rows, layout, "barcode")
        if bc_tokens:
            bc = re.sub(r"\D", "", " ".join(t.text for t in bc_tokens))
            if 8 <= len(bc) <= 14:
                item.barcode = bc

        if not any([item.quantity, item.unit_price, item.line_total]) and not (
                len(item.raw_name) >= 3 and (
                    layout_no_name
                    or layout.row_source in ("code_column", "receipt_spans"))):
            # a row is an item when it carries prose and, where the page prints
            # one, a quantity. A page whose headings never OCR has no name
            # column, and dropping its rows for the want of a number would throw
            # away the very rows that need a quantity typed in.
            continue
        items.append(item)
    return items
