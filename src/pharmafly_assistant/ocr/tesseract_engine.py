"""Tesseract adapter (local, offline, ships as one binary)."""
from __future__ import annotations

import os
from typing import Sequence

import numpy as np

from ..ports.ocr import OcrResult, OcrToken


class TesseractEngine:
    name = "tesseract"

    def __init__(self, languages: str = "ara+eng", psm: int = 6,
                 tessdata_dir: str = ""):
        import pytesseract  # local import: optional dependency
        self._pt = pytesseract
        self.languages = languages
        self.psm = psm
        if tessdata_dir:
            os.environ["TESSDATA_PREFIX"] = tessdata_dir

    def recognize(self, image: np.ndarray) -> OcrResult:
        return self._recognize(image, include_text=True)

    def recognize_words(self, image: np.ndarray) -> OcrResult:
        """Skip the second Tesseract invocation when callers only need boxes."""
        return self._recognize(image, include_text=False)

    def _recognize(self, image: np.ndarray, include_text: bool) -> OcrResult:
        cfg = f"--oem 1 --psm {self.psm}"
        data = self._pt.image_to_data(image, lang=self.languages, config=cfg,
                                      output_type=self._pt.Output.DICT)
        tokens: list[OcrToken] = []
        n = len(data.get("text", []))
        for i in range(n):
            text = (data["text"][i] or "").strip()
            if not text:
                continue
            try:
                conf = float(data["conf"][i])
            except (TypeError, ValueError):
                conf = -1.0
            if conf < 0:
                continue
            x, y = data["left"][i], data["top"][i]
            w, h = data["width"][i], data["height"][i]
            tokens.append(OcrToken(
                text=text, confidence=conf / 100.0,
                bbox=(float(x), float(y), float(x + w), float(y + h)),
                line_id=data["line_num"][i], block_id=data["block_num"][i]))
        text = self._pt.image_to_string(image, lang=self.languages, config=cfg) if include_text else ""
        return OcrResult(tokens=tokens, text=text, engine=self.name,
                         meta={"psm": self.psm, "languages": self.languages})

    def read_text(self, image, *, psm, languages=None, whitelist=None):
        """Text of one crop.

        `whitelist` restricts the characters the engine may return. It is for a
        printed number: on a small figure the reader turns a thin final 1 into a
        4, and telling it that only digits and a slash exist removes that whole
        class of misread instead of hoping the next enlargement is kinder.
        """
        cfg = f"--oem 1 --psm {psm}"
        if whitelist:
            cfg += f" -c tessedit_char_whitelist={whitelist}"
        return self._pt.image_to_string(image, lang=languages or self.languages,
                                        config=cfg).strip()

    def read_words(self, image, *, psm, languages=None, whitelist=None):
        cfg = f"--oem 1 --psm {psm}"
        if whitelist:
            cfg += f" -c tessedit_char_whitelist={whitelist}"
        data = self._pt.image_to_data(image, lang=languages or self.languages,
                                     config=cfg,
                                     output_type=self._pt.Output.DICT)
        return [(text.strip(), float(conf)/100) for text, conf in
                zip(data['text'], data['conf']) if text.strip()]

    def recognize_region(self, image: np.ndarray, bbox: Sequence[float],
                         numeric: bool = False) -> OcrResult:
        x0, y0, x1, y1 = [int(round(v)) for v in bbox]
        h, w = image.shape[:2]
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(w, x1), min(h, y1)
        if x1 - x0 < 3 or y1 - y0 < 3:
            return OcrResult(engine=self.name)
        crop = image[y0:y1, x0:x1]
        ch = crop.shape[0]
        if ch < 40:
            import cv2
            f = 40.0 / max(1, ch)
            crop = cv2.resize(crop, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
        if numeric:
            cfg = "--oem 1 --psm 7 -c tessedit_char_whitelist=0123456789.,/-%"
            langs = "eng"
        else:
            cfg = "--oem 1 --psm 7"
            langs = self.languages
        try:
            txt = self._pt.image_to_string(crop, lang=langs, config=cfg).strip()
            conf_data = self._pt.image_to_data(crop, lang=langs, config=cfg,
                                               output_type=self._pt.Output.DICT)
            confs = []
            for i, t in enumerate(conf_data.get("text", [])):
                if (t or "").strip():
                    try:
                        c = float(conf_data["conf"][i])
                        if c >= 0:
                            confs.append(c / 100.0)
                    except (TypeError, ValueError):
                        pass
            conf = sum(confs) / len(confs) if confs else 0.0
        except Exception:
            txt, conf = "", 0.0
        token = OcrToken(text=txt, confidence=conf, bbox=(x0, y0, x1, y1))
        return OcrResult(tokens=[token] if txt else [], text=txt,
                         engine=self.name, meta={"numeric": numeric})
