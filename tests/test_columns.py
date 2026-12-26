"""Column proposals: rules, headings, and the projection, each on its own."""
from __future__ import annotations

import numpy as np

from pharmafly_assistant.ports.ocr import OcrToken
from pharmafly_assistant.parsing import columns


def _tok(text, cx, cy, width=40, height=18):
    return OcrToken(text=text, confidence=0.9,
                    bbox=(int(cx - width // 2), int(cy - height // 2),
                          int(cx + width // 2), int(cy + height // 2)),
                    line_id=0)


def _page_with_rules(width=600, height=400, xs=(150, 300, 450), ys=(60, 140, 220, 300)):
    gray = np.full((height, width), 255, dtype=np.uint8)
    for x in xs:
        gray[:, x:x + 2] = 0
    for y in ys:
        gray[y:y + 2, :] = 0
    return gray


def test_the_printed_rules_give_the_columns():
    gray = _page_with_rules()
    proposal = columns.rules_proposal(gray, 600.0)
    assert proposal.count >= 3
    assert proposal.confidence > 0.5
    assert proposal.source == "rules"


def test_a_blank_page_proposes_nothing():
    gray = np.full((300, 400), 255, dtype=np.uint8)
    assert columns.rules_proposal(gray, 400.0).count == 0


def test_the_projection_finds_the_stripes_when_there_are_no_rules():
    # three columns of words, no rules anywhere: the case of his Ibn Sina page
    tokens = []
    # real words of one column are a few pixels apart; the space between two
    # columns is many times that, which is what the threshold is built from
    for row in range(8):
        for col, cx in enumerate((80, 250, 420)):
            tokens.append(_tok(f"w{row}{col}", cx + (row % 3) * 2, 40 + row * 30))
    proposal = columns.projection_proposal(tokens, 500.0, 400.0)
    assert proposal.count >= 3
    assert proposal.confidence > 0.3


def test_a_coarse_model_is_scored_down_for_cutting_words():
    tokens = [_tok("word", 100, 50, width=80), _tok("word", 300, 50, width=80)]
    fine = columns.Proposal([0.0, 200.0, 400.0], "x", 0.9)
    coarse = columns.Proposal([0.0, 100.0, 400.0], "x", 0.9)   # cuts the first word
    assert columns._straddle(fine, tokens, 6.0) == 0.0
    assert columns._straddle(coarse, tokens, 6.0) > 0.0


def test_the_model_reports_what_it_used():
    gray = _page_with_rules()
    tokens = [_tok("word", 80, 100), _tok("word", 220, 100), _tok("word", 380, 100),
              _tok("1", 80, 140), _tok("2", 220, 140), _tok("3", 380, 140)]
    model = columns.build(gray, tokens, None, 600.0, 400.0)
    assert model.count >= 2
    assert model.sources
    assert 0.0 <= model.confidence <= 1.0
