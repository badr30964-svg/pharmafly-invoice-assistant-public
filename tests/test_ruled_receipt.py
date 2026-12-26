import cv2
import numpy as np
import pytest

from pharmafly_assistant.parsing import ruled_receipt as r
from pharmafly_assistant.ports.ocr import OcrToken


@pytest.mark.parametrize('reads, expected', [
    ([('2', .96)] * 4, 2),
    ([('1', .95), ('4', .97)], None),
    ([('2', .96)] * 2 + [('3', .96)] * 2, None),
    ([('2', .96)] * 2 + [('2', .65)], None),
    ([('2', .96), ('2 3', .96)], None),
    ([('0', .96)], None),
])
def test_both_physical_cells_must_yield_one_stable_integer(reads, expected):
    image = np.full((140, 140), 255, dtype=np.uint8)
    cv2.rectangle(image, (60, 46), (77, 94), 0, -1)
    answers = iter(reads)
    assert r._verified_count(lambda *_a, **_k: [next(answers)], image, image) == expected


def test_marks_outside_printed_glyph_band_do_not_supply_digits():
    image = np.full((140, 140), 255, dtype=np.uint8)
    cv2.rectangle(image, (12, 35), (26, 96), 0, -1)
    cv2.line(image, (30, 20), (110, 20), 0, 3)
    assert r._centred_digits(image) is None


def test_missing_printed_rules_do_not_invent_a_table():
    image = np.full((800, 700), 255, dtype=np.uint8)
    tokens = [OcrToken('اجمالي', .96, (250, 110, 290, 128)),
              OcrToken('كود', .96, (600, 110, 625, 128))]

    class Engine:
        def read_text(self, *args, **kwargs):
            pytest.fail('No OCR crop without horizontal and vertical rules')

    assert r.read(image, tokens, Engine(), numeric=False) is None


def test_fragmented_or_additional_digit_ink_stays_unconfirmed():
    image = np.full((140, 140), 255, dtype=np.uint8)
    cv2.rectangle(image, (66, 43), (76, 60), 0, -1)
    cv2.rectangle(image, (66, 72), (76, 95), 0, -1)
    assert r._centred_digits(image) is None
    cv2.rectangle(image, (66, 43), (76, 95), 0, -1)
    assert r._centred_digits(image) is not None
    cv2.rectangle(image, (93, 45), (107, 95), 0, -1)
    assert r._centred_digits(image) is None


def test_wide_layout_uses_observed_tracks_not_a_missing_seed(monkeypatch):
    edge = np.zeros((1000, 900), dtype=np.uint8)
    xs = np.arange(100, 800, 60)
    seed = 3
    candidates = [[140+x//70, 210+x//70, 280+x//70] for x in xs]
    candidates[seed].pop(1)
    monkeypatch.setattr(r, '_alternate_candidates', lambda *_args: candidates)
    tracks = r._alternate_paths(edge, xs, seed, 120, 90)
    assert len(tracks) == 3
    assert tracks[1][seed] == pytest.approx(214, abs=1)
    candidates[0] = [10]
    assert len(r._alternate_paths(edge, xs, seed, 120, 90)) == 3
