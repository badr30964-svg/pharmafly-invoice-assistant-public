"""The two entry paths Ahmed described, and barcodes on an existing item.

Existing item: he types only the name and the quantity; Pharma Fly fills the
price and the rest from the quantity and the price already set on the item.
New item: name, price and everything else, plus the barcode.
An item can hold more than one barcode; a second one joins the same item.
"""
from pathlib import Path

from pharmafly_assistant.automation.base import invoice_to_payload
from pharmafly_assistant.catalog.store import (CatalogItem, CatalogStore,
                                                apply_catalog_updates)
from pharmafly_assistant.config import MatchingSettings
from pharmafly_assistant.entry_paths import (
    ENTRY_BLOCKED, ENTRY_EXISTING, ENTRY_NEW, EXISTING_CODE_FIELDS, MODE_CODE,
    MODE_NAME)
from pharmafly_assistant.matching.matcher import ProductMatcher
from pharmafly_assistant.models import (ExtractedField, Invoice, InvoiceItem,
                                        MatchCandidate, MatchResult)
from pharmafly_assistant.review.viewmodel import ReviewSession
from pharmafly_assistant.validation.rules import validate_invoice
from pharmafly_assistant.config import ValidationSettings
from datetime import date

ITEMS = [
    CatalogItem(id=1, code="A1", name_en="FLAGYL 500MG 20 TAB", strength="500mg",
                form="tablet", pack_size=20, barcodes=["6221001000019"]),
    CatalogItem(id=2, code="A2", name_en="DEXAPHEN 120ML SYP", strength="120ml",
                form="syrup", pack_size=1, barcodes=["6221001000026"]),
]


def matcher():
    return ProductMatcher(ITEMS, MatchingSettings())


# the matcher decides which path runs

def test_confident_match_routes_to_the_existing_item_path():
    res = matcher().match("FLAGYL 500MG 20 TAB")
    assert res.band == "high"
    assert res.entry_path == ENTRY_EXISTING


def test_unmatched_line_is_blocked_not_entered_as_a_new_item():
    """An unsettled line is blocked; creating an item is a human decision."""
    res = matcher().match("SOMETHING NOT IN CATALOG XYZ")
    assert res.entry_path == ENTRY_BLOCKED
    assert res.band in ("none", "low")


def test_weak_match_is_blocked_but_offers_the_candidate():
    res = matcher().match("FLAGYL 500MG")
    assert res.entry_path == ENTRY_BLOCKED
    assert res.suggested_code or res.suggested_item_id


# what actually gets typed

def invoice_with(items):
    inv = Invoice()
    inv.invoice_no = ExtractedField(value="0020/2011", confidence=0.9)
    inv.invoice_date = ExtractedField(value="2026-11-18", confidence=0.9)
    inv.supplier_name = ExtractedField(value="Ibn Sina", confidence=0.9)
    inv.items = items
    return inv


def existing_item(**kw):
    base = dict(line_no=1, raw_name="FLAGYL 500MG 20 TAB", quantity=3,
                unit_price=24.0, expiry="11/2027",
                discount_primary=0.0, tax=0.0,
                match=MatchResult(item_id=1, code="A1",
                                  name="FLAGYL 500MG 20 TAB",
                                  band="high", score=0.97,
                                  barcode_to_type="6221001000019"))
    base.update(kw)
    return InvoiceItem(**base)


def test_a_code_without_a_barcode_reaches_the_driver_as_the_code():
    """The item has a code and no barcode: the code is what the driver types."""
    from pharmafly_assistant.automation.dry_run import DryRunDriver

    it = existing_item(expiry="11/2027",
                       match=MatchResult(item_id=9, code="A9", name="NO BARCODE ITEM",
                                         band="high", score=0.95))
    payload = invoice_to_payload(invoice_with([it]))
    assert payload["items"][0]["barcode_to_type"] == ""
    drv = DryRunDriver()
    drv.enter_invoice(payload)
    typed = [s for s in drv.log if s["step"].startswith("type_")]
    assert [s["step"] for s in typed] == ["type_code:1", "type_quantity:1",
                                          "type_expiry:1"]
    assert typed[0]["value"] == "A9"


def test_a_plan_line_without_a_code_is_refused_before_anything_is_typed():
    """A hand-built line with a name and no code stops the adapter."""
    import pytest as _pytest

    from pharmafly_assistant.automation.base import EntryAborted
    from pharmafly_assistant.automation.dry_run import DryRunDriver

    drv = DryRunDriver()
    with _pytest.raises(EntryAborted) as err:
        drv.enter_invoice({"supplier": "S", "invoice_no": "1", "invoice_date": "",
                           "items": [{"path": ENTRY_EXISTING, "line": 1,
                                      "name": "NO CODE ITEM",
                                      "typed": {"quantity": 2, "expiry": "11/2027"}}]})
    assert err.value.step == "refuse_code_missing:1"
    assert err.value.screen_state["blocker"] == "code_missing"
    assert drv.keys_sent == []
    assert not any(s["step"].startswith("type_") for s in drv.log)


def new_item(**kw):
    # a new item exists only because a human chose it; the helper models that
    # deliberate act, not a fallback
    base = dict(line_no=2, raw_name="NEW PRODUCT 10 TAB", quantity=1,
                unit_price=15.0, barcode="6221001000033", expiry="11/2027",
                discount_primary=0.0, tax=0.0,
                entry_path_override=ENTRY_NEW,
                match=MatchResult(band="none", score=0.0))
    base.update(kw)
    return InvoiceItem(**base)


def test_existing_item_payload_carries_the_code_and_quantity():
    payload = invoice_to_payload(invoice_with([existing_item()]))
    line = payload["items"][0]
    assert line["path"] == ENTRY_EXISTING
    assert line["mode"] == MODE_CODE
    assert {"code", "quantity"} <= set(line["typed"])
    assert line["typed"]["code"] == "A1"          # the catalogue code, not a barcode
    assert "barcode" not in line["typed"]
    assert "name" not in line["typed"]
    assert "unit_price" in line["computed_by_pharmafly"]
    assert payload["existing_items"] == 1


def test_existing_item_without_a_catalog_barcode_still_types_the_code():
    """The item has no barcode at all; the code still goes into the line."""
    it = existing_item(match=MatchResult(item_id=9, code="A9", name="NO BARCODE ITEM",
                                         band="high", score=0.95))
    assert it.entry_mode == MODE_CODE
    assert it.blockers == []
    payload = invoice_to_payload(invoice_with([it]))
    line = payload["items"][0]
    assert {"code", "quantity"} <= set(line["typed"])
    assert line["typed"]["code"] == "A9"
    assert "name" not in line["typed"]


def test_an_item_with_no_catalogue_code_is_blocked_not_typed():
    """A name is never typed in place of a code: the row stops instead."""
    it = existing_item(match=MatchResult(item_id=9, code="", name="NO CODE ITEM",
                                         band="high", score=0.95))
    assert it.entry_path == ENTRY_BLOCKED
    assert "code_missing" in it.blockers
    assert it.typed_values == {}
    rep = validate_invoice(invoice_with([it]), ValidationSettings(),
                           today=date(2026, 11, 18))
    assert not rep.can_enter
    blocked = [i for i in rep.blocking if i.code == "row_blocked"]
    assert blocked and "code_missing" in blocked[0].message_en
    assert "مش هكتب اسم بدل الكود" in blocked[0].message_ar


def test_new_item_payload_carries_price_and_barcode():
    payload = invoice_to_payload(invoice_with([new_item()]))
    line = payload["items"][0]
    assert line["path"] == ENTRY_NEW
    assert line["typed"]["unit_price"] == 15.0
    assert line["typed"]["barcode"] == "6221001000033"
    assert line["missing_required"] == []
    assert payload["new_items"] == 1


def test_new_item_without_barcode_is_reported_as_missing():
    payload = invoice_to_payload(invoice_with([new_item(barcode=None)]))
    assert payload["items"][0]["missing_required"] == ["barcode"]


def test_existing_item_typed_fields_are_code_quantity_expiry():
    assert tuple(existing_item().fields_to_type) == EXISTING_CODE_FIELDS
    assert existing_item().entry_mode == MODE_CODE


# barcodes on an existing item

def test_a_second_barcode_joins_the_same_item(tmp_path: Path):
    store = CatalogStore(tmp_path / "catalog.sqlite3")
    try:
        item_id = store.upsert_item(ITEMS[0])
        res = matcher().match("FLAGYL 500MG 20 TAB", barcode="6221001000095")
        assert res.band == "high"
        assert res.barcodes_to_attach == ["6221001000095"]
        assert store.add_barcode("6221001000095", item_id) == "added"
        assert set(store.barcodes_for(item_id)) == {"6221001000019",
                                                    "6221001000095"}
        assert store.count() == 1                      # no duplicate item
        assert store.find_by_barcode("6221001000095").id == item_id
        assert store.find_by_barcode("6221001000019").id == item_id
    finally:
        store.close()


def test_barcode_that_belongs_to_another_item_is_not_moved(tmp_path: Path):
    store = CatalogStore(tmp_path / "catalog.sqlite3")
    try:
        first = store.upsert_item(ITEMS[0])
        second = store.upsert_item(ITEMS[1])
        assert store.add_barcode("6221001000026", first) == "conflict:A2"
        assert store.barcodes_for(second) == ["6221001000026"]
    finally:
        store.close()


def test_a_barcode_known_on_another_item_decides_the_line():
    """The barcode is the strongest signal: it wins over the name."""
    res = matcher().match("FLAGYL 500MG 20 TAB", barcode="6221001000026")
    assert res.band == "high" and res.method == "barcode" and res.code == "A2"
    assert res.barcodes_to_attach == []


def test_apply_catalog_updates_from_an_approved_review(tmp_path: Path):
    store = CatalogStore(tmp_path / "catalog.sqlite3")
    try:
        item_id = store.upsert_item(ITEMS[0])
        result = apply_catalog_updates(store, [{"item_id": item_id,
                                                "barcodes": ["6221001000095"]}])
        assert result == {"6221001000095": "added"}
        assert store.count() == 1
    finally:
        store.close()


# the review window follows the same rules

def session_with(items):
    inv = invoice_with(items)
    rep = validate_invoice(inv, ValidationSettings(), today=date(2026, 12, 6))
    return ReviewSession(invoice=inv, report=rep)


def test_existing_item_shows_name_barcode_and_quantity_as_editable():
    s = session_with([existing_item()])
    # the two money cells are the item card's, so they are not editable here
    assert s.editable_fields(1) == ["raw_name", "code", "quantity", "expiry"]
    assert not s.is_editable(1, "unit_price")
    assert s.computed_fields(1)


def test_review_shows_the_matched_item_and_the_barcode_that_will_be_typed():
    s = session_with([existing_item()])
    info = s.matched_item(1)
    assert info["code"] == "A1"
    assert info["barcode"] == "6221001000019"


def test_new_item_asks_for_barcode_and_the_full_set():
    s = session_with([new_item(barcode=None)])
    fields = s.editable_fields(2)
    assert "unit_price" in fields and "barcode" in fields
    assert s.required_fields(2) == ["name", "unit_price", "barcode"]
    assert s.missing_required(2) == ["barcode"]


def test_a_human_can_switch_a_line_to_the_existing_item():
    s = session_with([new_item(match=MatchResult(band="low", score=0.7,
                                                 suggested_item_id=1,
                                                 suggested_code="A1",
                                                 suggested_name="FLAGYL 500MG 20 TAB"))])
    assert s.entry_path(2) == ENTRY_NEW
    assert s.use_suggested_item(2)
    assert s.entry_path(2) == ENTRY_EXISTING
    assert "quantity" in s.editable_fields(2)
    assert s.entry_mode(2) == MODE_CODE


def test_switching_to_new_item_is_recorded_in_the_audit_trail():
    s = session_with([existing_item()])
    s.set_entry_path(1, ENTRY_NEW, reason="صنف غير مطابق")
    assert s.entry_path(1) == ENTRY_NEW
    assert any(e["field"] == "entry_path" for e in s.edits)


def test_a_matched_row_is_not_settled_until_a_human_confirms_it():
    """The matcher alone never settles a row: he clicks it or it stays open."""
    s = session_with([existing_item()])
    assert s.entry_path(1) == ENTRY_EXISTING
    assert not s.is_accepted(1)
    assert s.unsettled_lines() == [1]
    assert not s.can_approve
    s.mark_accepted(1, "test")
    assert s.unsettled_lines() == []
    assert s.can_approve


def test_manual_catalog_search_reads_whatever_catalog_it_is_given():
    seen = {}

    def search(query, limit):
        seen["query"] = query
        return [{"item_id": 7, "code": "B7", "name": "HEXITOL",
                 "barcode": "6221001000071"}][:limit]

    s = session_with([existing_item()])
    s.catalog_search = search
    hits = s.search_catalog("hexi", 5)
    assert seen["query"] == "hexi"
    assert hits[0]["code"] == "B7"
    # one letter is not a search, and nothing is guessed from it
    assert s.search_catalog("h", 5) == []


def test_approval_carries_the_barcode_to_attach():
    it = existing_item()
    it.match.barcodes_to_attach = ["6221001000095"]
    s = session_with([it])
    s.mark_accepted(1, "test")
    payload = s.approve()
    assert payload["catalog_updates"] == [{"item_id": 1, "code": "A1",
                                           "barcodes": ["6221001000095"]}]


def test_rejecting_the_matched_item_blocks_the_row_again():
    """A wrong candidate must be cheap to reject, and rejecting it blocks."""
    s = session_with([existing_item()])
    s.mark_accepted(1, "test")
    assert s.can_approve
    assert s.reject_candidate(1)
    assert s.entry_path(1) == ENTRY_BLOCKED
    assert not s.is_accepted(1)
    assert not s.can_approve
    assert s.rejected_codes(1) == ["A1"]
    # the rejection is in the audit trail, and nothing was created
    assert any(e["field"] == "rejected_candidate" for e in s.edits)
    assert s.entry_path(1) != ENTRY_NEW


def test_rejecting_a_shortlist_candidate_shows_the_next_one():
    it = existing_item()
    it.match.band = "medium"
    it.match.item_id = 0
    it.match.code = ""
    it.match.suggested_item_id = 11
    it.match.suggested_code = "B11"
    it.match.suggested_name = "DEXAPHEN 120ML SYP"
    it.match.alternatives = [MatchCandidate(item_id=12, code="B12",
                                             name="DEXAPHEN 120ML SYP")]
    s = session_with([it])
    assert [c["code"] for c in s.alternatives(1)] == ["B11", "B12"]
    assert s.reject_candidate(1)
    assert [c["code"] for c in s.alternatives(1)] == ["B12"]
    # accepting now takes the next one, never the rejected one
    assert s.use_suggested_item(1)
    assert s.matched_item(1)["code"] == "B12"
