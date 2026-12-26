"""His instruction of 17 December 2026: nothing is saved until he reviews it.

The gate has to be unreachable, not merely unused, so it lives in three places:
the locator file may not name a save control at all, the driver exposes no way to
click one, and the review window says in one line that nothing is saved yet.
"""
from pathlib import Path

import pytest

from pharmafly_assistant.automation.locators import (FORBIDDEN_KEYS, REQUIRED_KEYS,
                                                     Locators, SaveControlNamed)
from pharmafly_assistant.automation.pywinauto_driver import PharmaFlyUiaDriver
from pharmafly_assistant.messages_ar import NOTHING_SAVED_YET_AR

ROOT = Path(__file__).resolve().parent.parent


def test_the_shipped_locator_template_names_no_save_control():
    data = Locators().data
    for key in data:
        low = str(key).lower()
        assert not any(word in low for word in FORBIDDEN_KEYS), key


def test_the_driver_does_not_require_a_save_control_to_start():
    for key in REQUIRED_KEYS:
        assert not any(word in key.lower() for word in FORBIDDEN_KEYS), key


@pytest.mark.parametrize("key", ["save_or_accept_button", "finish_button",
                                 "click_save", "post_invoice"])
def test_a_locator_file_that_names_a_save_control_is_refused(key):
    with pytest.raises(SaveControlNamed):
        Locators(data={key: {"class_name": "ThunderRT6CommandButton"}})


def test_the_driver_has_no_way_to_click_a_named_control():
    """Only typing, asserting and reading: no click, no invoke, no finish."""
    names = [n for n in dir(PharmaFlyUiaDriver) if not n.startswith("__")]
    for name in names:
        low = name.lower()
        assert "click" not in low, name
        assert "finish" not in low, name
        assert "save" not in low, name


def test_the_review_window_says_nothing_is_saved_yet():
    source = (ROOT / "src" / "pharmafly_assistant" / "review" / "app.py").read_text(
        encoding="utf-8")
    assert "NOTHING_SAVED_YET_AR" in source


def test_the_sentence_tells_him_the_save_is_his():
    assert "الحفظ قرارك" in NOTHING_SAVED_YET_AR
    assert "اتحفظت" in NOTHING_SAVED_YET_AR
