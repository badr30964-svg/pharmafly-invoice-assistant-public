"""Read a ruled table by cutting cells out of its own grid.

The page-level OCR pass loses tables: on a clean 300 dpi invoice it read the
letterhead and returned nothing at all from the item table, so the table
detector had nothing to detect. The rules are the structure that survives, so
this module finds them, cuts the cells they enclose, and reads each cell on its
own. Cell level is where the engine is strong: 6 of 7 names exact on that same
page, against zero from the page pass.

Nothing here guesses. No rules, or fewer than two rows, means no grid and the
caller falls back to its previous path. A cell that reads empty stays empty, and
the row it belongs to is blocked downstream rather than filled in.
"""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np

from ..ports.ocr import OcrEngine, OcrToken, recognize_words
from .table_detect import Column, Row, TableLayout, _label_key

BBox = Tuple[int, int, int, int]


def _runs(positions: Sequence[int], gap: int = 6) -> List[int]:
    """Collapse neighbouring pixel positions into one line coordinate."""
    out: List[List[int]] = []
    for v in positions:
        v = int(v)
        if out and v - out[-1][-1] <= gap:
            out[-1].append(v)
        else:
            out.append([v])
    return [int(round(sum(g) / len(g))) for g in out]


def find_rules(gray: np.ndarray, min_ratio: float = 0.30,
               dark: int = 190) -> Tuple[List[int], List[int]]:
    """y positions of the horizontal rules and x positions of the vertical ones.

    Two facts about a phone photo of a printed invoice decide this:

    * the page is curved, so a rule is not one horizontal run of ink. An
      opening with a page-wide kernel - the obvious way to find a straight rule -
      finds nothing at all on his paper: measured on his three photos it
      returned 0 lines on two of them. A Hough segment with a slope tolerance
      follows a rule across the curl, so that is what is used.
    * a vertical rule is only one row tall. Requiring a page-wide minimum length
      for it, as a horizontal pass does, can never match a 40 px cell border,
      which is why the vertical pass is scaled to the row pitch instead.

    No rules at all means no grid: the caller falls back to its own path, and
    nothing here invents a column.
    """
    h, w = gray.shape[:2]
    if h < 60 or w < 60:
        return [], []
    edge = cv2.Canny(gray, 40, 120)
    segs = cv2.HoughLinesP(edge, 1, np.pi / 720, 40,
                           minLineLength=int(w * min_ratio),
                           maxLineGap=int(w * 0.02))
    ys: List[int] = []
    for x0, y0, x1, y1 in ([] if segs is None else segs.reshape(-1, 4)):
        dx, dy = abs(int(x1) - int(x0)), abs(int(y1) - int(y0))
        if dx and dy <= max(6, dx * 0.06):
            ys.append(int(round((y0 + y1) / 2)))
    ys = _runs(sorted(ys), gap=max(6, h // 120))
    if len(ys) < 3:
        return ys, []

    # vertical rules: inside the band the horizontals mark out, and only as
    # long as one row of that table
    gaps = [b - a for a, b in zip(ys[:-1], ys[1:]) if b - a > 6]
    pitch = int(sorted(gaps)[len(gaps) // 2]) if gaps else int(h * 0.05)
    top, bottom = max(0, ys[0] - 4), min(h, ys[-1] + 4)
    band = edge[top:bottom]
    vsegs = cv2.HoughLinesP(band, 1, np.pi / 720, 30,
                            minLineLength=max(10, int(pitch * 0.55)),
                            maxLineGap=max(4, int(pitch * 0.25)))
    xs: List[int] = []
    for x0, y0, x1, y1 in ([] if vsegs is None else vsegs.reshape(-1, 4)):
        dx, dy = abs(int(x1) - int(x0)), abs(int(y1) - int(y0))
        if dy and dx <= max(4, dy * 0.10):
            xs.append(int(round((x0 + x1) / 2)))
    xs = _runs(sorted(xs), gap=max(5, w // 200))
    # A coverage filter was tried here and does not work on a curved page: it
    # asked whether one x was ink down most of the table, and on his Healthy
    # photo it kept 2 of 37 candidates, because a border drifts sideways as the
    # page curls. Tracing each border the way the horizontals are traced is the
    # answer, not a fixed strip.
    return ys, xs


def _read_cell(gray: np.ndarray, engine: OcrEngine, min_px: int = 40) -> Tuple[str, float]:
    """Text of one cell, upscaled so a small cell is still readable."""
    h, w = gray.shape[:2]
    if h < 6 or w < 6:
        return "", 0.0
    scale = 1.0
    if max(h, w) < min_px:
        scale = min(4.0, max(2.0, min_px / float(max(h, w))))
    crop = gray
    if scale > 1.0:
        crop = cv2.resize(gray, None, fx=scale, fy=scale,
                          interpolation=cv2.INTER_CUBIC)
    try:
        result = recognize_words(engine, crop)
    except Exception:
        return "", 0.0
    text = " ".join(t.text.strip() for t in result.tokens if t.text.strip())
    conf = float(result.mean_confidence or 0.0)
    return text.strip(), conf


def read_grid(gray: np.ndarray, engine: OcrEngine, min_band: int = 14,
              max_rows: int = 80) -> Optional[TableLayout]:
    """The table as a layout of cells cut from the rules, or None if no grid."""
    ys, xs = find_rules(gray)
    if len(ys) < 3 or len(xs) < 3:
        return None
    row_bands = [(a, b) for a, b in zip(ys[:-1], ys[1:]) if b - a >= min_band]
    col_bands = [(a, b) for a, b in zip(xs[:-1], xs[1:]) if b - a >= min_band]
    if len(row_bands) < 2 or len(col_bands) < 3:
        return None
    row_bands = row_bands[:max_rows]

    grid: List[List[Tuple[str, float, BBox]]] = []
    for y0, y1 in row_bands:
        cells: List[Tuple[str, float, BBox]] = []
        for x0, x1 in col_bands:
            text, conf = _read_cell(gray[y0 + 3:y1 - 3, x0 + 3:x1 - 3], engine)
            cells.append((text, conf, (x0, y0, x1, y1)))
        grid.append(cells)

    header_at = None
    for i, cells in enumerate(grid):
        mapped = sum(1 for text, _, _ in cells if _label_key(text))
        if mapped >= 2:
            header_at = i
            break
    if header_at is None:
        return None

    columns: List[Column] = []
    for j, (text, _, box) in enumerate(grid[header_at]):
        key = _label_key(text) or f"unknown{j}"
        columns.append(Column(key=key, label=text, x0=float(box[0]),
                              x1=float(box[2]), order=j, keys=[key],
                              cx=(box[0] + box[2]) / 2.0))
    if sum(1 for c in columns if not c.key.startswith("unknown")) < 2:
        return None

    def _row(cells: Sequence[Tuple[str, float, BBox]], i: int) -> Row:
        tokens = [OcrToken(text=text, confidence=conf, bbox=box, line_id=i)
                  for text, conf, box in cells if text]
        y0 = min(b[1] for _, _, b in cells)
        y1 = max(b[3] for _, _, b in cells)
        return Row(tokens=tokens, y0=float(y0), y1=float(y1))

    header_row = _row(grid[header_at], header_at)
    body = [_row(cells, i) for i, cells in enumerate(grid)
            if i > header_at and any(text for text, _, _ in cells)]
    if not body:
        return None
    return TableLayout(columns=columns, rows=body, header_rows=[header_row],
                       direction="rtl")


def items_from_grid(layout: TableLayout, image=None, engine=None,
                    numeric_refine: bool = False):
    """One item per printed row, parsed by the normal item parser.

    The shared parser groups rows into items because on his software a name sits
    on one line and its numbers on the next. In a ruled grid every row is already
    one item, so each row is handed over on its own. All the field rules, the
    quantity guards and the notes stay exactly where they were.
    """
    from .line_parser import parse_items

    out = []
    for row in layout.rows:
        single = TableLayout(columns=list(layout.columns), rows=[row],
                             header_rows=list(layout.header_rows),
                             direction=layout.direction)
        for item in parse_items(single, image=image, engine=engine,
                                numeric_refine=numeric_refine):
            item.line_no = len(out) + 1
            out.append(item)
    return out
