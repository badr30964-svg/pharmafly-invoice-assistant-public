"""End-to-end test with a fake OCR engine: proves the wiring, not OCR quality."""
import json

import pytest

from pharmafly_assistant.catalog.store import CatalogItem, CatalogStore
from pharmafly_assistant.config import load_settings
from pharmafly_assistant.ports.ocr import OcrResult, OcrToken
from pharmafly_assistant import bootstrap


class FakeEngine:
    name = "fake"

    def __init__(self, tokens):
        self.tokens = tokens

    def recognize(self, image):
        return OcrResult(tokens=self.tokens, text=" ".join(t.text for t in self.tokens),
                         engine=self.name)

    def recognize_region(self, image, bbox, numeric=False):
        return OcrResult(engine=self.name)


def tok(text, x, y, w=90, h=24, conf=0.95):
    return OcrToken(text=text, confidence=conf, bbox=(x, y, x + w, y + h))


@pytest.fixture()
def fake_invoice(tmp_path, monkeypatch):
    # a tiny synthetic table: 3 columns (name, qty, price) and one data row
    tokens = [
        tok("اسم الصنف", 700, 100), tok("الكمية", 400, 100), tok("سعر الشراء", 200, 100),
        tok("FLAGYL 500MG 20 TAB", 600, 160, w=260),
        tok("2", 400, 160, w=30), tok("24", 200, 160, w=30),
    ]
    monkeypatch.setattr(bootstrap, "get_engine",
                        lambda settings, name=None: FakeEngine(tokens))
    settings = load_settings()
    settings.paths.data_root = str(tmp_path / "runtime")
    settings.ensure_dirs()
    cat = tmp_path / "catalog.sqlite3"
    with CatalogStore(cat) as store:
        store.upsert_item(CatalogItem(code="A1", name_en="FLAGYL 500MG 20 TAB",
                                      strength="500mg", form="tablet", pack_size=20))
    img = tmp_path / "invoice.png"
    from PIL import Image
    Image.new("RGB", (1200, 800), "white").save(img)
    return settings, img, cat


def test_pipeline_writes_a_review_job(fake_invoice):
    settings, img, cat = fake_invoice
    res = bootstrap.process_file(img, settings, catalog_path=cat, orientation=0)
    assert res.review_json and json.load(open(res.review_json, encoding="utf-8"))
    assert res.invoice.items, "expected at least one parsed item"
    first = res.invoice.items[0]
    assert "FLAGYL" in first.raw_name
    assert first.quantity == 2
    assert first.match is not None and first.match.band in ("high", "medium")


def test_duplicate_photo_is_flagged(tmp_path):
    from pharmafly_assistant.intake.watcher import FolderIntake
    inbox = tmp_path / "Inbox"
    inbox.mkdir()
    (inbox / "a.jpg").write_bytes(b"same-bytes")
    intake = FolderIntake(inbox, tmp_path / "Processing", tmp_path / "jobs.db")
    first = intake.scan()
    assert first and first[0].duplicate_of is None
    intake.claim(first[0])
    (inbox / "b.jpg").write_bytes(b"same-bytes")
    second = intake.scan()
    assert second[0].duplicate_of is not None


def test_a_slow_page_is_reported(fake_invoice):
    """On the Windows 7 machine the page time is the signal to change plan."""
    settings, img, cat = fake_invoice
    settings.ocr.slow_page_seconds = -1       # every page counts as slow
    res = bootstrap.process_file(img, settings, catalog_path=cat, orientation=0)
    assert any(w.startswith("slow_page:") for w in res.warnings)


def test_a_page_with_no_readable_text_is_refused_not_guessed(fake_invoice):
    from pharmafly_assistant.imaging.preprocess import OrientationUncertain
    settings, img, cat = fake_invoice
    with pytest.raises(OrientationUncertain):
        bootstrap.process_file(img, settings, catalog_path=cat)
