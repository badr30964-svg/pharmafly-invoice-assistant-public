"""Every reason a run stops, in one table, each with the sentence he reads.

The automation refuses in many places, which is right, but a refusal is only useful
if it reaches him as one plain sentence and a line number. This module is the single
place that turns a refusal into that: the kind, the line, and the Arabic sentence.

The gate it enforces is that no refusal can arrive without a sentence. A new
exception that nobody mapped does not pass through quietly: it raises
`UnmappedStop`, which is a programming error and should be loud, because a stop with
no words for him is a run he cannot understand.

A stop is never a warning. Nothing here has a severity: a run that stops, stops.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Type

from ..messages_ar import (CODE_UNREADABLE_AR, EXPIRY_PAST_AR, EXPIRY_UNREADABLE_AR,
                           QTY_NOT_WHOLE_AR, READBACK_EMPTY_AR, READBACK_MISMATCH_AR,
                           TABLE_NOT_FOUND_AR)
from .base import EntryAborted, FocusLost, RowMismatch
from .grid_geometry import CellMismatch
from .keying import NotKeyable
from .live_screen import ScreenUnavailable
from .readback import ReadBackFailed
from .row_number import RowNumberUnreadable

# the sentence shown when the refusal has none of its own
STOPPED_AR = ("البرنامج وقف قبل ما يكتب السطر ده. راجعه وأنا أكمّل من عنده.")


@dataclass(frozen=True)
class Stop:
    kind: str
    message_ar: str
    line: Optional[int] = None
    detail: str = ""


class UnmappedStop(RuntimeError):
    """A refusal with no sentence for him: a bug, not a state to handle."""


# the first match in the MRO wins, so the specific kinds come before EntryAborted
KINDS: Dict[Type[BaseException], str] = {
    FocusLost: "focus_lost",
    RowMismatch: "row_mismatch",
    CellMismatch: "wrong_cell",
    NotKeyable: "value_refused",
    ReadBackFailed: "readback_failed",
    RowNumberUnreadable: "row_number_unreadable",
    ScreenUnavailable: "screen_unavailable",
    EntryAborted: "stopped",
}


def _sentence(exc: BaseException, kind: str) -> str:
    """The most specific sentence the refusal carries, else the kind's own."""
    for attribute in ("message_ar",):
        text = getattr(exc, attribute, "")
        if text:
            return str(text)
    if kind == "value_refused":
        field = getattr(exc, "field", "")
        return {"code": CODE_UNREADABLE_AR,
                "quantity": QTY_NOT_WHOLE_AR,
                "expiry": EXPIRY_UNREADABLE_AR}.get(field, QTY_NOT_WHOLE_AR)
    if kind == "readback_failed":
        return READBACK_MISMATCH_AR
    if kind == "row_number_unreadable":
        return TABLE_NOT_FOUND_AR
    if kind == "expiry_past":
        return EXPIRY_PAST_AR
    return STOPPED_AR


def kind_of(exc: BaseException) -> str:
    for cls in type(exc).__mro__:
        if cls in KINDS:
            return KINDS[cls]
    raise UnmappedStop(f"{type(exc).__name__} has no sentence for him")


def stop_from(exc: BaseException, line: Optional[int] = None) -> Stop:
    """Turn a refusal into the one sentence he reads, and the line it happened on."""
    kind = kind_of(exc)
    if line is None:
        state = getattr(exc, "screen_state", None) or {}
        if isinstance(state, dict):
            line = state.get("line")
    return Stop(kind=kind, message_ar=_sentence(exc, kind), line=line,
                detail=str(exc))


def readback_sentence(exc: ReadBackFailed) -> str:
    """A blank read and a wrong read say different things to him."""
    if getattr(exc, "reason", "") == "nothing was read back":
        return READBACK_EMPTY_AR
    return READBACK_MISMATCH_AR
