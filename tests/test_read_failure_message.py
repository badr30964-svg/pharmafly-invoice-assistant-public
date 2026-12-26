"""The sentence he sees must name the failure he can actually fix."""
from launcher import read_failure_message
from pharmafly_assistant import messages_ar as msgs
from pharmafly_assistant.parsing.supplier_templates import (NotAPurchaseInvoice,
                                                            SupplierUnknown,
                                                            TableNotFound)


def test_a_page_whose_table_was_not_found_says_so():
    assert read_failure_message(TableNotFound()) == msgs.TABLE_NOT_FOUND_AR


def test_an_unknown_supplier_says_so():
    assert read_failure_message(SupplierUnknown()) == msgs.SUPPLIER_UNKNOWN_AR


def test_a_price_list_is_not_reported_as_a_bad_photo():
    assert read_failure_message(NotAPurchaseInvoice()) == msgs.PRICE_LIST_AR


def test_a_file_that_is_not_an_image_says_that():
    exc = ValueError("cannot read image: C:/Users/ahmed/Desktop/x.jpg (bad)")
    assert read_failure_message(exc) == msgs.IMAGE_UNREADABLE_AR


def test_anything_unnamed_keeps_the_generic_sentence():
    assert read_failure_message(RuntimeError("boom")) == msgs.READ_FAILED_AR
    assert read_failure_message(None) == msgs.READ_FAILED_AR
