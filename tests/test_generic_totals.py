"""Stage 4: the item list ends at the totals zone."""
from __future__ import annotations

from pharmafly_assistant.parsing.generic_table import _totals_zone


def test_a_named_line_with_a_date_keeps_the_body_open():
    cells = {"name": ["ITEM NAME"], "qty": ["5"], "expiry": ["012029"], "price": ["12.50"]}
    assert _totals_zone(cells, "ITEM NAME", "012029", 9) == ""


def test_amounts_with_no_name_anywhere_end_the_body():
    cells = {"name": [], "qty": ["1"], "price": ["1250.00"]}
    assert _totals_zone(cells, "", "", 0) == "amounts with no item name"


def test_an_amount_printed_where_the_name_goes_ends_the_body():
    cells = {"name": ["340.75"], "price": ["340.75"]}
    assert _totals_zone(cells, "340.75", "", 0) == "amount printed where the item name goes"


def test_a_wrapped_name_line_keeps_the_body_open():
    cells = {"name": ["SECOND HALF OF A LONG"], "qty": [], "price": []}
    assert _totals_zone(cells, "SECOND HALF OF A LONG", "", 19) == ""


def test_a_line_whose_name_landed_outside_the_band_is_kept():
    # his statement does this: the amounts land in the bands, the name sits left
    # of them. Letters on the line mean it is an item, not a total.
    cells = {"name": [], "qty": ["2"], "price": ["18.00"]}
    assert _totals_zone(cells, "", "", 11) == ""
