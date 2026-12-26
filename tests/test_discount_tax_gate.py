"""The item-card rule for خصم اساسى and ضريبة, as tests.

His instruction of 14 December 2026: both values come from the item card when
the item is chosen, and the program never types them. The older rule the code
was written against (8 December: he types both on every line) is gone.

So this file holds the accepted-versus-blocked pair:

  * a row whose match, quantity and expiry are settled is ready to type, even
    when the page prints no discount or tax at all;
  * the same row is blocked when the quantity or the match is not settled;
  * a printed money value that disagrees with the cell on screen stops the row
    for a human, and is never typed over.
"""
from __future__ import annotations

from datetime import date

from pharmafly_assistant.config import ValidationSettings
from pharmafly_assistant.entry_paths import (ENTRY_BLOCKED, ENTRY_EXISTING,
                                             EXISTING_BARCODE_FIELDS,
                                             plan_cells, plan_money_cells)
from pharmafly_assistant.models import (ExtractedField, Invoice, InvoiceItem,
                                        MatchResult)
from pharmafly_assistant.review.viewmodel import ReviewSession
from pharmafly_assistant.validation.rules import validate_invoice


def _invoice(item: InvoiceItem) -> Invoice:
    return Invoice(items=[item],
                   supplier_name=ExtractedField(value="SUPPLIER ONE", confidence=1.0),
                   invoice_no=ExtractedField(value="INV-1", confidence=1.0))


def _line(**over) -> InvoiceItem:
    base = dict(line_no=1, raw_name="PARACETAMOL 500MG", quantity=2.0,
                unit_price=12.5, expiry="07/2028", discount_primary=0.0, tax=0.0)
    base.update(over)
    item = InvoiceItem(**base)
    item.match = MatchResult(item_id=1, code="90001", name="PARACETAMOL 500MG",
                             band="high", score=1.0)
    return item


def _session(item: InvoiceItem) -> ReviewSession:
    inv = _invoice(item)
    return ReviewSession(inv, validate_invoice(inv, ValidationSettings(),
                                               today=date(2026, 12, 19)))


def test_a_settled_row_is_ready_to_type():
    item = _line()
    assert item.blockers == []
    assert item.entry_path == ENTRY_EXISTING
    assert _session(item).entry_path(1) == ENTRY_EXISTING


def test_a_page_that_prints_no_discount_does_not_block_the_row():
    """The common case: most supplier pages print neither column."""
    item = _line(discount_primary=None)
    assert item.money_uncertain is True        # still worth saying out loud
    assert item.blockers == []
    assert item.entry_path == ENTRY_EXISTING


def test_a_page_that_prints_no_tax_does_not_block_the_row():
    item = _line(tax=None)
    assert item.blockers == []
    assert item.entry_path == ENTRY_EXISTING


def test_the_two_money_fields_are_not_fields_the_program_types():
    # the item, the quantity and the expiry are ours; the money cells are not
    assert EXISTING_BARCODE_FIELDS == ("code", "quantity", "expiry")
    item = _line()
    assert "discount_primary" not in item.typed_values
    assert "tax" not in item.typed_values


def test_an_unsettled_quantity_still_blocks_the_same_row():
    """The accepted row above, blocked by the gate that must stay."""
    item = _line(quantity=None, discount_primary=None)
    assert item.entry_path == ENTRY_BLOCKED
    assert "quantity_uncertain" in item.blockers


def test_an_unsure_match_still_blocks_the_same_row():
    item = _line(discount_primary=None)
    item.match = MatchResult(item_id=1, code="90001", name="PARACETAMOL 500MG",
                             band="medium", score=0.6)
    assert item.entry_path == ENTRY_BLOCKED
    assert "match_not_explicit" in item.blockers


def test_a_printed_discount_that_disagrees_with_the_screen_stops_the_row():
    typed, problems = plan_cells({"discount_primary": 25.0},
                                 {"discount_primary": 20.0})
    assert typed == {}
    assert problems and problems[0]["field"] == "discount_primary"
    assert "الخصم" in problems[0]["message_ar"]


def test_a_printed_discount_with_an_empty_cell_stops_the_row():
    typed, problems = plan_money_cells({"discount_primary": 25.0}, {})
    assert typed == {}
    assert problems and problems[0]["field"] == "discount_primary"


def test_a_printed_discount_that_matches_the_screen_passes_quietly():
    typed, problems = plan_cells({"discount_primary": 25.0},
                                 {"discount_primary": 25.0})
    assert typed == {}
    assert problems == []


def test_a_blank_paper_cell_is_not_a_problem_at_all():
    typed, problems = plan_money_cells({"discount_primary": None, "tax": None},
                                       {"discount_primary": 25.0, "tax": 3.45})
    assert typed == {}
    assert problems == []


def test_the_key_log_carries_the_expiry_and_no_money_or_save_key():
    """What the driver would actually send for a settled row, key by key."""
    from pharmafly_assistant.automation.dry_run import DryRunDriver

    item = _line(discount_primary=None, tax=None)
    driver = DryRunDriver()
    driver.enter_invoice({
        "invoice_no": "INV-1", "supplier": "SUPPLIER ONE",
        "items": [{
            "line": 1, "path": item.entry_path, "typed": item.typed_values,
            "code": item.match.code, "name": item.match.name,
            "line_cells": {"discount_primary": None, "tax": None, "bonus": None},
            "compared_fields": sorted(item.typed_values) + ["code", "qty", "total"],
        }],
    })
    typed = [s["step"] for s in driver.log if s["step"].startswith("type_")]
    assert typed == ["type_code:1", "type_quantity:1", "type_expiry:1"]
    kept = [s["step"] for s in driver.log if s["step"].startswith("keep_")]
    assert kept == ["keep_discount_primary:1", "keep_tax:1", "keep_bonus:1"]
    every = " ".join(s["step"] for s in driver.log).lower()
    assert "save" not in every and "finish" not in every


def test_a_confirmed_candidate_carries_its_catalogue_code_into_the_plan():
    """The code the review confirms is the code the plan and the adapter see.

    The code has to be checked where it is carried: the plan item, the payload
    the adapter receives, and the value the driver would actually type.
    """
    from pharmafly_assistant.automation.base import invoice_to_payload
    from pharmafly_assistant.automation.dry_run import DryRunDriver

    item = _line(discount_primary=None, tax=None)
    item.match = MatchResult(item_id=1, code="90001", name="PARACETAMOL 500MG",
                             band="medium", score=0.6)
    session = _session(item)
    session.choose_item(1, item_id=1, code="90001",
                        name="SYNTHETIC PARACETAMOL 500MG",
                        barcode="6221009000013")
    assert item.entry_path == ENTRY_EXISTING
    assert item.match.code == "90001"
    assert item.match.barcode_to_type == "6221009000013"

    payload = invoice_to_payload(_invoice(item))
    plan_item = payload["items"][0]
    assert plan_item["code"] == "90001"
    assert plan_item["barcode_to_type"] == "6221009000013"
    assert plan_item["typed"]["code"] == "90001"
    assert "barcode" not in plan_item["typed"]
    assert plan_item["typed"]["expiry"] == "07/2028"

    driver = DryRunDriver()
    driver.enter_invoice(payload)
    entered = [s for s in driver.log if s["step"].startswith("enter_item")][0]
    assert entered["code"] == "90001"
    typed = [s for s in driver.log if s["step"].startswith("type_")]
    assert [s["step"] for s in typed] == ["type_code:1", "type_quantity:1",
                                          "type_expiry:1"]
    assert typed[0]["value"] == "90001"        # the confirmed catalogue code
    assert typed[0]["value"] != item.match.barcode_to_type
