"""Loading his photos on Windows: Arabic folder names, and phone rotation.

Both were invisible in the sandbox and fatal on his laptop: cv2.imread takes the
path through the ANSI API, so a folder named in Arabic came back as None, and a
phone photo stores its pixels sideways with the rotation only in EXIF.
"""
from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from pharmafly_assistant.imaging.preprocess import load_pages


def _jpeg(path, size=(120, 60), colour=(255, 255, 255)):
    Image.new("RGB", size, colour).save(path, format="JPEG", quality=90)
    return path


def test_a_photo_inside_a_folder_with_an_arabic_name_loads(tmp_path):
    folder = tmp_path / "صور واتساب" / "أحمد"
    folder.mkdir(parents=True)
    path = _jpeg(folder / "فاتورة ١.jpg")
    pages = load_pages(path)
    assert len(pages) == 1
    assert pages[0].shape[0] == 60 and pages[0].shape[1] == 120


def test_a_portrait_phone_photo_is_turned_upright(tmp_path):
    stored = _jpeg(tmp_path / "phone.jpg", size=(120, 60))
    with Image.open(stored) as im:
        exif = im.getexif()
        exif[0x0112] = 6
        im.save(stored, format="JPEG", quality=90, exif=exif)
    page = load_pages(stored)[0]
    assert page.shape[0] == 120 and page.shape[1] == 60   # portrait now


def test_an_unreadable_file_says_which_file(tmp_path):
    bad = tmp_path / "not-a-photo.jpg"
    bad.write_bytes(b"this is not an image")
    with pytest.raises(ValueError) as err:
        load_pages(bad)
    assert "not-a-photo.jpg" in str(err.value)


def test_the_bytes_are_bgr_not_rgb(tmp_path):
    path = tmp_path / "red.jpg"
    Image.new("RGB", (20, 20), (255, 0, 0)).save(path, format="JPEG", quality=95)
    page = load_pages(path)[0]
    assert int(page[..., 2].mean()) > 200 and int(page[..., 0].mean()) < 60
