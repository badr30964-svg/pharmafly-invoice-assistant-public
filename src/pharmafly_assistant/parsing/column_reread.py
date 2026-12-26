"""Second OCR pass on the numeric columns.

The full-page pass is tuned for mixed Arabic/Latin text, and it drops short
numbers: on the Ibn Sina statement the pharmacist price 24 and the quantities
4, 5, 10 never reach the token list, so no amount of column binding can place
them. Re-reading each numeric column as its own image, upscaled, recovers them.

Only numbers are accepted from this pass, and only into a row that does not
already carry a value in that column, so a bad re-read cannot overwrite a good
one.
"""
from __future__ import annotations

from typing import Set

import cv2

from ..ports.ocr import OcrEngine, OcrToken, recognize_words
from .normalize import clean_text, parse_number
from .table_detect import TableLayout

NUMERIC_KEYS: Set[str] = {
    "qty", "qty_total", "unit_price", "sell_price", "total", "bonus",
    "tax", "discount", "discount_extra", "units",
}


def _tesseract_digits(crop, scale: float = 1.0):
    """Read single printed digits that a line-based detector walks past.

    The quantity column is one or two characters per line, and the general
    detector drops them. Tesseract in single-block mode with a digit whitelist
    reads them; anything it is unsure of is thrown away by the confidence cut.
    """
    try:
        import pytesseract
        from pytesseract import Output
    except Exception:
        return []
    try:
        data = pytesseract.image_to_data(crop, config="--psm 6 "
                                         "-c tessedit_char_whitelist=0123456789",
                                         output_type=Output.DICT)
    except Exception:
        return []
    out = []
    for i, text in enumerate(data.get("text", [])):
        text = (text or "").strip()
        if not text or not text.isdigit():
            continue
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            continue
        if conf < 40:
            continue
        x, y = data["left"][i], data["top"][i]
        w, h = data["width"][i], data["height"][i]
        out.append(OcrToken(text=text, confidence=conf / 100.0,
                            bbox=(x / scale, y / scale, (x + w) / scale,
                                  (y + h) / scale)))
    return out


def _per_cell_digits(layout: TableLayout, image, keys: Set[str],
                     scale: float = 4.0, budget: float = 6.0) -> int:
    """Read the quantity cells one at a time.

    A quantity is one or two printed digits about 15 px tall inside a column
    137 px wide; the line detector walks past them and a strip pass mixes in
    the bonus digit printed under the quantity. Cropping one cell and reading
    it as a small digit block is what gets them. A time budget keeps a slow
    page from stalling the pipeline.
    """
    try:
        import pytesseract
        from pytesseract import Output
    except Exception:
        return 0
    import time
    started = time.monotonic()
    added = 0
    for col in layout.columns:
        if not (set(col.keys or [col.key]) & keys):
            continue
        x0, x1 = max(0, int(col.x0)), int(col.x1)
        if x1 - x0 < 6:
            continue
        for row in layout.rows:
            if time.monotonic() - started > budget:
                return added
            if any(layout.column_for_x(t.cx) is col for t in row.tokens):
                continue
            y0 = max(0, int(row.y0 - 0.15 * row.height))
            y1 = int(row.y1 + 0.15 * row.height)
            crop = image[y0:y1, x0:x1]
            if crop.size == 0 or crop.shape[0] < 6:
                continue
            big = cv2.resize(crop, None, fx=scale, fy=scale,
                             interpolation=cv2.INTER_CUBIC)
            try:
                data = pytesseract.image_to_data(
                    big, config="--psm 6 -c tessedit_char_whitelist=0123456789",
                    output_type=Output.DICT)
            except Exception:
                continue
            found = []
            for i, text in enumerate(data.get("text", [])):
                text = (text or "").strip()
                if not text.isdigit():
                    continue
                try:
                    conf = float(data["conf"][i])
                except (TypeError, ValueError):
                    continue
                if conf < 30:
                    continue
                found.append((data["top"][i] / scale, text, conf))
            found.sort()
            for top, text, conf in found:
                row.tokens.append(OcrToken(
                    text=text, confidence=conf / 100.0,
                    bbox=(col.centre - 1.0, y0 + top,
                          col.centre + 1.0, y0 + top + 2.0)))
                added += 1
    return added


def reread_cells_with_engine(layout: TableLayout, image, engine: OcrEngine,
                             keys: Set[str] = NUMERIC_KEYS,
                             budget: float = 8.0) -> int:
    """Read each empty numeric cell through the engine's numeric setting.

    ``recognize_region(numeric=True)`` has existed on every engine since the
    first commit and the orchestrator never called it for prices, quantities or
    codes: the whole column was re-read as one strip, so a misaligned row could
    take its neighbour's number. One call per cell, with the digit whitelist,
    keeps each value inside the row and column it was printed in.
    """
    if not layout.columns or not layout.rows or image is None or engine is None:
        return 0
    import time
    started = time.monotonic()
    added = 0
    for col in layout.columns:
        if not (set(col.keys or [col.key]) & keys):
            continue
        x0, x1 = max(0, int(col.x0)), int(col.x1)
        if x1 - x0 < 6:
            continue
        for row in layout.rows:
            if time.monotonic() - started > budget:
                return added
            if any(layout.column_for_x(t.cx) is col for t in row.tokens):
                continue
            y0 = max(0, int(row.y0 - 0.15 * row.height))
            y1 = int(row.y1 + 0.15 * row.height)
            if y1 - y0 < 4:
                continue
            try:
                result = engine.recognize_region(image, (x0, y0, x1, y1),
                                                 numeric=True)
            except Exception:
                continue
            for tok in result.tokens:
                text = clean_text(tok.text)
                if not text or parse_number(text) is None:
                    continue
                row.tokens.append(OcrToken(
                    text=text, confidence=tok.confidence,
                    bbox=(col.centre - 1.0, row.cy - 2.0,
                          col.centre + 1.0, row.cy + 2.0)))
                added += 1
                break
    return added


def reread_numeric_columns(layout: TableLayout, image, engine: OcrEngine,
                           scale: float = 2.5) -> int:
    """Merge recovered numbers into the layout. Returns how many were added."""
    if not layout.columns or not layout.rows or image is None or engine is None:
        return 0
    top = int(min(r.y0 for r in layout.rows))
    bottom = int(max(r.y1 for r in layout.rows))
    added = 0
    for col in layout.columns:
        if not (set(col.keys) & NUMERIC_KEYS):
            continue
        x0 = max(0, int(col.x0))
        x1 = int(col.x1)
        if x1 - x0 < 8 or bottom - top < 8:
            continue
        crop = image[top:bottom, x0:x1]
        if crop.size == 0:
            continue
        crop = cv2.resize(crop, None, fx=scale, fy=scale,
                          interpolation=cv2.INTER_CUBIC)
        try:
            result = recognize_words(engine, crop)
        except Exception:
            continue
        tokens = list(result.tokens)
        numbers = [t for t in tokens
                   if parse_number(clean_text(t.text)) is not None]
        if len(numbers) < max(1, len(layout.rows) // 2):
            # the line detector missed short values; read the strip as a digit
            # block instead (one OCR call per column, so it stays cheap)
            digits = _tesseract_digits(crop, scale=scale)
            if len(digits) > len(numbers):
                tokens = digits
        for tok in tokens:
            text = clean_text(tok.text)
            if not text or parse_number(text) is None:
                continue
            cy = top + tok.cy / scale
            row = min(layout.rows, key=lambda r: abs(r.cy - cy))
            if abs(row.cy - cy) > 1.2 * row.height:
                continue
            already = [t for t in row.tokens
                       if layout.column_for_x(t.cx) is col]
            if already:
                continue
            row.tokens.append(OcrToken(
                text=text, confidence=tok.confidence,
                bbox=(col.centre - 1.0, cy - 2.0, col.centre + 1.0, cy + 2.0)))
            added += 1
    added += _per_cell_digits(layout, image, {"qty", "bonus"})
    added += reread_cells_with_engine(layout, image, engine)
    return added
