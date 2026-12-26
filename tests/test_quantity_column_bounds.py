from types import SimpleNamespace

from pharmafly_assistant.parsing.line_parser import _quantity_in_column


def test_only_the_number_in_the_measured_column_counts():
    column = SimpleNamespace(x0=100, x1=120)
    assert _quantity_in_column(column, [(4, 99), (2, 103), (8, 120)]) == 2
    assert _quantity_in_column(column, [(4, 99)]) is None


def test_two_numbers_in_the_column_are_not_confirmation():
    column = SimpleNamespace(x0=100, x1=120)
    assert _quantity_in_column(column, [(2, 108), (3, 108)]) is None
    assert _quantity_in_column(column, [(2, 108), (2, 109)]) is None
    assert _quantity_in_column(None, [(2, 108)]) is None
