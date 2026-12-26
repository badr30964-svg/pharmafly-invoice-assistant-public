"""The Pharma Fly driver is tested against a fake app: no Windows needed."""
import pytest

from pharmafly_assistant.automation.dry_run import DryRunDriver
from pharmafly_assistant.automation.base import EntryAborted


def sample_invoice():
    return {
        "supplier": "Ibn Sina",
        "invoice_no": "0020/2011",
        "invoice_date": "2026-11-18",
        "items": [
            {"code": "A1", "qty": 2, "price": 24.0},
            {"code": "A2", "qty": 1, "price": 50.8},
        ],
    }


def test_dry_run_records_every_step_in_order():
    drv = DryRunDriver()
    drv.enter_invoice(sample_invoice())
    steps = [s["step"] for s in drv.log]
    assert steps[0] == "open_purchase_invoice"
    assert steps[-1] == "verify_rows"
    assert "set_supplier" in steps


def test_failure_stops_instead_of_continuing():
    drv = DryRunDriver(fail_at="enter_item:2")
    with pytest.raises(EntryAborted):
        drv.enter_invoice(sample_invoice())
    # the first item went in, the second did not, nothing after it ran
    assert any(s["step"] == "enter_item:1" for s in drv.log)
    assert not any(s["step"] == "verify_rows" for s in drv.log)


def test_resume_starts_from_the_recorded_step():
    drv = DryRunDriver(fail_at="enter_item:2")
    with pytest.raises(EntryAborted):
        drv.enter_invoice(sample_invoice())
    done = drv.completed_steps()
    assert done[:5] == ["open_purchase_invoice", "set_supplier", "set_invoice_no",
                        "set_invoice_date", "enter_item:1"]
    assert "enter_item:2" not in done
    assert not any(s.startswith("verify_rows") for s in done)


def test_existing_item_types_the_code_then_the_quantity():
    payload = {"supplier": "Ibn Sina", "invoice_no": "1", "invoice_date": "",
               "items": [{"path": "existing_item", "mode": "code", "code": "A1",
                          "name": "FLAGYL 500MG 20 TAB",
                          "barcode_to_type": "6221001000019",
                          "typed": {"code": "A1", "quantity": 2},
                          "computed_by_pharmafly": ["unit_price", "line_total"]}]}
    drv = DryRunDriver()
    drv.enter_invoice(payload)
    steps = [s["step"] for s in drv.log]
    assert steps.index("type_code:1") < steps.index("type_quantity:1")
    assert "pharmafly_resolves_item:1" in steps
    assert not any(s.startswith("type_unit_price") for s in steps)
    assert not any(s.startswith("type_name") for s in steps)
    assert "skip_computed:1" in steps


def test_existing_item_never_types_the_name():
    payload = {"supplier": "Ibn Sina", "invoice_no": "1", "invoice_date": "",
               "items": [{"path": "existing_item", "mode": "code", "code": "A9",
                          "typed": {"code": "A9", "quantity": 5},
                          "computed_by_pharmafly": ["unit_price"]}]}
    drv = DryRunDriver()
    drv.enter_invoice(payload)
    steps = [s["step"] for s in drv.log]
    assert "type_code:1" in steps and "type_quantity:1" in steps
    assert "type_name:1" not in steps
    assert not any(s.startswith("type_barcode") for s in steps)
    assert "pharmafly_resolves_item:1" in steps


def test_new_item_types_price_and_barcode():
    payload = {"supplier": "Ibn Sina", "invoice_no": "1", "invoice_date": "",
               "items": [{"path": "new_item", "name": "NEW ITEM 10 TAB",
                          "typed": {"name": "NEW ITEM 10 TAB", "unit_price": 12.5,
                                    "barcode": "6221001000019"},
                          "missing_required": []}]}
    drv = DryRunDriver()
    drv.enter_invoice(payload)
    steps = [s["step"] for s in drv.log]
    assert "type_unit_price:1" in steps and "type_barcode:1" in steps
    assert "confirm_new_item:1" in steps
    assert not any(s.startswith("skip_computed") for s in steps)
