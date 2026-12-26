"""Re-read the item table as its own image.

Proven on two real pharmacy photos: the whole-page pass lost the table, while
the same page cropped to the table band, upscaled and binarised returned
``SACROFER 700123 25 25-0 275 2020 AMOUN 5ML 5AMP`` as one line and
``681817 20290801 150 18-0 118 08 MINAP`` as another.

The tokens are mapped back into page coordinates, so everything downstream
(table detection, column binding, the review window that draws boxes over the
photo) keeps working unchanged.
"""
from __future__ import annotations

from typing import Optional, Sequence, Tuple

import cv2
import numpy as np

from ..ports.ocr import OcrEngine, OcrResult, OcrToken

BBox = Tuple[int, int, int, int]


def enhance(crop: np.ndarray, target_px: int = 2600,
            binarize: bool = True) -> Tuple[np.ndarray, float]:
    """Upscale the crop to a readable size and flatten it to black on white."""
    if crop.ndim == 3:
        crop = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    h, w = crop.shape[:2]
    f = max(1.0, target_px / float(max(h, w)))
    big = cv2.resize(crop, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
    if binarize:
        big = cv2.GaussianBlur(big, (3, 3), 0)
        _, big = cv2.threshold(big, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return big, f


def reread_band(gray: np.ndarray, engine: OcrEngine, box: BBox,
                target_px: int = 2600, binarize: bool = True) -> Optional[OcrResult]:
    """OCR one band of the page on its own, in page coordinates."""
    if gray is None or engine is None:
        return None
    h, w = gray.shape[:2]
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(w, x1), min(h, y1)
    if x1 - x0 < 20 or y1 - y0 < 20:
        return None
    crop = gray[y0:y1, x0:x1]
    big, f = enhance(crop, target_px=target_px, binarize=binarize)
    try:
        result = engine.recognize(big)
    except Exception:
        return None
    tokens = []
    for tok in result.tokens:
        bx0, by0, bx1, by1 = tok.bbox
        tokens.append(OcrToken(
            text=tok.text, confidence=tok.confidence,
            bbox=(x0 + bx0 / f, y0 + by0 / f, x0 + bx1 / f, y0 + by1 / f),
            line_id=tok.line_id, block_id=tok.block_id))
    meta = dict(result.meta or {})
    meta.update({"band": [x0, y0, x1, y1], "band_scale": round(f, 3),
                 "band_binarized": bool(binarize)})
    return OcrResult(tokens=tokens, text=result.text, engine=result.engine, meta=meta)


def merge_band_tokens(page: OcrResult, band: OcrResult,
                      box: Sequence[float]) -> OcrResult:
    """Keep the page tokens outside the band and take the band's own reading."""
    x0, y0, x1, y1 = box
    kept = [t for t in page.tokens
            if not (x0 <= t.cx <= x1 and y0 <= t.cy <= y1)]
    meta = dict(page.meta or {})
    meta["band_reread"] = {"box": [int(round(v)) for v in (x0, y0, x1, y1)],
                           "page_tokens_kept": len(kept),
                           "band_tokens": len(band.tokens)}
    return OcrResult(tokens=kept + list(band.tokens), text=page.text,
                     engine=page.engine, meta=meta)
