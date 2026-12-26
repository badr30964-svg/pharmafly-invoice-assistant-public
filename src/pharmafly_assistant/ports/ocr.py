"""The OCR port.

Every engine returns the same shape: word-level tokens with a bounding box and
a confidence, plus the full text. The rest of the system never imports an OCR
library directly, so switching engines is a config change.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Protocol, Sequence, Tuple

import numpy as np


@dataclass
class OcrToken:
    text: str
    confidence: float
    bbox: Tuple[float, float, float, float]      # x0, y0, x1, y1
    line_id: int = 0
    block_id: int = 0

    @property
    def cx(self) -> float:
        return (self.bbox[0] + self.bbox[2]) / 2.0

    @property
    def cy(self) -> float:
        return (self.bbox[1] + self.bbox[3]) / 2.0

    @property
    def height(self) -> float:
        return self.bbox[3] - self.bbox[1]


@dataclass
class OcrResult:
    tokens: List[OcrToken] = field(default_factory=list)
    text: str = ""
    engine: str = ""
    meta: Dict[str, object] = field(default_factory=dict)

    @property
    def mean_confidence(self) -> float:
        if not self.tokens:
            return 0.0
        weights = [max(1, len(t.text)) for t in self.tokens]
        return sum(t.confidence * w for t, w in zip(self.tokens, weights)) / sum(weights)

    def tokens_in(self, bbox: Sequence[float]) -> List[OcrToken]:
        x0, y0, x1, y1 = bbox
        return [t for t in self.tokens
                if t.cx >= x0 and t.cx <= x1 and t.cy >= y0 and t.cy <= y1]


class OcrEngine(Protocol):
    name: str

    def recognize(self, image: np.ndarray) -> OcrResult:
        """Run OCR on a greyscale/colour numpy image."""

    def recognize_region(self, image: np.ndarray, bbox: Sequence[float],
                         numeric: bool = False) -> OcrResult:
        """Re-run OCR on a crop, for cell-level accuracy."""


def recognize_words(engine: OcrEngine, image: np.ndarray) -> OcrResult:
    """Word boxes only, with compatibility for engines without a fast path."""
    word_pass = getattr(engine, "recognize_words", None)
    return word_pass(image) if word_pass is not None else engine.recognize(image)
