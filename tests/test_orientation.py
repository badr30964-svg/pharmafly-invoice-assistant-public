"""Orientation is chosen by scoring all four rotations, not by OSD alone.

Regression: a sideways phone photo of an Ibn Sina statement came back as 180
from the OSD probe, so the page stayed rotated and the whole item table was
lost. The score now decides and OSD only breaks a tie.
"""
import numpy as np
import pytest

from pharmafly_assistant.imaging import preprocess as prep


def _tesseract_ready() -> bool:
    try:
        import pytesseract
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


def test_the_rotation_with_the_most_text_wins(monkeypatch):
    img = np.arange(0, 24, dtype=np.uint8).reshape(4, 6)
    scores = {prep.rotate(img, 0).tobytes(): 5,
              prep.rotate(img, 90).tobytes(): 41,
              prep.rotate(img, 180).tobytes(): 12,
              prep.rotate(img, 270).tobytes(): 7}
    monkeypatch.setattr(prep, "orientation_score",
                        lambda a, **kw: scores[a.tobytes()])
    monkeypatch.setattr(prep, "_osd_orientation", lambda a: 180)
    assert prep.detect_orientation(img) == 90


def test_a_tie_falls_back_to_osd(monkeypatch):
    img = np.arange(0, 24, dtype=np.uint8).reshape(4, 6)
    monkeypatch.setattr(prep, "orientation_score", lambda a, **kw: 9)
    monkeypatch.setattr(prep, "_osd_orientation", lambda a: 180)
    assert prep.detect_orientation(img) == 180


def test_a_page_with_no_readable_text_uses_osd(monkeypatch):
    img = np.zeros((10, 10), np.uint8)
    monkeypatch.setattr(prep, "orientation_score", lambda a, **kw: 0)
    monkeypatch.setattr(prep, "_osd_orientation", lambda a: 90)
    assert prep.detect_orientation(img) == 90


def test_osd_is_ignored_when_the_text_score_is_decisive(monkeypatch):
    img = np.arange(0, 24, dtype=np.uint8).reshape(4, 6)
    scores = {prep.rotate(img, 0).tobytes(): 4,
              prep.rotate(img, 90).tobytes(): 0,
              prep.rotate(img, 180).tobytes(): 0,
              prep.rotate(img, 270).tobytes(): 60}
    monkeypatch.setattr(prep, "orientation_score",
                        lambda a, **kw: scores[a.tobytes()])
    monkeypatch.setattr(prep, "_osd_orientation", lambda a: 180)
    assert prep.detect_orientation(img) == 270


@pytest.mark.skipif(not _tesseract_ready(), reason="tesseract not installed")
def test_a_sideways_capture_is_turned_upright():
    import cv2
    canvas = np.full((420, 900), 255, np.uint8)
    cv2.putText(canvas, "SUPPLIER PHARMA STATEMENT 2026", (30, 130),
                cv2.FONT_HERSHEY_SIMPLEX, 1.6, 0, 4, cv2.LINE_AA)
    cv2.putText(canvas, "SACROFER 5 ML S AMP 25 275", (30, 270),
                cv2.FONT_HERSHEY_SIMPLEX, 1.6, 0, 4, cv2.LINE_AA)
    sideways = prep.rotate(canvas, 90)
    assert prep.detect_orientation(sideways, lang="eng") == 270
