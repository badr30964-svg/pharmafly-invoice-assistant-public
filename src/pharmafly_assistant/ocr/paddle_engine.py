"""PaddleOCR adapter.

PaddleOCR is markedly better than Tesseract on Arabic invoice photos, but it
returns Arabic strings in visual (reversed) order, so the text is flipped back
here. That flip is the only post-processing applied.
"""
from __future__ import annotations

from typing import Sequence

import numpy as np

from ..parsing.normalize import fix_arabic_reversal
from ..ports.ocr import OcrResult, OcrToken


class PaddleEngine:
    name = "paddle"

    def __init__(self, lang: str = "ar", use_angle_cls: bool = True,
                 fix_reversal: bool = True):
        from paddleocr import PaddleOCR  # heavy, optional dependency
        self._ocr = PaddleOCR(use_angle_cls=use_angle_cls, lang=lang, show_log=False)
        self.lang = lang
        self.fix_reversal = fix_reversal

    def _fix(self, text: str) -> str:
        return fix_arabic_reversal(text) if self.fix_reversal else text

    def recognize(self, image: np.ndarray) -> OcrResult:
        raw = self._ocr.ocr(image, cls=True)
        lines = (raw[0] if raw else None) or []
        tokens = []
        texts = []
        for idx, entry in enumerate(lines):
            box, (txt, conf) = entry[0], entry[1]
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            text = self._fix(txt)
            tokens.append(OcrToken(text=text, confidence=float(conf),
                                   bbox=(min(xs), min(ys), max(xs), max(ys)),
                                   line_id=idx))
            texts.append(text)
        return OcrResult(tokens=tokens, text="\n".join(texts), engine=self.name,
                         meta={"lang": self.lang})

    def recognize_region(self, image: np.ndarray, bbox: Sequence[float],
                         numeric: bool = False) -> OcrResult:
        x0, y0, x1, y1 = [int(round(v)) for v in bbox]
        h, w = image.shape[:2]
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(w, x1), min(h, y1)
        if x1 - x0 < 4 or y1 - y0 < 4:
            return OcrResult(engine=self.name)
        crop = image[y0:y1, x0:x1]
        ch = crop.shape[0]
        if ch < 32:
            import cv2
            f = 32.0 / max(1, ch)
            crop = cv2.resize(crop, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
        raw = self._ocr.ocr(crop, cls=False)
        lines = (raw[0] if raw else None) or []
        if not lines:
            return OcrResult(engine=self.name)
        parts = [self._fix(e[1][0]) for e in lines]
        confs = [float(e[1][1]) for e in lines]
        text = " ".join(parts)
        token = OcrToken(text=text, confidence=sum(confs) / len(confs),
                         bbox=(x0, y0, x1, y1))
        return OcrResult(tokens=[token], text=text, engine=self.name,
                         meta={"numeric": numeric})
