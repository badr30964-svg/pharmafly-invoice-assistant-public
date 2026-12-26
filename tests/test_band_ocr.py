"""Reading the table band on its own, and mapping it back onto the page."""
import numpy as np

from pharmafly_assistant.ports.ocr import OcrResult, OcrToken
from pharmafly_assistant.parsing import band_ocr


class EchoEngine:
    """Returns one fixed token in crop coordinates, like a real engine does."""

    name = "echo"

    def __init__(self):
        self.seen_shape = None

    def recognize(self, image):
        self.seen_shape = image.shape
        return OcrResult(tokens=[OcrToken("SACROFER", 0.9, (10, 20, 90, 40))],
                         text="SACROFER", engine=self.name)

    def recognize_region(self, image, bbox, numeric=False):
        return OcrResult(engine=self.name)


def test_band_tokens_land_back_inside_the_page():
    page = np.full((900, 1400), 255, np.uint8)
    box = (100, 300, 1300, 700)
    engine = EchoEngine()
    result = band_ocr.reread_band(page, engine, box, target_px=2400)
    assert result is not None and result.tokens
    tok = result.tokens[0]
    assert engine.seen_shape[0] > 400          # the crop was upscaled first
    assert 100 <= tok.cx <= 1300
    assert 300 <= tok.cy <= 700


def test_a_band_too_thin_to_read_is_skipped():
    page = np.full((900, 1400), 255, np.uint8)
    assert band_ocr.reread_band(page, EchoEngine(), (100, 300, 110, 305)) is None


def test_merge_replaces_only_what_the_band_covered():
    page = OcrResult(tokens=[OcrToken("header", 0.9, (10, 10, 60, 30)),
                             OcrToken("old", 0.9, (200, 400, 260, 420))],
                     text="header old", engine="t")
    band = OcrResult(tokens=[OcrToken("SACROFER", 0.9, (150, 350, 250, 370))],
                     text="SACROFER", engine="t")
    merged = band_ocr.merge_band_tokens(page, band, (100, 300, 1300, 700))
    texts = [t.text for t in merged.tokens]
    assert "header" in texts
    assert "old" not in texts
    assert "SACROFER" in texts
    assert merged.meta["band_reread"]["band_tokens"] == 1
