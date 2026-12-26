"""Batch entry: every settled row in one pass, then the invoice is read back.

The operator asked for the whole invoice to be typed and reviewed afterwards in
Pharma Fly's own grid instead of approving row by row. These tests cover what
replaced that gate: blocked rows are left blank, the discount and tax cells are
read-only, the first row that disagrees with the paper stops the pass, an
invoice is never written twice, and nothing is ever saved.
"""
from datetime import date

import pytest

from pharmafly_assistant.automation.base import invoice_to_payload
from pharmafly_assistant.automation.batch import build_batch_payload, run_batch
from pharmafly_assistant.automation.dry_run import DryRunDriver
from pharmafly_assistant.entry_paths import ENTRY_BLOCKED, ENTRY_EXISTING
from pharmafly_assistant.models import (ExtractedField, Invoice, InvoiceItem,
                                        MatchResult)
from pharmafly_assistant.validation.reconcile import (VERDICT_MISMATCH,
                                                      VERDICT_MISSING,
                                                      VERDICT_UNREADABLE,
                                                      reconcile)


# fixtures: built by hand, so nothing here depends on any real invoice
def line(no, *, name="ITEM ONE", code="A1", qty=2.0, price=50.0, disc=25.0,
         tax=0.0, extra=0.0, bonus=None, total=None, band="high",
         barcode="6221001000019", expiry="11/2027"):
    return InvoiceItem(
        line_no=no, raw_name=name, quantity=qty, unit_price=price, expiry=expiry,
        discount_primary=disc, discount_extra=extra, tax=tax, bonus=bonus,
        line_total=total if total is not None else round(qty * price, 2),
        match=(MatchResult(item_id=no, code=code, name=name, band=band,
                           score=0.95, barcode_to_type=barcode)
               if band else None))


def invoice(items, no="INV-1", supplier="SUPPLIER ONE"):
    inv = Invoice()
    inv.invoice_no = ExtractedField(value=no, confidence=0.9)
    inv.invoice_date = ExtractedField(value="2026-12-01", confidence=0.9)
    inv.supplier_name = ExtractedField(value=supplier, confidence=0.9)
    inv.items = items
    return inv


def plan_of(items, **kw):
    return invoice_to_payload(invoice(items, **kw))


def prefilled(items):
    """What Pharma Fly already shows in the two money cells."""
    first = items[0]
    return {"discount_primary": first.discount_primary,
            "tax": first.tax}


def steps(driver):
    return [s["step"] for s in driver.log]


def test_every_settled_row_is_typed_in_one_pass(tmp_path):
    items = [line(1, total=100.0), line(2, qty=4.0, total=200.0),
             line(3, qty=1.0, total=50.0)]
    driver = DryRunDriver(prefilled_money=prefilled(items))
    run = run_batch(plan_of(items), driver, ledger_path=tmp_path / "ledger.json")

    assert run.started and not run.error
    assert run.typed_lines == [1, 2, 3]
    assert run.ok and run.report.ok
    # nothing waited for a click between rows
    assert "enter_item:1" in steps(driver) and "enter_item:3" in steps(driver)


def test_a_blocked_row_is_left_blank_and_listed(tmp_path):
    items = [line(1, total=100.0), line(2, band="medium", total=200.0),
             line(3, total=50.0)]
    driver = DryRunDriver(prefilled_money=prefilled(items))
    run = run_batch(plan_of(items), driver, ledger_path=tmp_path / "ledger.json")

    assert [s["line"] for s in run.skipped] == [2]
    assert run.typed_lines == [1, 3]
    # the driver is numbered by payload position, so count instead of naming
    assert sum(1 for s in steps(driver) if s.startswith("enter_item")) == 2
    verdicts = {r.line: r.verdict for r in run.report.rows}
    assert 2 not in verdicts          # it was never written, so never checked


def test_nothing_is_saved_or_finished(tmp_path):
    items = [line(1, total=100.0)]
    driver = DryRunDriver(prefilled_money=prefilled(items))
    run_batch(plan_of(items), driver, ledger_path=tmp_path / "ledger.json")
    assert not any("finish" in s or "save" in s for s in steps(driver))


# the two money cells are read-only
def test_the_discount_is_kept_never_typed(tmp_path):
    items = [line(1, disc=25.0, total=100.0)]
    driver = DryRunDriver(prefilled_money={"discount_primary": 25.0, "tax": 0.0})
    run = run_batch(plan_of(items), driver, ledger_path=tmp_path / "ledger.json")

    assert run.ok
    assert "keep_discount_primary:1" in steps(driver)
    assert not any(s.startswith("type_discount_primary") for s in steps(driver))


def test_a_discount_that_disagrees_with_the_paper_stops_the_row(tmp_path):
    items = [line(1, disc=25.0, total=100.0), line(2, total=100.0)]
    driver = DryRunDriver(prefilled_money={"discount_primary": 20.0, "tax": 0.0})
    run = run_batch(plan_of(items), driver, ledger_path=tmp_path / "ledger.json")

    assert run.halted_at == 1
    assert "الخصم" in run.error
    assert run.typed_lines == []
    assert not any(s.startswith("type_discount") for s in steps(driver))


def test_an_empty_money_cell_stops_the_row_instead_of_being_filled(tmp_path):
    items = [line(1, disc=25.0, total=100.0)]
    driver = DryRunDriver(prefilled_money={})     # both cells empty on screen
    run = run_batch(plan_of(items), driver, ledger_path=tmp_path / "ledger.json")

    assert run.halted_at == 1
    assert not any(s.startswith("type_") and "discount" in s for s in steps(driver))
    assert not any(s.startswith("type_") and "tax" in s for s in steps(driver))


# stop at the first mismatch, and never write the same invoice twice
def test_the_first_mismatch_stops_the_pass(tmp_path):
    items = [line(1, total=100.0), line(2, total=200.0), line(3, total=50.0)]
    driver = DryRunDriver(prefilled_money=prefilled(items),
                          mangle={2: {"qty": 99}})
    run = run_batch(plan_of(items), driver, ledger_path=tmp_path / "ledger.json")

    assert run.halted_at == 2
    assert run.typed_lines == [1]
    assert "enter_item:3" not in steps(driver)     # nothing after the bad row
    assert run.report.mismatched_lines == [2]


def test_an_invoice_that_already_has_rows_is_never_written_into(tmp_path):
    items = [line(1, total=100.0)]
    driver = DryRunDriver(existing_rows=2, prefilled_money=prefilled(items))
    run = run_batch(plan_of(items), driver, ledger_path=tmp_path / "ledger.json")

    assert run.refused.startswith("invoice_not_empty")
    assert not any(s.startswith("enter_item") for s in steps(driver))


def test_the_same_invoice_is_refused_a_second_time(tmp_path):
    items = [line(1, total=100.0)]
    ledger = tmp_path / "ledger.json"
    first = DryRunDriver(prefilled_money=prefilled(items))
    assert run_batch(plan_of(items), first, ledger_path=ledger).ok

    second = DryRunDriver(prefilled_money=prefilled(items))
    run = run_batch(plan_of(items), second, ledger_path=ledger)
    assert run.refused == "already_written"
    assert second.log == []


def test_a_plan_with_nothing_settled_is_refused(tmp_path):
    items = [line(1, band="medium"), line(2, band=None)]
    driver = DryRunDriver()
    run = run_batch(plan_of(items), driver, ledger_path=tmp_path / "ledger.json")
    assert run.refused == "no_settled_rows"
    assert driver.log == []


# reconcile itself: invoice level, and unreadable is not a pass
def _plan(rows):
    return {"items": rows}


def _row(**kw):
    base = {"row": 1, "code": "A1", "qty": 1, "discount_primary": 0.0,
            "discount_extra": 0.0, "tax": 0.0, "total": 10.0}
    base.update(kw)
    return base


def test_totals_that_do_not_add_up_are_flagged():
    plan = _plan([{"line": 1, "code": "A1", "qty": 1, "discount_primary": 0.0,
                   "tax": 0.0, "total": 10.0}])
    readback = {"rows": [_row()],
                "totals": {"base_total": 10.0, "grand_total": 12.0, "tax": 0.0}}
    report = reconcile(plan, readback)
    assert not report.ok
    assert any(p.field == "grand_total" for p in report.invoice.problems)


def test_a_non_zero_invoice_discount_is_flagged():
    plan = _plan([{"line": 1, "code": "A1", "qty": 1, "discount_primary": 0.0,
                   "tax": 0.0, "total": 10.0}])
    readback = {"rows": [_row()],
                "totals": {"base_total": 10.0, "grand_total": 10.0, "tax": 0.0,
                           "discount_extra": 1.0}}
    report = reconcile(plan, readback)
    assert not report.ok
    assert any(p.field == "discount_extra" for p in report.invoice.problems)


def test_an_unreadable_cell_is_never_a_pass():
    plan = _plan([{"line": 1, "code": "A1", "qty": 1, "discount_primary": 0.0,
                   "tax": 0.153, "total": 10.0}])
    readback = {"rows": [_row(tax=None)],
                "totals": {"base_total": 10.0, "grand_total": 10.0, "tax": 0.0}}
    report = reconcile(plan, readback)
    assert report.rows[0].verdict == VERDICT_UNREADABLE
    assert not report.ok


def test_a_row_that_was_never_written_is_reported_missing():
    plan = _plan([{"line": 1, "code": "A1", "qty": 1, "discount_primary": 0.0,
                   "tax": 0.0, "total": 10.0},
                  {"line": 2, "code": "A2", "qty": 1, "discount_primary": 0.0,
                   "tax": 0.0, "total": 10.0}])
    readback = {"rows": [_row()],
                "totals": {"base_total": 10.0, "grand_total": 10.0, "tax": 0.0}}
    report = reconcile(plan, readback)
    assert report.rows[1].verdict == VERDICT_MISSING


def test_a_printed_bonus_is_typed_into_an_empty_cell(tmp_path):
    items = [line(1, bonus=5.0, total=100.0)]
    driver = DryRunDriver(prefilled_money={"discount_primary": 25.0, "tax": 0.0,
                                          "bonus": None})
    run = run_batch(plan_of(items), driver, ledger_path=tmp_path / "ledger.json")
    assert "type_bonus:1" in steps(driver)
    assert run.ok
    assert run.report.rows[0].shown["bonus"] == 5.0


# no overfitting: other invoices are not these invoices
def test_another_supplier_and_another_row_count_work(tmp_path):
    items = [line(i, name=f"ITEM {i}", code=f"9{i:04d}", qty=float(i),
                  total=float(i * 10))
             for i in range(1, 8)]
    driver = DryRunDriver(prefilled_money=prefilled(items))
    run = run_batch(plan_of(items, no="ANY/2027", supplier="OTHER SUPPLIER"),
                    driver, ledger_path=tmp_path / "ledger.json")
    assert run.ok
    assert run.typed_lines == list(range(1, 8))


def test_a_row_without_a_barcode_still_types_the_code(tmp_path):
    """The code cell takes the catalogue code; a barcode is not required."""
    items = [line(1, barcode="", total=100.0)]
    driver = DryRunDriver(prefilled_money=prefilled(items))
    run = run_batch(plan_of(items), driver, ledger_path=tmp_path / "ledger.json")
    assert run.ok
    assert "type_code:1" in steps(driver)
    assert not any(s.startswith("type_name") for s in steps(driver))


def test_a_row_the_paper_prints_no_discount_for_is_still_typed(tmp_path):
    """The item card supplies the discount, so a blank paper cell is normal."""
    items = [line(1, disc=None, total=100.0), line(2, total=100.0)]
    driver = DryRunDriver(prefilled_money={"discount_primary": 25.0, "tax": 0.0})
    run = run_batch(plan_of(items), driver, ledger_path=tmp_path / "ledger.json")
    assert run.skipped == []
    assert run.typed_lines == [1, 2]
    assert "type_discount_primary:1" not in steps(driver)
