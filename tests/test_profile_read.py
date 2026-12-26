"""A supplier layout profile: matched by name, cut by column range, no guessing."""
from __future__ import annotations

import json
from pathlib import Path

from pharmafly_assistant.ports.ocr import OcrToken
from pharmafly_assistant.parsing import profile_read


def _tok(text, cx, cy, w=40, h=20):
    return OcrToken(text=text, confidence=0.9,
                    bbox=(int(cx - w // 2), int(cy - h // 2), int(cx + w // 2), int(cy + h // 2)),
                    line_id=0)


PROFILE = {
    "id": "test", "markers": ["testpharma"],
    "columns": [
        {"role": "name", "x0": 0.60, "x1": 0.85},
        {"role": "qty", "x0": 0.40, "x1": 0.60},
        {"role": "expiry", "x0": 0.20, "x1": 0.40},
    ],
}


def test_a_profile_is_matched_by_the_supplier_name_on_the_page():
    page = [_tok("testpharma", 500, 50)]
    assert profile_read.match(page, [PROFILE])["id"] == "test"
    assert profile_read.match([_tok("someone else", 500, 50)], [PROFILE]) is None


def test_rows_are_cut_by_column_range_and_the_footer_ends_the_body():
    page = [
        _tok("testpharma", 500, 40),                       # letterhead
        _tok("ASPIRIN 500MG", 700, 200), _tok("2", 500, 200), _tok("20290101", 300, 200),
        _tok("CREAM", 700, 240), _tok("1", 500, 240), _tok("20290501", 300, 240),
        _tok("30G", 700, 270),                                  # same item, second line
        _tok("اجمالي", 500, 320), _tok("120.00", 300, 320),   # footer: never a row
    ]
    layout, info = profile_read.read(page, PROFILE, 1000.0, 400.0)
    assert layout is not None
    # the footer line must never become a row
    texts = [" ".join(t.text for t in row.tokens) for row in layout.rows]
    assert not any("اجمالي" in text for text in texts)
    # the name column holds the printed names, in the name column
    names = [" ".join(t.text for t in row.tokens if t.cx > 600) for row in layout.rows]
    assert names[0].startswith("ASPIRIN")
    # the second item starts at its own expiry line; its wrapped line folds in
    assert any("CREAM" in name for name in names)
    assert any("30G" in name for name in names)


def test_a_row_with_no_name_is_not_an_item():
    page = [
        _tok("testpharma", 500, 40),
        _tok("ASPIRIN", 700, 200), _tok("2", 500, 200), _tok("20290101", 300, 200),
        _tok("-", 700, 240), _tok("0", 500, 240),
    ]
    layout, _info = profile_read.read(page, PROFILE, 1000.0, 400.0)
    assert layout is not None and len(layout.rows) == 1


def test_the_shipped_profiles_are_readable():
    # this public copy ships no supplier layout profiles; a checkout that drops
    # its own into data/profiles gets them checked here
    profiles = profile_read.load_profiles()
    if not profiles:
        import pytest
        pytest.skip("no layout profiles in this checkout")
    ids = {p["id"] for p in profiles}
    assert ids
    for p in profiles:
        roles = [c["role"] for c in p["columns"]]
        assert roles.count("name") == 1 and roles.count("qty") == 1
        for c in p["columns"]:
            assert 0.0 <= c["x0"] < c["x1"] <= 1.0
