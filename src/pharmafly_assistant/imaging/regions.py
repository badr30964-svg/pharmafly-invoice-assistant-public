"""Locate the printed table so it can be read on its own.

The whole-page pass is tuned for a page. The item table is a few hundred pixels
tall on a phone photo, and at that size Tesseract walks past the short numbers
and the Arabic headings: on the Ibn Sina statement the page pass produced no
columns at all, while the same table cropped, upscaled and binarised came back
line by line. These helpers find that block of the page.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

import cv2
import numpy as np

BBox = Tuple[int, int, int, int]


@dataclass
class InkBlock:
    bbox: BBox
    ink: float              # share of dark pixels inside the block
    width_ratio: float
    height_ratio: float

    @property
    def area_ratio(self) -> float:
        return self.width_ratio * self.height_ratio


def _binary_ink(gray: np.ndarray) -> np.ndarray:
    if gray.ndim == 3:
        gray = cv2.cvtColor(gray, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    _, bw = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return bw


def row_profile(gray: np.ndarray) -> np.ndarray:
    """Share of dark pixels per row; peaks are text lines."""
    return (_binary_ink(gray) > 0).mean(axis=1)


def ink_blocks(gray: np.ndarray, min_height_ratio: float = 0.005,
               gap_ratio: float = 1.0, floor: float = 0.02) -> List[InkBlock]:
    """Group the page into horizontal bands of text and measure each one."""
    bw = _binary_ink(gray)
    h, w = bw.shape[:2]
    if h == 0 or w == 0:
        return []
    prof = row_profile(gray)
    peak = float(np.percentile(prof, 90)) if prof.size else 0.0
    cut = max(floor, peak * 0.35)
    runs: List[List[int]] = []
    start: Optional[int] = None
    for y, on in enumerate(prof > cut):
        if on and start is None:
            start = y
        elif not on and start is not None:
            runs.append([start, y])
            start = None
    if start is not None:
        runs.append([start, h])
    if not runs:
        return []
    heights = [b - a for a, b in runs]
    med = float(np.median(heights)) if heights else 0.0
    merged: List[List[int]] = [list(runs[0])]
    for a, b in runs[1:]:
        if a - merged[-1][1] <= max(2.0, gap_ratio * med):
            merged[-1][1] = b
        else:
            merged.append([a, b])
    out: List[InkBlock] = []
    for a, b in merged:
        if (b - a) < min_height_ratio * h:
            continue
        strip = bw[a:b]
        cols = (strip > 0).mean(axis=0)
        nz = np.nonzero(cols > 0.005)[0]
        if len(nz) == 0:
            continue
        x0, x1 = int(nz[0]), int(nz[-1]) + 1
        out.append(InkBlock(
            bbox=(x0, int(a), x1, int(b)),
            ink=float((strip > 0).mean()),
            width_ratio=(x1 - x0) / float(w),
            height_ratio=(b - a) / float(h)))
    return out


def find_table_band(gray: np.ndarray, min_width_ratio: float = 0.45,
                    pad_ratio: float = 0.02) -> Optional[BBox]:
    """The band that most looks like a printed item table.

    A table is wide, tall and full of ink; a letterhead is wide but short, and a
    total box is small. Scoring by dark pixels times width keeps the table ahead
    of both without needing to know the supplier.
    """
    h, w = gray.shape[:2]
    if h < 40 or w < 40:
        return None
    blocks = ink_blocks(gray)
    if not blocks:
        return None
    wide = [b for b in blocks if b.width_ratio >= min_width_ratio]
    pool = wide or blocks
    best = max(pool, key=lambda b: b.ink * b.area_ratio)
    if best.ink <= 0 or best.area_ratio <= 0:
        return None
    pad_x = int(round(w * pad_ratio))
    pad_y = int(round(h * pad_ratio))
    x0, y0, x1, y1 = best.bbox
    return (max(0, x0 - pad_x), max(0, y0 - pad_y),
            min(w, x1 + pad_x), min(h, y1 + pad_y))
