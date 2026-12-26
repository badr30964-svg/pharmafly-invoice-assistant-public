"""One line, typed through a screen that proves itself before every key.

This is the wiring half: it takes the pieces that were built and tested on their
own and puts them in the order a line is actually entered, with the checks between
the keys rather than after them.

The order is his, confirmed twice: item code, then the quantity, then the expiry,
with Enter after each and the third Enter wrapping to the next line. Before every
key this sequence proves the program is still in front of us and that the caret is
in the cell it is about to type into; after every key it reads the value back from
the editor that is still open. When any of that fails it stops, and it says which
line it had verified, because a run that cannot name its last good line cannot be
resumed safely either.

There is deliberately no scrollbar anywhere in this module. GetScrollInfo proved to
be a dead end on his machine: both grids reported a range of one to one, which is
not a row range. The line number comes from the printed first column instead.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Protocol, Tuple

from ..messages_ar import EXPIRY_SKIP_UNPROVEN_AR, QTY_NOT_WHOLE_AR
from .base import EntryAborted, FocusLost, line_entry_values
from .grid_geometry import CellMismatch, GridGeometry
from .keying import NotKeyable, expiry_keystrokes, quantity_keystrokes, code_keystrokes
from .readback import ReadBackFailed, confirm_from
from .row_number import RowNumberUnreadable


class LiveScreen(Protocol):
    """What this sequence needs from a real screen. Nothing else is reachable."""

    def foreground_is_invoice(self) -> bool:
        ...

    def editor_rect(self):
        ...

    def editor_text(self) -> Optional[str]:
        ...

    def type_text(self, text: str) -> None:
        ...

    def press_enter(self) -> None:
        ...

    def visible_row_index(self) -> int:
        ...

    def printed_row_number(self, visible_index: int) -> Optional[int]:
        ...


@dataclass(frozen=True)
class LineWritten:
    line: int
    row: int
    values: dict
    warnings: Tuple[str, ...] = ()


def _guard(screen: LiveScreen, geometry: GridGeometry, row: int, column: str,
           step: str, last_verified: int) -> None:
    """Both proofs, in the order that fails cheapest first."""
    if not screen.foreground_is_invoice():
        raise FocusLost(step, last_verified, "the invoice window is not in front")
    editor = screen.editor_rect()
    if editor is None:
        raise FocusLost(step, last_verified, "there is no open cell editor")
    try:
        geometry.assert_cell(editor, row, column)
    except CellMismatch as exc:
        raise EntryAborted(str(exc), step=step,
                           screen_state={"row": row, "column": column}) from exc


def _type_one(screen: LiveScreen, geometry: GridGeometry, row: int, column: str,
              text: str, step: str, last_verified: int) -> None:
    _guard(screen, geometry, row, column, step, last_verified)
    screen.type_text(text)
    try:
        confirm_from(column, text, screen)
    except ReadBackFailed as exc:
        raise EntryAborted(exc.message_ar, step=step,
                           screen_state={"row": row, "column": column,
                                         "sent": exc.sent, "read": exc.read}) from exc
    if not screen.foreground_is_invoice():
        raise FocusLost(step, last_verified, "the invoice window left the front")
    screen.press_enter()


def write_line(screen: LiveScreen, geometry: GridGeometry, line: int, row: int,
               code, quantity, expiry, last_verified: int = 0) -> LineWritten:
    """Type one line and stop on anything that is not what was expected."""
    try:
        code_text = code_keystrokes(code).text
        qty_text = quantity_keystrokes(quantity).text
        expiry_text = expiry_keystrokes(expiry).text
    except NotKeyable as exc:
        raise EntryAborted(exc.message_ar, step=f"line:{line}:value",
                           screen_state={"line": line, "field": exc.field}) from exc

    values = {"code": code_text, "quantity": qty_text, "expiry": expiry_text}
    for column, text in (("item_cell", code_text),
                         ("quantity_cell", qty_text),
                         ("expiry_cell", expiry_text)):
        _type_one(screen, geometry, row, column, text,
                  f"line:{line}:{column}", last_verified)

    # the count is the primary source; the printed number confirms it
    try:
        printed = screen.printed_row_number(screen.visible_row_index())
    except RowNumberUnreadable:
        printed = None
    if printed is not None and printed != row:
        raise EntryAborted(
            f"سطر {line}: الرقم المطبوع {printed} مش {row}",
            step=f"line:{line}:row_number",
            screen_state={"line": line, "printed": printed, "expected": row})
    return LineWritten(line=line, row=row, values=values)


def plan_line_keys(item: Dict[str, Any], today=None) -> Tuple[Any, Any, Any]:
    """The exact strings a plan line puts in the three cells.

    The plan carries what the review settled: the catalogue code, the quantity
    and the expiry as the paper prints it. The cells take a numeric code, a
    whole count and six digits MMYYYY, so the conversion happens here, once,
    before the first key: a code the cell cannot take, or an expiry that is not
    a real month, is refused rather than approximated.
    """
    code, quantity, expiry = line_entry_values(item)
    if not str(expiry or "").strip():
        # A supply he confirmed is entered with the expiry cell left blank. The
        # keys for that are NOT proven: whether Enter in an empty expiry cell
        # moves to the next line, or somewhere else, is exactly what the machine
        # test has to show. So the live line stops here instead of guessing.
        raise NotKeyable("expiry", "blank expiry cell not proven",
                         EXPIRY_SKIP_UNPROVEN_AR)
    return (code_keystrokes(code), quantity_keystrokes(quantity),
            expiry_keystrokes(expiry, today=today))


def write_plan_line(screen: LiveScreen, geometry: GridGeometry, line: int,
                    row: int, item: Dict[str, Any], last_verified: int = 0,
                    today=None) -> LineWritten:
    """Type one reviewed plan line, converting every value first.

    Nothing is sent until all three values are known to be keyable, so a plan
    line whose code is not a number, or whose expiry is not a month, stops with
    an empty screen instead of a half-typed row.
    """
    try:
        code_key, qty_key, expiry_key = plan_line_keys(item, today=today)
    except NotKeyable as exc:
        raise EntryAborted(exc.message_ar, step=f"line:{line}:{exc.field}",
                           screen_state={"line": line, "field": exc.field,
                                         "reason": exc.reason}) from exc
    written = write_line(screen, geometry, line, row, code_key.text,
                         qty_key.text, expiry_key.text, last_verified)
    warnings = tuple(w for w in (code_key.warning, qty_key.warning,
                                 expiry_key.warning) if w)
    return LineWritten(line=written.line, row=written.row,
                       values=dict(written.values), warnings=warnings)
