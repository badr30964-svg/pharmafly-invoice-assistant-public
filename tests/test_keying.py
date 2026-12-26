"""The three cells a line is written through, and the refusals around them.

The formats are his: the quantity is a plain whole number, and the expiry is six
digits `MMYYYY`. The dates here are the ones printed on the three paper invoices
he sent on 16 December 2026, so the parsing is held to what the supplier actually
prints rather than to a convenient example.
"""
from datetime import date

import pytest

from pharmafly_assistant.automation.keying import (NotKeyable, code_keystrokes,
                                                   expiry_keystrokes,
                                                   keystrokes_for,
                                                   quantity_keystrokes)
from pharmafly_assistant.messages_ar import (CODE_UNREADABLE_AR, EXPIRY_PAST_AR,
                                             EXPIRY_UNREADABLE_AR,
                                             QTY_NOT_WHOLE_AR)

TODAY = date(2026, 12, 16)


# --- the code -------------------------------------------------------------
def test_a_printed_code_is_keyed_as_it_stands():
    for code in ("24629", "34855", "63511", "8628", "12050"):
        assert code_keystrokes(code).text == code


def test_arabic_indic_digits_are_keyed_as_ascii():
    assert code_keystrokes("٦٣٥١١").text == "63511"


def test_a_code_with_letters_is_refused():
    with pytest.raises(NotKeyable) as err:
        code_keystrokes("a1261297")
    assert err.value.message_ar == CODE_UNREADABLE_AR


def test_an_empty_code_is_refused():
    with pytest.raises(NotKeyable):
        code_keystrokes("")


# --- the quantity ---------------------------------------------------------
def test_the_whole_quantity_is_keyed_as_a_plain_number():
    assert quantity_keystrokes("5").text == "5"
    assert quantity_keystrokes("12").text == "12"


def test_a_half_or_a_decimal_is_not_keyed():
    for raw in ("1/2", "2.5", "2,5"):
        with pytest.raises(NotKeyable) as err:
            quantity_keystrokes(raw)
        assert err.value.message_ar == QTY_NOT_WHOLE_AR


def test_a_printed_plus_form_is_folded_into_one_number():
    """His words: the paper prints 5+2 and he types 7, and بونص stays untouched."""
    keyed = quantity_keystrokes("5+2")
    assert keyed.text == "7"
    assert "7" in keyed.warning


def test_a_plus_form_with_arabic_digits_and_spaces_still_sums():
    assert quantity_keystrokes("\u0665 + \u0662").text == "7"


def test_a_broken_plus_form_is_refused():
    for raw in ("5+", "+2", "5+x"):
        with pytest.raises(NotKeyable) as err:
            quantity_keystrokes(raw)
        assert err.value.message_ar == QTY_NOT_WHOLE_AR


def test_zero_is_not_keyed():
    with pytest.raises(NotKeyable):
        quantity_keystrokes("0")


# --- the expiry -----------------------------------------------------------
def test_the_papers_day_month_year_becomes_six_digits():
    assert expiry_keystrokes("07/07/2028", today=TODAY).text == "072028"
    assert expiry_keystrokes("01/01/2030", today=TODAY).text == "012030"
    assert expiry_keystrokes("11/11/2027", today=TODAY).text == "112027"
    assert expiry_keystrokes("06/06/2029", today=TODAY).text == "062029"


def test_the_cells_own_form_is_accepted_unchanged():
    assert expiry_keystrokes("08/2028", today=TODAY).text == "082028"
    assert expiry_keystrokes("082028", today=TODAY).text == "082028"


def test_an_iso_date_is_accepted():
    assert expiry_keystrokes("2028-07-07", today=TODAY).text == "072028"


def test_the_calendar_date_is_kept_for_the_log():
    assert expiry_keystrokes("07/07/2028", today=TODAY).iso == "2028-07-07"


def test_a_batch_number_alone_is_not_a_date():
    with pytest.raises(NotKeyable) as err:
        expiry_keystrokes("a1261297", today=TODAY)
    assert err.value.message_ar == EXPIRY_UNREADABLE_AR


def test_an_ambiguous_day_and_month_is_keyed_but_flagged():
    """05/08/2028 is 5 August on the paper and 8 May if the reader swapped them."""
    keyed = expiry_keystrokes("05/08/2028", today=TODAY)
    assert keyed.text == "082028"
    assert keyed.warning


def test_a_date_that_has_already_passed_is_refused():
    with pytest.raises(NotKeyable) as err:
        expiry_keystrokes("07/07/2025", today=TODAY)
    assert err.value.message_ar == EXPIRY_PAST_AR


def test_a_date_far_too_far_ahead_is_refused():
    with pytest.raises(NotKeyable):
        expiry_keystrokes("07/07/2050", today=TODAY)


def test_nothing_known_means_nothing_typed():
    for raw in ("", None, "??"):
        with pytest.raises(NotKeyable):
            expiry_keystrokes(raw, today=TODAY)


# --- the one entry point the batch uses -----------------------------------
def test_the_batch_asks_by_cell_name():
    assert keystrokes_for("code", "63511").text == "63511"
    assert keystrokes_for("quantity", "2").text == "2"
    assert keystrokes_for("expiry", "07/07/2028", today=TODAY).text == "072028"


def test_a_cell_we_never_write_is_refused():
    """بونص is not on the Enter walk, so it is not a cell the batch may type."""
    with pytest.raises(NotKeyable):
        keystrokes_for("bonus", "1")
