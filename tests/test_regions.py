"""The table band is found from ink, not from a supplier template."""
import numpy as np

from pharmafly_assistant.imaging import regions


def _page() -> np.ndarray:
    page = np.full((1400, 1000), 255, np.uint8)
    for i in range(4):                      # a short letterhead block
        page[100 + i * 34:112 + i * 34, 200:600] = 0
    for i in range(12):                     # the item table: wide and dense
        page[420 + i * 26:434 + i * 26, 60:940] = 0
    return page


def test_the_wide_dense_block_is_the_table():
    band = regions.find_table_band(_page())
    assert band is not None
    x0, y0, x1, y1 = band
    assert y0 <= 430 and y1 >= 700
    assert (x1 - x0) > 0.7 * 1000


def test_a_blank_page_has_no_table():
    assert regions.find_table_band(np.full((800, 600), 255, np.uint8)) is None


def test_a_page_too_small_to_hold_a_table_is_rejected():
    assert regions.find_table_band(np.full((20, 20), 255, np.uint8)) is None


def test_ink_blocks_report_the_bands_they_found():
    blocks = regions.ink_blocks(_page())
    assert len(blocks) >= 2
    tallest = max(blocks, key=lambda b: b.height_ratio)
    assert tallest.height_ratio > 0.15
