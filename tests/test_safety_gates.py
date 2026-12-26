"""The entry gate: nothing is typed and nothing is saved unless the row is settled.

Every test here is a failure that would have put a wrong line into Pharma Fly:
an ambiguous match, a route conflict, an unsure quantity.
"""
from datetime import date

import pytest

from pharmafly_assistant.automation.base import invoice_to_payload
from pharmafly_assistant.automation.dry_run import DryRunDriver
from pharmafly_assistant.automation.base import EntryAborted
from pharmafly_assistant.config import ValidationSettings
from pharmafly_assistant.entry_paths import ENTRY_BLOCKED, ENTRY_EXISTING, ENTRY_NEW
from pharmafly_assistant.models import (ExtractedField, Invoice, InvoiceItem,
                                        MatchResult)
from pharmafly_assistant.validation.rules import validate_invoice


def invoice(items, total=None):
    inv = Invoice()
    inv.invoice_no = ExtractedField(value="1234", confidence=0.9)
    inv.invoice_date = ExtractedField(value="2026-12-01", confidence=0.9)
    inv.supplier_name = ExtractedField(value="A SUPPLIER", confidence=0.9)
    inv.grand_total = ExtractedField(value=total, confidence=0.8)
    inv.items = items
    return inv


def line(**kw):
    base = dict(line_no=1, raw_name="CEFAXONE 1GM عضل", quantity=10,
                unit_price=53.60, expiry="11/2027",
                discount_primary=0.0, tax=0.0,
                match=MatchResult(item_id=1, code="12050", name="CEFAXONE 1GM عضل",
                                  band="high", score=0.95,
                                  barcode_to_type="6221001000019"))
    base.update(kw)
    return InvoiceItem(**base)


def test_a_settled_row_is_typed():
    it = line()
    assert it.entry_path == ENTRY_EXISTING
    # the catalogue code of the matched item, the quantity and the expiry, and
    # nothing from the money cells
    assert it.typed_values == {"code": "12050", "quantity": 10,
                               "expiry": "11/2027"}


def test_an_ambiguous_match_is_never_typed_and_never_saved():
    """Medium band: a candidate is offered, nothing is typed, nothing saved."""
    it = line(match=MatchResult(item_id=1, code="12050", band="medium", score=0.74,
                                suggested_item_id=1, suggested_code="12050",
                                suggested_name="CEFAXONE 1GM عضل"))
    assert it.entry_path == ENTRY_BLOCKED
    assert it.typed_values == {}
    rep = validate_invoice(invoice([it]), ValidationSettings(), today=date(2026, 12, 8))
    assert not rep.can_enter
    assert any(i.code == "row_blocked" for i in rep.blocking)


def test_a_route_conflict_blocks_even_at_high_confidence():
    """Same molecule, different route: وريدى must not land on عضل."""
    it = line(match=MatchResult(item_id=1, code="12050", name="CEFAXONE 1GM عضل",
                                band="high", score=0.97,
                                conflicts=["12050 CEFAXONE 1GM عضل: طريق iv مقابل im"],
                                barcode_to_type="6221001000019"))
    assert it.entry_path == ENTRY_BLOCKED
    assert "attribute_conflict" in it.blockers
    rep = validate_invoice(invoice([it]), ValidationSettings(), today=date(2026, 12, 8))
    assert not rep.can_enter
    assert any(i.code == "attribute_conflict" for i in rep.blocking)


def test_a_strength_conflict_blocks():
    it = line(match=MatchResult(item_id=1, code="12050", band="high", score=0.96,
                                conflicts=["6246 CEFAXONE 500MG IM VIAL: التركيز 1g مقابل 500mg"]))
    assert it.entry_path == ENTRY_BLOCKED
    assert "attribute_conflict" in it.blockers


def test_an_uncertain_quantity_blocks_even_a_human_choice():
    it = line(quantity=None, entry_path_override=ENTRY_EXISTING)
    assert it.entry_path == ENTRY_BLOCKED
    assert "quantity_uncertain" in it.blockers
    assert it.typed_values == {}


def test_a_quantity_the_parser_rejected_blocks():
    it = line(notes=["كمية مقروءة من نص مختلط (G034GD) - لم تُسجَّل"])
    assert it.quantity_uncertain
    assert it.entry_path == ENTRY_BLOCKED


def test_a_human_can_choose_a_new_item_but_it_is_never_the_fallback():
    it = line(match=MatchResult(band="none"))
    assert it.entry_path == ENTRY_BLOCKED
    it.entry_path_override = ENTRY_NEW
    assert it.entry_path == ENTRY_NEW
    assert it.typed_values["unit_price"] == 53.60


def test_the_driver_refuses_to_type_a_blocked_row():
    it = line(match=MatchResult(band="medium", suggested_code="12050",
                                suggested_item_id=1))
    payload = invoice_to_payload(invoice([it]))
    assert payload["blocked_items"] == 1
    assert payload["new_items"] == 0
    assert payload["items"][0]["typed"] == {}
    driver = DryRunDriver()
    with pytest.raises(EntryAborted):
        driver.enter_invoice(payload)
    assert "refuse_blocked:1" in [s["step"] for s in driver.log]
    # nothing about the row reached a type step
    assert not any(s["step"].startswith("type_") for s in driver.log)


def test_the_driver_types_a_settled_row():
    driver = DryRunDriver()
    driver.enter_invoice(invoice_to_payload(invoice([line()])))
    typed = [s for s in driver.log if s["step"].startswith("type_")]
    # the code, the quantity, the expiry: no money field is ever a key we send
    assert [s["step"] for s in typed] == ["type_code:1", "type_quantity:1",
                                          "type_expiry:1"]


def test_a_human_pick_clears_a_recorded_conflict_and_records_it():
    """A person looking at the conflict is the only thing that unblocks it."""
    from pharmafly_assistant.review.viewmodel import ReviewSession
    it = line(match=MatchResult(band="medium", suggested_item_id=1,
                                suggested_code="12050",
                                suggested_name="CEFAXONE 1GM عضل",
                                conflicts=["12050 CEFAXONE 1GM عضل: طريق iv مقابل im"]))
    session = ReviewSession(invoice([it]), validate_invoice(
        invoice([it]), ValidationSettings(), today=date(2026, 12, 8)))
    assert session.entry_path(1) == ENTRY_BLOCKED
    assert session.use_suggested_item(1)
    assert session.entry_path(1) == ENTRY_EXISTING
    assert any(e["field"] == "conflicts" for e in session.edits)
    assert any("تعارض" in n for n in it.notes)


def test_a_human_typed_quantity_clears_the_block():
    from pharmafly_assistant.review.viewmodel import ReviewSession
    it = line(quantity=None, notes=["كمية مقروءة من نص مختلط (G034GD) - لم تُسجَّل"])
    session = ReviewSession(invoice([it]), validate_invoice(
        invoice([it]), ValidationSettings(), today=date(2026, 12, 8)))
    assert session.entry_path(1) == ENTRY_BLOCKED
    session.set_field(1, "quantity", "2")
    assert session.entry_path(1) == ENTRY_EXISTING
    assert it.notes == []


def test_an_unread_discount_does_not_block_the_row():
    """The paper need not print it: the item card supplies it when the item is
    chosen, so a missing value is normal and the row carries on."""
    it = line(discount_primary=None)
    assert it.money_uncertain            # still worth saying out loud
    assert it.blockers == []
    assert it.entry_path == ENTRY_EXISTING
    assert "discount_primary" not in it.typed_values


def test_an_unread_tax_does_not_block_the_row():
    it = line(tax=None)
    assert it.entry_path == ENTRY_EXISTING
    assert "tax" not in it.typed_values


def test_a_printed_discount_that_disagrees_with_the_screen_stops_the_row():
    """The one money case that still needs a human: it usually means the wrong
    item is open, and the value is never typed over."""
    from pharmafly_assistant.entry_paths import plan_cells

    typed, problems = plan_cells({"discount_primary": 25.0},
                                 {"discount_primary": 0.0})
    assert typed == {}
    assert problems and problems[0]["field"] == "discount_primary"


def test_a_printed_discount_that_matches_the_screen_passes_quietly():
    from pharmafly_assistant.entry_paths import plan_cells

    typed, problems = plan_cells({"discount_primary": 25.0},
                                 {"discount_primary": 25.0})
    assert typed == {}
    assert problems == []


def test_a_human_pick_clears_a_recorded_conflict_and_records_it():
    """A person looking at the conflict is the only thing that unblocks it."""
    from pharmafly_assistant.review.viewmodel import ReviewSession
    it = line(match=MatchResult(band="medium", suggested_item_id=1,
                                suggested_code="12050",
                                suggested_name="CEFAXONE 1GM عضل",
                                conflicts=["12050 CEFAXONE 1GM عضل: طريق iv مقابل im"]))
    session = ReviewSession(invoice([it]), validate_invoice(
        invoice([it]), ValidationSettings(), today=date(2026, 12, 8)))
    assert session.entry_path(1) == ENTRY_BLOCKED
    assert session.use_suggested_item(1)
    assert session.entry_path(1) == ENTRY_EXISTING
    assert any(e["field"] == "conflicts" for e in session.edits)
    assert any("تعارض" in n for n in it.notes)


def test_a_human_typed_quantity_clears_the_block():
    from pharmafly_assistant.review.viewmodel import ReviewSession
    it = line(quantity=None, notes=["كمية مقروءة من نص مختلط (G034GD) - لم تُسجَّل"])
    session = ReviewSession(invoice([it]), validate_invoice(
        invoice([it]), ValidationSettings(), today=date(2026, 12, 8)))
    assert session.entry_path(1) == ENTRY_BLOCKED
    session.set_field(1, "quantity", "2")
    assert session.entry_path(1) == ENTRY_EXISTING
    assert it.notes == []



def test_a_row_with_an_unread_quantity_can_never_be_accepted():
    """The quantity is a precondition, not advice: his pen circles defeat the
    reader, and a row accepted with a blank quantity is stock he did not buy."""
    from pharmafly_assistant.review.viewmodel import ReviewSession
    it = line(quantity=None, expiry="20290901",
              match=MatchResult(band="high", item_id=1, code="700123",
                                name="SACROFER 5ML 5AMP", barcode_to_type="6221"))
    session = ReviewSession(invoice([it]), validate_invoice(
        invoice([it]), ValidationSettings(), today=date(2026, 12, 8)))
    assert session.entry_path(1) == ENTRY_BLOCKED
    session.mark_accepted(1, "pressed enter")
    assert not session.is_accepted(1)
    assert session.entry_path(1) == ENTRY_BLOCKED
