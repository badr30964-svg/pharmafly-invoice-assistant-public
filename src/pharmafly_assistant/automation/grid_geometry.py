"""Where the caret is, from the cell editor's rectangle.

The capture of 15 December 2026 settled this: Pharma Fly's purchase grid is an
MSFlexGrid, and editing happens in a single text box that MOVES to the focused
cell. Its rectangle is therefore a live statement about which cell the caret is
in, and that is what this module reads.

What it does with that:

  * recognises the row from the editor's top, using the grid's header height and
    row pitch (both measured from the program, both re-checked at run time);
  * recognises the column by matching the editor's left edge against bands that
    were observed for that column, never by inventing boundaries;
  * refuses to say where the caret is when the rectangle does not match anything
    known, which is the whole point: the driver asserts the cell before it types.

It is pure arithmetic over rectangles, so it runs and is tested on a machine with
no Pharma Fly. It knows nothing about the invoice, and it does not read a value:
recognising a cell is not reading what is in it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

# a couple of pixels of slack: the editor is drawn inside the cell, and the
# program's own rectangle is what we compare against
DEFAULT_TOLERANCE = 2


class CellMismatch(RuntimeError):
    """The caret is not in the cell the plan expected."""

    def __init__(self, expected_row: int, expected_column: str,
                 found_row: Optional[int], found_column: str, editor: "Rect"):
        super().__init__(
            f"القيد في الخلية ({expected_row}, {expected_column}) بينما المؤشر في "
            f"({found_row}, {found_column or 'غير معروف'})")
        self.expected_row = expected_row
        self.expected_column = expected_column
        self.found_row = found_row
        self.found_column = found_column
        self.editor = editor


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    def to_dict(self) -> Dict[str, int]:
        return {"left": self.left, "top": self.top,
                "width": self.width, "height": self.height}

    @classmethod
    def from_any(cls, value) -> "Rect":
        if isinstance(value, Rect):
            return value
        if isinstance(value, dict):
            return cls(int(value["left"]), int(value["top"]),
                       int(value["width"]), int(value["height"]))
        left, top, width, height = value
        return cls(int(left), int(top), int(width), int(height))


@dataclass
class GridGeometry:
    """The grid's rectangle plus the rhythm the program draws its rows with."""

    grid: Rect
    header_height: int
    row_height: int
    # column key -> (x_from, x_to) relative to the grid's left edge
    columns: Dict[str, Tuple[int, int]] = field(default_factory=dict)
    tolerance: int = DEFAULT_TOLERANCE

    def __post_init__(self) -> None:
        if self.row_height <= 0:
            raise ValueError("row_height must be positive")
        if self.header_height < 0:
            raise ValueError("header_height cannot be negative")

    def row_at(self, editor: Rect) -> Optional[int]:
        """1-based row the editor is sitting on, or None when it is off the grid."""
        offset = editor.top - self.grid.top - self.header_height
        if offset < -self.tolerance:
            return None
        row = int(round(offset / float(self.row_height))) + 1
        expected_top = self.grid.top + self.header_height + (row - 1) * self.row_height
        if abs(editor.top - expected_top) > self.tolerance:
            return None
        return row

    def column_at(self, editor: Rect) -> str:
        """The column key whose observed band holds the editor, or ''."""
        x = editor.left - self.grid.left
        for key, (x_from, x_to) in self.columns.items():
            if x_from - self.tolerance <= x <= x_to + self.tolerance:
                return key
        return ""

    def where(self, editor: Rect) -> Tuple[Optional[int], str]:
        return self.row_at(editor), self.column_at(editor)

    def assert_cell(self, editor: Rect, row: int, column: str) -> None:
        """Raise unless the editor sits in exactly this cell.

        Called before anything is typed: a wrong cell is the failure that would
        put a quantity into the wrong line, and geometry is the only signal the
        program gives us for free.
        """
        found_row, found_column = self.where(editor)
        if found_row != row or found_column != column:
            raise CellMismatch(row, column, found_row, found_column, editor)

    def cell_rect(self, row: int, column: str) -> Rect:
        """The rectangle a cell should occupy, from the same rhythm."""
        if column not in self.columns:
            raise KeyError(f"no observed band for column {column!r}")
        x_from, x_to = self.columns[column]
        top = self.grid.top + self.header_height + (row - 1) * self.row_height
        return Rect(self.grid.left + x_from, top, x_to - x_from, self.row_height)

    def rows_visible(self) -> int:
        usable = self.grid.height - self.header_height
        return max(0, usable // self.row_height)

    @classmethod
    def from_locators(cls, locators, grid_rect) -> "GridGeometry":
        geo = locators.grid_geometry()
        bands = {key: (band[0], band[1])
                 for key, band in locators.column_bands().items()}
        return cls(grid=Rect.from_any(grid_rect),
                   header_height=geo["header_height"],
                   row_height=geo["row_height"],
                   columns=bands)

    def describe(self) -> str:
        cols = ", ".join(f"{k}=[{v[0]},{v[1]}]" for k, v in self.columns.items())
        return (f"grid {self.grid.to_dict()} header={self.header_height} "
                f"row={self.row_height} visible_rows={self.rows_visible()} "
                f"columns: {cols or '(none observed)'}")
