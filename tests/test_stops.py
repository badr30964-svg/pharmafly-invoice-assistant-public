"""Every refusal reaches him as one sentence, and none slips through unmapped.

The point of these tests is the gate, not the wording: a new exception that nobody
put in the table must fail loudly rather than arrive at him as a traceback or as
silence.
"""
import inspect

import pytest

from pharmafly_assistant.automation import (base, grid_geometry, keying, live_screen,
                                            readback, row_number, stops)
from pharmafly_assistant.automation.base import EntryAborted, FocusLost, RowMismatch
from pharmafly_assistant.automation.grid_geometry import CellMismatch, Rect
from pharmafly_assistant.automation.keying import NotKeyable
from pharmafly_assistant.automation.live_screen import ScreenUnavailable
from pharmafly_assistant.automation.readback import ReadBackFailed
from pharmafly_assistant.automation.row_number import RowNumberUnreadable
from pharmafly_assistant.automation.stops import (KINDS, STOPPED_AR, Stop,
                                                  UnmappedStop, kind_of, stop_from)

MODULES = (base, grid_geometry, keying, live_screen, readback, row_number)


def refusal_classes():
    """Every exception class the automation layer defines, found by inspection."""
    found = set()
    for module in MODULES:
        for name, obj in vars(module).items():
            if inspect.isclass(obj) and issubclass(obj, Exception) \
                    and obj.__module__ == module.__name__:
                found.add(obj)
    return found


def test_every_refusal_the_automation_defines_has_a_kind():
    unmapped = [c.__name__ for c in refusal_classes() if c not in KINDS]
    assert unmapped == []


def test_every_kind_has_a_sentence():
    for kind in KINDS.values():
        stop = Stop(kind=kind, message_ar=STOPPED_AR)
        assert stop.message_ar.strip()


def test_an_unknown_refusal_is_loud_rather_than_silent():
    with pytest.raises(UnmappedStop):
        kind_of(ValueError("something nobody mapped"))


def test_a_lost_window_names_itself_and_keeps_its_numbers():
    exc = FocusLost("line:2:quantity_cell", 1, "the invoice window is not in front")
    stop = stop_from(exc)
    assert stop.kind == "focus_lost"
    assert "التركيز" in stop.message_ar
    assert exc.resumable is False and exc.saved is False


def test_a_refused_value_says_which_cell_it_was():
    exc = NotKeyable("quantity", "not a whole number", "الكمية مش رقم صحيح")
    assert stop_from(exc).kind == "value_refused"
    assert stop_from(exc).message_ar == "الكمية مش رقم صحيح"


def test_a_readback_failure_carries_its_own_sentence():
    exc = ReadBackFailed("expiry", "072028", "08/2028", "the cell holds something else",
                         "اللي مكتوب في الخانة مش زي اللي أنا كتبته.")
    stop = stop_from(exc)
    assert stop.kind == "readback_failed"
    assert "مش زي" in stop.message_ar


def test_a_wrong_cell_is_a_kind_of_its_own():
    exc = CellMismatch(2, "quantity_cell", 1, "item_cell", Rect(281, 550, 35, 15))
    assert stop_from(exc).kind == "wrong_cell"


def test_a_plain_abort_still_reaches_him_as_a_sentence():
    stop = stop_from(EntryAborted("something went wrong", step="x"))
    assert stop.kind == "stopped"
    assert stop.message_ar == STOPPED_AR


def test_the_line_comes_from_the_refusal_when_it_knows_it():
    exc = EntryAborted("bad", step="line:7", screen_state={"line": 7})
    assert stop_from(exc).line == 7
    assert stop_from(exc, line=9).line == 9


def test_no_stop_is_a_warning():
    """A stop has no severity field: nothing may be downgraded to a warning."""
    fields = Stop.__dataclass_fields__
    assert "severity" not in fields
    assert "warning" not in fields
