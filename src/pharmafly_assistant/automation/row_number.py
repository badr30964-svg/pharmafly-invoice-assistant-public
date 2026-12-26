"""Reading the row number the grid prints in its first column.

The batch always appends, and the program numbers its own rows, so the line being
written is the count of lines written plus whatever the invoice already had. That
count is the primary source of row identity. This module is the check on it: it
reads the number printed in the first column and compares.

Why a template match rather than an OCR engine: the cell is 26 by 16 pixels and the
digit is about ten pixels tall, dark on a light row, in one fixed font. At that
size a general engine guesses, while a template taken from the same screen cannot.
The templates come from a known screenshot, are stored as data, and a glyph that is
not in the set refuses rather than being approximated.

The measured geometry it relies on, from the exact screenshots of 17 December:
row-number column 26 px wide from the grid's left edge, header 40 px, row pitch
16 px.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, Optional, Sequence, Tuple

ROW_COLUMN_WIDTH = 26
GLYPH_WIDTH = 8
GLYPH_HEIGHT = 12
# a digit the template set does not hold is not guessed, and two candidates this
# close to each other are treated as no answer at all
MAX_DISTANCE = 3
MIN_MARGIN = 2


class RowNumberUnreadable(RuntimeError):
    """The printed row number could not be read from the cell."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def cell_box(grid_left: int, grid_top: int, header_height: int, row_height: int,
             visible_index: int,
             column_width: int = ROW_COLUMN_WIDTH) -> Tuple[int, int, int, int]:
    """The pixel box of the row-number cell for the nth visible row, counting 0."""
    if row_height <= 0:
        raise RowNumberUnreadable("the row pitch is not positive")
    if visible_index < 0:
        raise RowNumberUnreadable("the visible index cannot be negative")
    top = grid_top + header_height + visible_index * row_height
    return (grid_left, top, grid_left + column_width, top + row_height)


# --- pixels ---------------------------------------------------------------
def _mask(cell) -> list:
    """Ink as a list of rows of booleans, from the cell's own brightness."""
    values = [list(row) for row in cell]
    flat = sorted(v for row in values for v in row)
    median = flat[len(flat) // 2] if flat else 0
    cut = median - 25
    return [[v < cut for v in row] for row in values]


def _glyph_boxes(mask: Sequence[Sequence[bool]]) -> list:
    """Column groups that carry ink, as (x0, x1) pairs."""
    if not mask:
        return []
    width = len(mask[0])
    ink = [any(row[x] for row in mask) for x in range(width)]
    boxes = []
    start = None
    for x, on in enumerate(ink):
        if on and start is None:
            start = x
        elif not on and start is not None:
            boxes.append((start, x))
            start = None
    if start is not None:
        boxes.append((start, width))
    return boxes


def _normalise(mask: Sequence[Sequence[bool]], x0: int, x1: int) -> Tuple[bool, ...]:
    """Crop one glyph to its ink and sample it to a fixed grid."""
    rows = [y for y, row in enumerate(mask) if any(row[x0:x1])]
    if not rows:
        return tuple()
    y0, y1 = rows[0], rows[-1] + 1
    out = []
    for gy in range(GLYPH_HEIGHT):
        sy = y0 + int((y1 - y0) * gy / GLYPH_HEIGHT)
        for gx in range(GLYPH_WIDTH):
            sx = x0 + int((x1 - x0) * gx / GLYPH_WIDTH)
            out.append(bool(mask[sy][sx]))
    return tuple(out)


def _distance(a: Tuple[bool, ...], b: Tuple[bool, ...]) -> int:
    return sum(1 for x, y in zip(a, b) if x != y)


@dataclass(frozen=True)
class Templates:
    """The glyphs a known screen produced, keyed by the digit they stand for."""

    glyphs: Dict[str, Tuple[bool, ...]]

    def read_glyph(self, glyph: Tuple[bool, ...]) -> Optional[str]:
        if not glyph:
            return None
        scored = sorted((_distance(glyph, t), ch) for ch, t in self.glyphs.items())
        if not scored:
            return None
        best, second = scored[0], (scored[1] if len(scored) > 1 else (999, ""))
        if best[0] > MAX_DISTANCE:
            return None
        if second[0] - best[0] < MIN_MARGIN:
            return None
        return best[1]

    def to_json(self) -> str:
        return json.dumps({ch: [int(b) for b in g] for ch, g in self.glyphs.items()})

    @classmethod
    def from_json(cls, text: str) -> "Templates":
        raw = json.loads(text)
        return cls({ch: tuple(bool(b) for b in g) for ch, g in raw.items()})


def templates_from_strip(strip, expected: Iterable[int]) -> Templates:
    """Build the glyph set from a strip of cells whose numbers are already known."""
    glyphs: Dict[str, Tuple[bool, ...]] = {}
    height = len(strip) // max(1, len(list(expected)))
    values = list(expected)
    for i, number in enumerate(values):
        cell = strip[i * height:(i + 1) * height]
        boxes = _glyph_boxes(_mask(cell))
        digits = str(number)
        if len(boxes) != len(digits):
            continue
        for ch, (x0, x1) in zip(digits, boxes):
            glyphs.setdefault(ch, _normalise(_mask(cell), x0, x1))
    return Templates(glyphs)


def read_number(cell, templates: Templates) -> int:
    """The number printed in one cell, or a refusal."""
    mask = _mask(cell)
    boxes = _glyph_boxes(mask)
    if not boxes:
        raise RowNumberUnreadable("the cell holds no ink")
    if len(boxes) > 2:
        raise RowNumberUnreadable(f"the cell holds {len(boxes)} glyphs, not a row number")
    digits = []
    for x0, x1 in boxes:
        ch = templates.read_glyph(_normalise(mask, x0, x1))
        if ch is None:
            raise RowNumberUnreadable("a digit in the cell is not in the template set")
        digits.append(ch)
    return int("".join(digits))


def load_strip(path: Path) -> list:
    """A strip of row-number cells as a list of rows of brightness values."""
    from PIL import Image  # local: the rest of the module is pure arithmetic

    with Image.open(path) as im:
        grey = im.convert("L")
        width, height = grey.size
        pixels = list(grey.tobytes())
    return [pixels[y * width:(y + 1) * width] for y in range(height)]
