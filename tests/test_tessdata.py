from pathlib import Path
from shutil import which

import pytest

from pharmafly_assistant.ocr import tessdata


def test_bundled_arabic_and_english_data_is_present():
    assert tessdata.missing() == []


@pytest.mark.skipif(not which("tesseract"), reason="native Tesseract tested in the packaging job")
def test_native_tesseract_loads_bundled_language_data():
    assert tessdata.check() is None


def test_a_directory_without_arabic_refuses_in_arabic(tmp_path: Path):
    (tmp_path / "eng.traineddata").write_bytes(b"x")
    assert tessdata.missing(tmp_path) == ["ara"]
    refusal = tessdata.check(tmp_path)
    assert refusal and "العربية" in refusal


def test_nonempty_but_corrupt_language_data_refuses(tmp_path):
    for language in tessdata.REQUIRED:
        (tmp_path / f"{language}.traineddata").write_bytes(b"invalid traineddata")
    assert not tessdata.missing(tmp_path)
    assert tessdata.check(tmp_path)
