from datetime import date
from pathlib import Path

from pharmafly_assistant.config import ValidationSettings
from pharmafly_assistant.models import (ExtractedField, Invoice, InvoiceItem,
                                        MatchResult)
from pharmafly_assistant.validation.rules import validate_invoice


def make_invoice(items, grand_total=None):
    inv = Invoice()
    inv.invoice_no = ExtractedField(value="1234", confidence=0.9)
    inv.invoice_date = ExtractedField(value="2026-12-01", confidence=0.9)
    inv.supplier_name = ExtractedField(value="Ibn Sina", confidence=0.9)
    inv.grand_total = ExtractedField(value=grand_total, confidence=0.8)
    inv.items = items
    return inv


def item(**kw):
    base = dict(line_no=1, raw_name="FLAGYL 500MG 20 TAB", quantity=2,
                unit_price=24.0, expiry="11/2027",
                discount_primary=0.0, tax=0.0,
                match=MatchResult(item_id=1, code="A1",
                                  band="high", score=0.95))
    base.update(kw)
    return InvoiceItem(**base)


def test_clean_invoice_passes():
    rep = validate_invoice(make_invoice([item()], grand_total=48.0),
                           ValidationSettings(), today=date(2026, 12, 6))
    assert rep.can_enter


def test_missing_quantity_blocks():
    rep = validate_invoice(make_invoice([item(quantity=None)]),
                           ValidationSettings(), today=date(2026, 12, 6))
    assert not rep.can_enter
    assert any(i.code == "qty_invalid" for i in rep.blocking)


def test_total_mismatch_is_a_warning_not_an_edit():
    it = item()
    rep = validate_invoice(make_invoice([it], grand_total=100.0),
                           ValidationSettings(), today=date(2026, 12, 6))
    assert any(i.code == "total_mismatch" for i in rep.warnings)
    assert it.unit_price == 24.0            # nothing silently changed


def test_past_expiry_warns():
    rep = validate_invoice(make_invoice([item(expiry="2020-01-01")]),
                           ValidationSettings(), today=date(2026, 12, 6))
    assert any(i.code == "expiry_past" for i in rep.warnings)


def test_an_unsettled_item_is_blocked_instead_of_becoming_a_new_item():
    """A line the matcher could not settle is blocked, not entered as new.

    Creating an item in Pharma Fly is a deliberate act by a human. It is never
    the fallback for a line we are unsure about.
    """
    it = item(match=MatchResult(band="none"))
    rep = validate_invoice(make_invoice([it]), ValidationSettings(),
                           today=date(2026, 12, 6))
    assert it.entry_path == "blocked"
    assert not it.typed_values
    assert not rep.can_enter
    assert any(i.code == "row_blocked" for i in rep.blocking)


def test_new_item_without_price_blocks():
    """A human-chosen new item still needs its price before it can be entered."""
    it = item(match=MatchResult(band="none"), unit_price=None,
              entry_path_override="new_item")
    rep = validate_invoice(make_invoice([it]), ValidationSettings(),
                           today=date(2026, 12, 6))
    assert not rep.can_enter
    assert any(i.code == "new_item_price_missing" for i in rep.blocking)


def test_new_item_without_barcode_warns_but_does_not_block():
    it = item(match=MatchResult(band="none"), barcode=None,
              entry_path_override="new_item")
    rep = validate_invoice(make_invoice([it]), ValidationSettings(),
                           today=date(2026, 12, 6))
    assert rep.can_enter
    assert any(i.code == "new_item_barcode_missing" for i in rep.warnings)


def test_existing_item_needs_no_price_at_all():
    """For an existing item Pharma Fly fills the price from the quantity."""
    it = item(unit_price=None)
    assert it.entry_path == "existing_item"
    rep = validate_invoice(make_invoice([it]), ValidationSettings(),
                           today=date(2026, 12, 6))
    assert rep.can_enter
    assert not any(i.code in ("price_invalid", "new_item_price_missing")
                   for i in rep.issues)


def test_writing_inside_the_pharmafly_folder_is_refused(tmp_path):
    """The invariant: Pharma Fly and its data are never written to."""
    import pytest
    from pharmafly_assistant.config import load_settings

    pf = tmp_path / "pf_install"
    pf.mkdir()
    s = load_settings()
    s.paths.pharmafly_dir = str(pf)
    with pytest.raises(ValueError):
        s.guard_write(pf / "data" / "invoices.db")
    # a path outside it is fine, and comes back unchanged
    outside = tmp_path / "our_data" / "Review" / "job.json"
    assert Path(s.guard_write(outside)).resolve() == outside.resolve()
