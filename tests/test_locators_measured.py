"""The locator entries, held to the pixels they came from.

Every number here was measured on his screen on 17 December 2026: the invoice form
at 237,262,713x556 with the probe's rectangles inside it, and the three editor
stops from two captures plus the exact screenshots.
"""
import pytest

from pharmafly_assistant.automation.grid_geometry import GridGeometry, Rect
from pharmafly_assistant.automation.locators import Locators

FORM = (237, 262, 713, 556)          # the invoice form on his screen
GRID = Rect(253, 446, 680, 181)      # the items grid inside it


@pytest.fixture(scope="module")
def loc():
    return Locators()


def test_the_driver_now_has_everything_it_needs_to_start(loc):
    assert loc.missing() == []
    assert loc.complete


@pytest.mark.parametrize("key,offset,size", [
    ("supplier_field", (26, 122), (53, 28)),
    ("invoice_no_field", (24, 67), (177, 28)),
    ("invoice_date_field", (210, 68), (81, 28)),
])
def test_each_header_box_sits_where_the_probe_saw_it(loc, key, offset, size):
    entry = loc.data[key]
    assert tuple(entry["offset"]) == offset
    assert tuple(entry["size"]) == size


def test_the_three_bands_are_the_ones_the_editor_rectangles_proved(loc):
    assert loc.column_bands() == {"item_cell": [28, 63],
                                  "quantity_cell": [268, 296],
                                  "expiry_cell": [527, 569]}


def test_the_bands_recognise_the_editor_that_the_probe_caught(loc):
    """The editor sat at 281,550 in a 35x15 box, holding a five digit code."""
    geo = GridGeometry.from_locators(loc, GRID)
    editor = Rect(281, 550, 35, 15)
    assert geo.column_at(editor) == "item_cell"


def test_the_bands_do_not_overlap(loc):
    bands = sorted(loc.column_bands().values())
    for (a0, a1), (b0, b1) in zip(bands, bands[1:]):
        assert a1 < b0, (a0, a1, b0, b1)


def test_the_grid_keeps_its_measured_rhythm(loc):
    assert loc.grid_geometry() == {"header_height": 40, "row_height": 16}
