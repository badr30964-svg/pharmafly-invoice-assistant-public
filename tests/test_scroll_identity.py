"""Row identity while the grid scrolls, held to the invoice he sent scrolled.

The still of invoice 3791797 showed rows 10 to 16 with the caret in row 14, and
the grid eight rows tall. Those numbers are the test: with the scrollbar at nine
the first visible row is 10, and the caret's height inside the window has to come
out as 14. The second still, of 15112, shows the grid at the top, which is the
case where nothing has scrolled yet.
"""
import pytest

from pharmafly_assistant.automation.scroll import (Advance, RowUnknown,
                                                   ScrollInfo, check_row_number,
                                                   classify_advance,
                                                   row_from_editor)

GRID_TOP = 510
HEADER = 40
PITCH = 16
PAGE = 8          # the invoice grid is 181 px tall: (181 - 40) // 16


def at_top():
    return ScrollInfo.from_get_scroll_info(npos=0, nmin=0, nmax=40, npage=PAGE)


def scrolled(n):
    return ScrollInfo.from_get_scroll_info(npos=n, nmin=0, nmax=40, npage=PAGE)


def editor_top_for(visible_index):
    """The editor top for the nth visible row, counting the first as 0."""
    return GRID_TOP + HEADER + visible_index * PITCH


# --- the scrollbar reading ------------------------------------------------
def test_at_the_top_the_first_visible_row_is_one():
    assert at_top().first_visible_row() == 1


def test_the_scrolled_invoice_names_rows_ten_to_seventeen():
    info = scrolled(9)
    assert info.first_visible_row() == 10
    assert info.last_visible_row() == 17


def test_the_scrolled_still_puts_the_caret_in_row_fourteen():
    """Row 14 was the green cell, fifth visible row of a grid scrolled to nine."""
    row = row_from_editor(editor_top_for(4), GRID_TOP, HEADER, PITCH,
                          scrolled(9).first_visible_row())
    assert row == 14


def test_a_scrollbar_that_reports_no_page_is_refused():
    with pytest.raises(RowUnknown):
        ScrollInfo.from_get_scroll_info(npos=3, nmin=0, nmax=40, npage=0)


def test_a_negative_position_is_refused():
    with pytest.raises(RowUnknown):
        ScrollInfo.from_get_scroll_info(npos=-1, nmin=0, nmax=40, npage=PAGE)


# --- the caret inside the window ------------------------------------------
def test_the_first_visible_row_is_the_first_row_of_the_window():
    assert row_from_editor(editor_top_for(0), GRID_TOP, HEADER, PITCH, 10) == 10


def test_a_caret_that_is_not_on_a_row_boundary_is_refused():
    with pytest.raises(RowUnknown):
        row_from_editor(editor_top_for(0) + 7, GRID_TOP, HEADER, PITCH, 1)


def test_a_caret_above_the_first_row_is_refused():
    with pytest.raises(RowUnknown):
        row_from_editor(GRID_TOP + 10, GRID_TOP, HEADER, PITCH, 1)


# --- what one Enter did ---------------------------------------------------
def test_an_ordinary_advance_moves_one_row_and_does_not_scroll():
    got = classify_advance(editor_top_for(2), editor_top_for(3),
                           at_top(), at_top(), GRID_TOP, HEADER, PITCH)
    assert got.kind == "advance"
    assert got.row == 4


def test_the_scroll_he_described_keeps_the_caret_and_moves_the_rows():
    """His words: on a long invoice the grid scrolls up, not the caret down."""
    got = classify_advance(editor_top_for(7), editor_top_for(7),
                           scrolled(9), scrolled(10), GRID_TOP, HEADER, PITCH)
    assert got.kind == "scrolled"
    assert got.row == 18          # the last visible row of the new window


def test_a_scroll_and_a_move_together_is_refused():
    got = classify_advance(editor_top_for(7), editor_top_for(8),
                           scrolled(9), scrolled(10), GRID_TOP, HEADER, PITCH)
    assert got.kind == "unexpected"


def test_a_jump_of_two_rows_is_refused():
    got = classify_advance(editor_top_for(1), editor_top_for(3),
                           at_top(), at_top(), GRID_TOP, HEADER, PITCH)
    assert got.kind == "unexpected"
    assert not got.ok


def test_a_scroll_of_more_than_one_row_is_refused():
    got = classify_advance(editor_top_for(7), editor_top_for(7),
                           scrolled(9), scrolled(12), GRID_TOP, HEADER, PITCH)
    assert got.kind == "unexpected"


def test_an_unreadable_scroll_position_is_refused_rather_than_assumed():
    got = classify_advance(editor_top_for(7), editor_top_for(7),
                           None, scrolled(10), GRID_TOP, HEADER, PITCH)
    assert got.kind == "unexpected"
    assert "scroll" in got.reason


# --- the independent read -------------------------------------------------
def test_the_printed_row_number_confirms_the_computed_row():
    assert check_row_number(14, 14) == 14


def test_a_printed_row_that_disagrees_stops_the_line():
    with pytest.raises(RowUnknown):
        check_row_number(14, 13)


def test_an_unread_row_number_is_not_a_confirmation():
    with pytest.raises(RowUnknown):
        check_row_number(14, None)


def test_the_advance_result_is_truthy_only_when_it_is_safe():
    assert Advance("advance", 2).ok
    assert Advance("scrolled", 18).ok
    assert not Advance("unexpected", None).ok
