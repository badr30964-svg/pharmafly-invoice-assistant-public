"""Every write is read back, and a blank read is a failure.

The values here are the ones the batch actually sends: the code as printed, the
quantity with the bonus folded in, the expiry as six digits. The reads are what
the program shows afterwards, which is not always the same string.
"""
import pytest

from pharmafly_assistant.automation.readback import (ReadBackFailed, canonical,
                                                    confirm, confirm_from)
from pharmafly_assistant.messages_ar import (READBACK_EMPTY_AR,
                                             READBACK_MISMATCH_AR)


class FakeEditor:
    def __init__(self, text):
        self.text = text

    def read_text(self):
        return self.text


# --- shape is allowed to change ------------------------------------------
def test_the_expiry_read_back_in_the_programs_own_layout_passes():
    """We type 072028; the mask shows 07/2028; it is the same month and year."""
    assert confirm("expiry", "072028", "07/2028").read == "07/2028"


def test_a_leading_zero_added_by_the_mask_is_the_same_code():
    assert confirm("code", "63511", "063511")


def test_arabic_indic_digits_in_the_read_back_are_the_same_number():
    assert confirm("quantity", "7", "\u0667")


def test_plain_equality_passes():
    assert confirm("quantity", "12", "12")


# --- digits are not allowed to change ------------------------------------
def test_a_different_month_is_a_mismatch():
    with pytest.raises(ReadBackFailed) as err:
        confirm("expiry", "072028", "08/2028")
    assert err.value.message_ar == READBACK_MISMATCH_AR


def test_a_different_quantity_is_a_mismatch():
    with pytest.raises(ReadBackFailed):
        confirm("quantity", "7", "1")


def test_a_truncated_code_is_a_mismatch():
    with pytest.raises(ReadBackFailed):
        confirm("code", "63511", "6351")


# --- a blank read is never a pass ----------------------------------------
def test_nothing_read_is_a_failure_not_a_pass():
    for read in (None, "", "   "):
        with pytest.raises(ReadBackFailed) as err:
            confirm("code", "63511", read)
        assert err.value.message_ar == READBACK_EMPTY_AR


# --- the editor still open on the cell -----------------------------------
def test_the_check_reads_the_editor_that_is_still_open():
    got = confirm_from("expiry", "072028", FakeEditor("07/2028"))
    assert got.field == "expiry"


def test_an_editor_that_reports_nothing_stops_the_line():
    with pytest.raises(ReadBackFailed):
        confirm_from("quantity", "7", FakeEditor(""))


# --- the comparison itself -----------------------------------------------
def test_canonical_keeps_the_significant_digits():
    assert canonical("07/2028") == "72028"
    assert canonical("072028") == "72028"
    assert canonical("0") == "0"
    assert canonical("") == ""
    assert canonical(None) == ""
