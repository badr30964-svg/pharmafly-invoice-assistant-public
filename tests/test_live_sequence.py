"""One line typed through a screen that proves itself before every key."""
import pytest

from pharmafly_assistant.automation.base import EntryAborted, FocusLost
from pharmafly_assistant.automation.grid_geometry import GridGeometry, Rect
from pharmafly_assistant.automation.live_sequence import (plan_line_keys,
                                                         write_line,
                                                         write_plan_line)

GRID = Rect(253, 446, 680, 181)
BANDS = {"item_cell": (28, 63), "quantity_cell": (268, 296), "expiry_cell": (527, 569)}
EDITOR_AT = {"item_cell": 28, "quantity_cell": 268, "expiry_cell": 527}


class FakeScreen:
    """A screen that records every key and can be told to misbehave."""

    ORDER = ("item_cell", "quantity_cell", "expiry_cell")

    def __init__(self, row=1, printed=1, lose_focus_after=None, wrong_read=None,
                 cell_offset=0, start_cell="item_cell"):
        self.keys = []
        self.row = row
        self.printed = printed
        self.lose_focus_after = lose_focus_after
        self.wrong_read = wrong_read or {}
        self.cell_offset = cell_offset
        self.current = start_cell
        self._sent = {}
        self.in_front = True

    def foreground_is_invoice(self):
        return self.in_front

    def editor_rect(self):
        x = EDITOR_AT[self.current] + self.cell_offset
        top = GRID.top + 40 + (self.row - 1) * 16
        return Rect(GRID.left + x, top, 35, 15)

    def read_text(self):
        return self.editor_text()

    def editor_text(self):
        if self.current in self.wrong_read:
            return self.wrong_read[self.current]
        return self._sent.get(self.current)

    def type_text(self, text):
        self._sent[self.current] = text
        self.keys.append(("type", self.current, text))

    def press_enter(self):
        self.keys.append(("enter", self.current))
        if self.lose_focus_after == self.current:
            self.in_front = False
        i = self.ORDER.index(self.current)
        self.current = self.ORDER[(i + 1) % len(self.ORDER)]

    def visible_row_index(self):
        return self.row - 1

    def printed_row_number(self, visible_index):
        return self.printed


def geo():
    return GridGeometry(grid=GRID, header_height=40, row_height=16, columns=dict(BANDS))


def typed(screen):
    return [k[2] for k in screen.keys if k[0] == "type"]


def test_a_line_is_typed_in_his_order_and_verified_each_time():
    s = FakeScreen()
    got = write_line(s, geo(), 1, 1, "63511", "5+2", "07/07/2028")
    assert typed(s) == ["63511", "7", "072028"]
    assert [k[1] for k in s.keys if k[0] == "type"] == ["item_cell", "quantity_cell", "expiry_cell"]
    assert len([k for k in s.keys if k[0] == "enter"]) == 3
    assert got.values == {"code": "63511", "quantity": "7", "expiry": "072028"}


def test_focus_lost_after_a_key_stops_before_the_next_one():
    s = FakeScreen(lose_focus_after="item_cell")
    with pytest.raises(FocusLost) as err:
        write_line(s, geo(), 1, 1, "63511", "2", "07/07/2028")
    assert typed(s) == ["63511"]
    assert err.value.last_verified_row == 0
    assert err.value.saved is False and err.value.resumable is False


def test_a_caret_in_the_wrong_cell_types_nothing():
    s = FakeScreen(start_cell="quantity_cell")   # the caret is one cell too far right
    with pytest.raises(EntryAborted):
        write_line(s, geo(), 1, 1, "63511", "2", "07/07/2028")
    assert typed(s) == []


def test_a_value_that_reads_back_differently_stops_the_line():
    s = FakeScreen(wrong_read={"quantity_cell": "9"})
    with pytest.raises(EntryAborted) as err:
        write_line(s, geo(), 1, 1, "63511", "2", "07/07/2028")
    assert err.value.screen_state["read"] == "9"
    assert typed(s) == ["63511", "2"]


def test_a_printed_row_number_that_disagrees_stops_the_line():
    s = FakeScreen(printed=9)
    with pytest.raises(EntryAborted) as err:
        write_line(s, geo(), 1, 1, "63511", "2", "07/07/2028")
    assert err.value.screen_state["printed"] == 9


def test_the_sequence_has_no_way_to_read_the_scrollbar():
    import inspect
    from pharmafly_assistant.automation import live_sequence
    source = inspect.getsource(live_sequence)
    assert "scroll" not in source.lower().split('"""')[2]
    assert not hasattr(live_sequence, "ScrollInfo")


# --- the plan's values become the cells' keys ------------------------------
# The plan carries what the review settled (a catalogue code, the quantity, the
# expiry as printed). The cells take a numeric code, a whole count and MMYYYY,
# and the conversion happens before the first key.

def plan_item(code, quantity=3, expiry="11/2027"):
    return {"path": "existing_item", "code": code,
            "typed": {"code": code, "quantity": quantity, "expiry": expiry}}


def test_a_plan_line_reaches_the_cells_as_numeric_code_and_mmyyyy():
    from datetime import date
    s = FakeScreen()
    got = write_plan_line(s, geo(), 1, 1, plan_item("90003"), today=date(2026, 12, 8))
    assert typed(s) == ["90003", "3", "112027"]      # the cell's six digits
    assert got.values == {"code": "90003", "quantity": "3", "expiry": "112027"}


def test_the_printed_expiry_form_is_converted_not_copied():
    from datetime import date
    assert plan_line_keys(plan_item("90003", expiry="07/07/2028"),
                          today=date(2026, 12, 8))[2].text == "072028"


def test_a_code_the_cell_cannot_take_stops_before_any_key():
    s = FakeScreen()
    with pytest.raises(EntryAborted) as err:
        write_plan_line(s, geo(), 1, 1, plan_item("S5"))
    assert err.value.step == "line:1:code"
    assert typed(s) == [] and s.keys == []


def test_a_short_numeric_code_is_a_real_code():
    """His export holds 56 codes of one or two digits, so short is not wrong."""
    from datetime import date
    s = FakeScreen()
    write_plan_line(s, geo(), 1, 1, plan_item("12"), today=date(2026, 12, 8))
    assert typed(s) == ["12", "3", "112027"]


def test_a_code_longer_than_the_cell_takes_stops_before_any_key():
    s = FakeScreen()
    with pytest.raises(EntryAborted):
        write_plan_line(s, geo(), 1, 1, plan_item("123456789"))
    assert s.keys == []


def test_a_blank_expiry_cell_stops_the_live_line_until_the_machine_test():
    """A confirmed supply has no expiry; skipping the cell is not proven yet."""
    s = FakeScreen()
    item = {"path": "existing_item", "typed": {"code": "90003", "quantity": 3}}
    with pytest.raises(EntryAborted) as err:
        write_plan_line(s, geo(), 1, 1, item)
    assert err.value.step == "line:1:expiry"
    assert s.keys == []          # nothing typed, nothing pressed


def test_an_expiry_that_is_not_a_month_stops_before_any_key():
    s = FakeScreen()
    with pytest.raises(EntryAborted) as err:
        write_plan_line(s, geo(), 1, 1, plan_item("90003", expiry="00/2027"))
    assert err.value.step == "line:1:expiry"
    assert s.keys == []
