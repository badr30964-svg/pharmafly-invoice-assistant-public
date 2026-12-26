"""The printed invoice number: read several ways, used only when they agree."""
from __future__ import annotations

from pharmafly_assistant.parsing.generic_table import invoice_number, settle_number


def test_readings_that_agree_settle_to_that_number():
    assert settle_number(["11/2026", "11/2026", "11/2026"]) == (
        "11/2026", ["11/2026"])


def test_one_lone_reading_is_not_enough():
    # a single read of a small figure is what the page pass already gave us; it
    # is not evidence on its own
    assert settle_number(["11/2026"]) == ("", ["11/2026"])


def test_a_split_blocks_and_keeps_what_was_read():
    value, seen = settle_number(["11/2026", "11/2026", "11/2021", "11/2021"])
    assert value == ""
    assert set(seen) == {"11/2026", "11/2021"}


def test_majority_alone_does_not_settle_a_number():
    value, seen = settle_number(["11/2026"] * 5 + ["11/2021"])
    assert value == ""
    assert seen[0] == "11/2026"


def test_nothing_read_is_no_number():
    assert settle_number([]) == ("", [])


def test_invoice_number_returns_value_and_readings():
    from pharmafly_assistant.ports.ocr import OcrToken
    token = OcrToken(text="11/2026", confidence=0.9, bbox=(10.0, 10.0, 90.0, 30.0))
    value, seen = invoice_number([token], 200.0, 400.0)
    assert value == "11/2026"
    assert seen == ["11/2026"]
