"""Grid geometry, driven by the numbers from the 15 December 2026 capture.

The rectangles here are the ones Pharma Fly reported on the pharmacy PC: the
grid at 291,564, 680x181, the first row's editor at y=604, the next at y=620,
and the three x positions the editor took as focus moved right. They live here,
in a test, and never in the program: they describe one form on one machine, and
a different form would make them wrong.
"""
import pytest

from pharmafly_assistant.automation.grid_geometry import (CellMismatch,
                                                          GridGeometry, Rect)
from pharmafly_assistant.automation.locators import Locators

# --- the capture ----------------------------------------------------------
GRID = Rect(291, 564, 680, 181)
HEADER = 40
PITCH = 16

EDITOR_ITEM_ROW1 = Rect(319, 604, 35, 15)      # 001, first stop of row 1
EDITOR_NEXT_COL = Rect(559, 604, 28, 15)       # 005
EDITOR_THIRD_COL = Rect(818, 604, 42, 15)      # 006
EDITOR_ITEM_ROW2 = Rect(319, 620, 35, 15)      # 007, same column, next row

# the bands those observations prove, relative to the grid's left edge
BANDS = {"item_cell": (28, 63),
         "quantity_cell": (268, 296),
         "extra_cell": (527, 569)}


def geometry(**kw):
    return GridGeometry(grid=GRID, header_height=HEADER, row_height=PITCH,
                        columns=dict(BANDS), **kw)


# --- the rhythm -----------------------------------------------------------
def test_the_row_comes_from_the_editor_top():
    g = geometry()
    assert g.row_at(EDITOR_ITEM_ROW1) == 1
    assert g.row_at(EDITOR_ITEM_ROW2) == 2


def test_every_observed_stop_is_recognised_as_its_own_column():
    g = geometry()
    assert g.column_at(EDITOR_ITEM_ROW1) == "item_cell"
    assert g.column_at(EDITOR_NEXT_COL) == "quantity_cell"
    assert g.column_at(EDITOR_THIRD_COL) == "extra_cell"


def test_the_same_column_on_the_next_row_is_still_that_column():
    g = geometry()
    assert g.where(EDITOR_ITEM_ROW2) == (2, "item_cell")


def test_eight_rows_fit_below_the_header():
    assert geometry().rows_visible() == 8


# --- refusals -------------------------------------------------------------
def test_a_cell_the_capture_never_saw_is_not_named():
    g = geometry()
    somewhere_else = Rect(420, 604, 30, 15)
    assert g.column_at(somewhere_else) == ""
    assert g.where(somewhere_else) == (1, "")


def test_an_editor_above_the_header_is_not_a_row():
    g = geometry()
    assert g.row_at(Rect(319, 570, 35, 15)) is None


def test_a_top_that_is_between_two_rows_is_refused():
    g = geometry()
    assert g.row_at(Rect(319, 611, 35, 15)) is None      # half a row off


def test_assert_cell_passes_on_the_right_cell():
    geometry().assert_cell(EDITOR_ITEM_ROW2, 2, "item_cell")


def test_assert_cell_refuses_the_wrong_row():
    with pytest.raises(CellMismatch) as err:
        geometry().assert_cell(EDITOR_ITEM_ROW2, 1, "item_cell")
    assert err.value.found_row == 2 and err.value.expected_row == 1


def test_assert_cell_refuses_the_wrong_column():
    with pytest.raises(CellMismatch) as err:
        geometry().assert_cell(EDITOR_NEXT_COL, 1, "item_cell")
    assert err.value.found_column == "quantity_cell"
    assert err.value.expected_column == "item_cell"


def test_assert_cell_refuses_a_cell_it_cannot_name():
    with pytest.raises(CellMismatch):
        geometry().assert_cell(Rect(420, 604, 30, 15), 1, "item_cell")


# --- derived rectangles ---------------------------------------------------
def test_cell_rect_follows_the_same_rhythm():
    g = geometry()
    assert g.cell_rect(2, "item_cell") == Rect(319, 620, 35, 16)
    assert g.cell_rect(1, "quantity_cell") == Rect(559, 604, 28, 16)


def test_an_unknown_column_has_no_rectangle():
    with pytest.raises(KeyError):
        geometry().cell_rect(1, "total")


# --- wiring to the locator file ------------------------------------------
def test_geometry_is_built_from_the_locator_file():
    loc = Locators(data={
        "grid_geometry": {"header_height": HEADER, "row_height": PITCH},
        "grid_columns": {k: list(v) for k, v in BANDS.items()},
    })
    g = GridGeometry.from_locators(loc, GRID)
    assert g.where(EDITOR_THIRD_COL) == (1, "extra_cell")


def test_a_bad_rhythm_is_refused_at_construction():
    with pytest.raises(ValueError):
        GridGeometry(grid=GRID, header_height=HEADER, row_height=0)
    with pytest.raises(ValueError):
        GridGeometry(grid=GRID, header_height=-1, row_height=PITCH)


# --- the locator template keeps the unknowns open -------------------------
def test_the_template_carries_only_coordinates_that_were_measured():
    """Updated 17 December 2026, when the screenshots measured the boxes.

    The old rule was that the header fields stayed empty because the capture could
    not tell them apart. The exact screenshots settled that, so the boxes now carry
    offsets, and the rule becomes: a coordinate is present only where a measurement
    put it. The keyboard sequence is still unknown and still empty, which is what
    keeps the driver from starting a run on a guess.
    """
    loc = Locators()
    assert loc.data["items_grid"]["class_name"] == "MSFlexGridWndClass"
    assert loc.column_bands() == {"item_cell": [28, 63],
                                  "quantity_cell": [268, 296],
                                  "expiry_cell": [527, 569]}
    # nothing was measured for the key sequence, so it stays empty
    for key, value in loc.data["keyboard"].items():
        if not key.startswith("_"):
            assert value == "", key
