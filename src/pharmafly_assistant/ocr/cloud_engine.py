"""Optional cloud Document-AI adapter.

Off by default. It refuses to run unless the user explicitly enabled cloud OCR
and provided a key (brief section 18: invoice images must never leave the
machine silently). No vendor SDK is imported at module load, and no request is
made until `recognize` is called on an enabled configuration.
"""
from __future__ import annotations

from typing import Sequence

import numpy as np

from ..config import cloud_ocr_config
from ..ports.ocr import OcrResult


class CloudOcrDisabled(RuntimeError):
    pass


class CloudEngine:
    name = "cloud"

    def __init__(self) -> None:
        self.cfg = cloud_ocr_config()

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.get("enabled") and self.cfg.get("api_key"))

    def recognize(self, image: np.ndarray) -> OcrResult:
        if not self.enabled:
            raise CloudOcrDisabled(
                "cloud OCR is disabled. Set PF_CLOUD_OCR_ENABLED=true and "
                "PF_CLOUD_OCR_API_KEY, and tell the user their invoices will "
                "be uploaded before enabling it.")
        raise NotImplementedError(
            "Wire the chosen provider here (Azure Document Intelligence or "
            "Google Document AI both have an Arabic invoice model). The "
            "adapter is intentionally unimplemented until the user opts in.")

    def recognize_region(self, image: np.ndarray, bbox: Sequence[float],
                         numeric: bool = False) -> OcrResult:
        return self.recognize(image)
