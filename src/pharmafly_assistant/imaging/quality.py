"""Cheap image-quality checks. They warn the user, they never block by themselves."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

import cv2
import numpy as np


@dataclass
class QualityReport:
    width: int = 0
    height: int = 0
    blur_score: float = 0.0        # variance of Laplacian; higher is sharper
    mean_brightness: float = 0.0
    contrast: float = 0.0          # std of grey values
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "width": self.width, "height": self.height,
            "blur_score": round(self.blur_score, 1),
            "mean_brightness": round(self.mean_brightness, 1),
            "contrast": round(self.contrast, 1),
            "warnings": self.warnings,
        }


def assess(gray: np.ndarray, min_blur: float = 60.0,
           min_short_side: int = 900) -> QualityReport:
    h, w = gray.shape[:2]
    rep = QualityReport(width=w, height=h)
    rep.blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    rep.mean_brightness = float(np.mean(gray))
    rep.contrast = float(np.std(gray))
    if rep.blur_score < min_blur:
        rep.warnings.append("low_sharpness")
    if rep.mean_brightness < 60:
        rep.warnings.append("too_dark")
    if rep.mean_brightness > 225:
        rep.warnings.append("overexposed")
    if min(h, w) < min_short_side:
        rep.warnings.append("low_resolution")
    if rep.contrast < 30:
        rep.warnings.append("low_contrast")
    return rep
