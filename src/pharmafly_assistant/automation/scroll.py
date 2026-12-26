"""Which line the caret is on, when the invoice is taller than the screen.

The caret's rectangle says which row of the *visible* window it is in. It cannot
say which line of the invoice that is, because the grid scrolls. He described
exactly what happens: when the invoice runs past the screen the grid scrolls up,
the caret stays on the last visible row, and the lines move up under it.

So row identity is two facts multiplied together, and this module keeps them
apart:

  * the scroll position, which the grid's own vertical scrollbar carries in row
    units (`GetScrollInfo(SB_VERT)` gives nPos and nPage);
  * the offset of the caret from the top of the visible window, which the editor
    rectangle already gives.

Neither is guessed. When the scroll position cannot be read, or the two reads
disagree, the answer is a refusal and the batch stops on that line rather than
typing into a row it cannot name.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

# MSFlexGrid keeps the header row fixed and does not count it in nPos, so the
# first visible *data* row is nPos + 1. Unproven on his machine: one look with
# the grid at the top, where nPos should read 0 and row 1 should be first,
# settles it, and until then this constant is the only assumption in the module.
HEADER_ROWS = 1


class RowUnknown(RuntimeError):
    """The line the caret is on cannot be established from what was read."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ScrollInfo:
    """What the grid's vertical scrollbar reports, in row units."""

    pos: int
    page: int
    maximum: int
    minimum: int = 0

    @classmethod
    def from_get_scroll_info(cls, npos: int, nmin: int, nmax: int,
                             npage: int) -> "ScrollInfo":
        if npage <= 0:
            raise RowUnknown("the scrollbar reports no visible rows")
        if npos < 0:
            raise RowUnknown(f"the scrollbar position is negative: {npos}")
        return cls(pos=int(npos), page=int(npage), maximum=int(nmax),
                   minimum=int(nmin))

    def first_visible_row(self, header_rows: int = HEADER_ROWS) -> int:
        return self.pos + header_rows

    def last_visible_row(self, header_rows: int = HEADER_ROWS) -> int:
        return self.first_visible_row(header_rows) + self.page - 1


def row_from_editor(editor_top: int, grid_top: int, header_height: int,
                    row_height: int, first_visible: int) -> int:
    """The invoice line the caret is on, from its height inside the window."""
    if row_height <= 0:
        raise RowUnknown("the row pitch is not positive")
    offset = editor_top - grid_top - header_height
    if offset < 0:
        raise RowUnknown("the caret is above the first row")
    steps = int(round(offset / float(row_height)))
    if abs(offset - steps * row_height) > 2:
        raise RowUnknown("the caret is not on a row boundary")
    return first_visible + steps


@dataclass(frozen=True)
class Advance:
    """What one Enter did to the caret."""

    kind: str            # "advance", "scrolled" or "unexpected"
    row: Optional[int]   # the line the caret is on afterwards, when known
    reason: str = ""

    @property
    def ok(self) -> bool:
        return self.kind in ("advance", "scrolled")


def classify_advance(before_editor_top: int, after_editor_top: int,
                     before: Optional[ScrollInfo], after: Optional[ScrollInfo],
                     grid_top: int, header_height: int, row_height: int,
                     header_rows: int = HEADER_ROWS) -> Advance:
    """Name what happened between two carets, and refuse to name a row blind.

    Three outcomes are possible and only three are accepted:

    * the caret moved down exactly one row and the scroll did not move;
    * the scroll moved down exactly one row and the caret stayed on the last
      visible row, which is the scroll he described;
    * anything else, which is a refusal: a jump of two rows, a scroll and a move
      at the same time, or a scroll position we could not read.
    """
    if before is None or after is None:
        return Advance("unexpected", None, "the scroll position was not read")
    if row_height <= 0:
        return Advance("unexpected", None, "the row pitch is not positive")

    step = int(round((after_editor_top - before_editor_top) / float(row_height)))
    scrolled = after.pos - before.pos

    if scrolled == 0 and step == 1:
        return Advance("advance",
                       row_from_editor(after_editor_top, grid_top, header_height,
                                       row_height, before.first_visible_row(header_rows)))
    if scrolled == 1 and step == 0:
        last = after.last_visible_row(header_rows)
        if before.last_visible_row(header_rows) + 1 != last:
            return Advance("unexpected", None, "the scroll moved more than one row")
        return Advance("scrolled", last)
    return Advance("unexpected", None,
                   f"the caret moved {step} row(s) while the grid scrolled {scrolled}")


def check_row_number(computed: int, printed: Optional[int]) -> int:
    """Hold the computed row to the row number printed in the first column.

    The printed number is the independent read. When it disagrees, the computed
    row is wrong about which line is being written, which is the failure this
    whole module exists to prevent.
    """
    if printed is None:
        raise RowUnknown("the row number column was not read")
    if printed != computed:
        raise RowUnknown(f"the printed row {printed} is not the computed row {computed}")
    return computed
