"""Medicines need an expiry, supplies do not, and a name alone decides nothing.

His rule, from his own workflow (memory: pharma-fly, Dec 8 2026): medicines are
entered with an expiry date; supplies such as creams, oils and shampoo are
entered without one, and the cell is left blank. Pharma Fly holds that as the
item's category; the catalogue export we were given has no category column, so
the program can only offer the question, never answer it.
"""
from datetime import date

from pharmafly_assistant.automation.dry_run import DryRunDriver
from pharmafly_assistant.config import ValidationSettings
from pharmafly_assistant.entry_paths import ENTRY_BLOCKED, ENTRY_EXISTING
from pharmafly_assistant.models import (ExtractedField, Invoice, InvoiceItem,
                                        MatchResult)
from pharmafly_assistant.review.viewmodel import ReviewSession
from pharmafly_assistant.product_class import (CLASS_MEDICINE, CLASS_SUPPLY,
                                               CLASS_UNKNOWN, classify)
from pharmafly_assistant.validation.rules import validate_invoice


def line(**kw):
    base = dict(line_no=1, raw_name="PARACETAMOL 500MG 20 TAB", quantity=2,
                unit_price=12.5, discount_primary=0.0, tax=0.0,
                match=MatchResult(item_id=1, code="90001",
                                  name="PARACETAMOL 500MG 20 TAB",
                                  band="high", score=0.95))
    base.update(kw)
    return InvoiceItem(**base)


def invoice(items):
    return Invoice(items=items,
                   supplier_name=ExtractedField(value="S", confidence=1.0),
                   invoice_no=ExtractedField(value="1", confidence=1.0))


def test_a_dose_form_or_a_strength_makes_it_a_medicine():
    assert classify("PARACETAMOL 500MG 20 TAB") == CLASS_MEDICINE
    assert classify("BETNOVATE CREAM 0.1%") == CLASS_MEDICINE  # a cream, and a drug
    # a cream with no strength is only a candidate, which is why a person has to
    # confirm it before the expiry cell is left blank
    assert classify("BETNOVATE CREAM") == CLASS_SUPPLY
    assert classify("SYNTH SALINE 1L") == CLASS_MEDICINE
    assert classify("قرص باراسيتامول 500 مجم") == CLASS_MEDICINE


def test_a_supply_name_is_only_a_candidate_never_a_decision():
    assert classify("SHAMPOO HERBAL 250ML") == CLASS_SUPPLY
    assert classify("OLIVE OIL 100ML") == CLASS_SUPPLY
    assert classify("كريم مرطب") == CLASS_SUPPLY
    it = line(raw_name="SHAMPOO HERBAL 250ML",
              match=MatchResult(item_id=2, code="90010", name="SHAMPOO HERBAL 250ML",
                                band="high", score=0.95))
    assert it.supply_candidate is True
    assert it.expiry_required is True      # no person has said it is a supply
    assert "expiry_missing" in it.blockers


def test_an_unclassified_name_needs_an_expiry_too():
    assert classify("مبيعات غير مكوده") == CLASS_UNKNOWN
    it = line(raw_name="مبيعات غير مكوده",
              match=MatchResult(item_id=3, code="90011", name="مبيعات غير مكوده",
                                band="high", score=0.95))
    assert "expiry_missing" in it.blockers
    rep = validate_invoice(invoice([it]), ValidationSettings(), today=date(2026, 12, 8))
    assert not rep.can_enter


def test_a_confirmed_supply_is_planned_without_an_expiry_and_never_invents_one():
    it = line(raw_name="SHAMPOO HERBAL 250ML", supply_override=True,
              match=MatchResult(item_id=2, code="90010", name="SHAMPOO HERBAL 250ML",
                                band="high", score=0.95))
    assert it.expiry_required is False
    assert it.blockers == []
    assert it.entry_path == ENTRY_EXISTING
    assert it.typed_values == {"code": "90010", "quantity": 2}
    drv = DryRunDriver()
    drv.enter_invoice({"supplier": "S", "invoice_no": "1", "invoice_date": "",
                       "items": [{"path": ENTRY_EXISTING, "line": 1,
                                  "typed": it.typed_values}]})
    steps = [s["step"] for s in drv.log]
    assert "type_code:1" in steps and "type_quantity:1" in steps
    assert "skip_expiry:1" in steps
    assert not any(s.startswith("type_expiry") for s in steps)


def test_a_medicine_with_no_expiry_is_blocked_not_filled_in():
    it = line()
    assert "expiry_missing" in it.blockers
    assert it.entry_path == ENTRY_BLOCKED
    assert it.typed_values == {}


def test_a_person_can_settle_a_supply_row_and_it_is_recorded():
    it = line(raw_name="SHAMPOO HERBAL 250ML",
              match=MatchResult(item_id=2, code="90010", name="SHAMPOO HERBAL 250ML",
                                band="high", score=0.95))
    inv = invoice([it])
    session = ReviewSession(inv, validate_invoice(inv, ValidationSettings(),
                                                 today=date(2026, 12, 8)))
    assert session.entry_path(1) == ENTRY_BLOCKED      # expiry is required
    assert session.mark_supply(1, "supply per the review")
    assert session.entry_path(1) == ENTRY_EXISTING
    assert it.typed_values == {"code": "90010", "quantity": 2}
    assert any(e["field"] == "supply_override" for e in session.edits)
    assert any("مستلزم" in n for n in it.notes)
