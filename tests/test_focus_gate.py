"""A legitimate Enter is still a keystroke, so focus has to be proven first.

His release criterion of 17 December 2026: Enter can land on a default button or
open a modal if focus moved, so the no-save gate has to hold even when the key
itself is one we meant to send. The run must emit nothing, stop, report the last
row it had verified, and be unable to resume or save afterwards.
"""
import pytest

from pharmafly_assistant.automation.base import FocusLost
from pharmafly_assistant.automation.dry_run import DryRunDriver


def payload(lines=2):
    return {
        "supplier": "2199",
        "invoice_no": "15112",
        "invoice_date": "13/12/2026",
        "items": [
            {"path": "existing_item", "code": "63511", "line": i + 1,
             "typed": {"code": "63511", "quantity": 2, "expiry": "07/2028"}}
            for i in range(lines)
        ],
    }


def test_a_normal_run_sends_one_enter_per_line():
    driver = DryRunDriver()
    driver.enter_invoice(payload())
    assert driver.keys_sent == ["enter:1", "enter:2"]


def test_a_focus_loss_before_the_second_enter_sends_no_second_key():
    driver = DryRunDriver(lose_focus_before=("press_enter", 2))
    with pytest.raises(FocusLost) as err:
        driver.enter_invoice(payload())
    # the first line completed, the second Enter never happened
    assert driver.keys_sent == ["enter:1"]
    assert err.value.last_verified_row == 1
    assert "press_enter:1" in driver.completed_steps()
    assert "press_enter:2" not in driver.completed_steps()


def test_the_run_reports_the_last_verified_row():
    driver = DryRunDriver(lose_focus_before=("press_enter", 2))
    with pytest.raises(FocusLost) as err:
        driver.enter_invoice(payload())
    assert err.value.screen_state["last_verified_row"] == 1


def test_the_run_cannot_resume_or_save_after_the_loss():
    driver = DryRunDriver(lose_focus_before=("press_enter", 2))
    with pytest.raises(FocusLost) as err:
        driver.enter_invoice(payload())
    assert err.value.resumable is False
    assert err.value.saved is False
    assert driver.resumable is False
    assert driver.saved is False


def test_a_loss_before_the_first_enter_sends_nothing_at_all():
    driver = DryRunDriver(lose_focus_before=("press_enter", 1))
    with pytest.raises(FocusLost) as err:
        driver.enter_invoice(payload())
    assert driver.keys_sent == []
    assert err.value.last_verified_row == 0


def test_the_driver_still_saves_nothing_when_it_does_not_fail():
    driver = DryRunDriver()
    driver.enter_invoice(payload())
    assert driver.saved is False
