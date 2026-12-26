"""Engine factory: config picks the engine, nothing else does.

On the pharmacy PC the default is Tesseract. PaddleOCR needs a CPU with AVX
and a modern wheel; on a very old Windows 7 machine it is slow or refuses to
start, so it stays an explicit option there, never the default.
"""
from __future__ import annotations

import os
import platform
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..config import Settings
from ..ports.ocr import OcrEngine


def available_engines() -> List[str]:
    found = ["tesseract"]
    try:
        import paddleocr  # noqa: F401
        found.append("paddle")
    except Exception:
        pass
    return found


def get_engine(settings: Settings, name: str | None = None) -> OcrEngine:
    name = (name or settings.ocr.engine or "tesseract").lower()
    if name == "tesseract":
        from .tesseract_engine import TesseractEngine
        return TesseractEngine(languages=settings.ocr.languages,
                               psm=settings.ocr.tesseract_psm,
                               tessdata_dir=settings.ocr.tessdata_dir)
    if name == "paddle":
        from .paddle_engine import PaddleEngine
        return PaddleEngine(lang=settings.ocr.paddle_lang,
                            fix_reversal=settings.ocr.fix_arabic_reversal)
    if name == "cloud":
        from .cloud_engine import CloudEngine
        return CloudEngine()
    raise ValueError(f"unknown OCR engine: {name} "
                     f"(available: {', '.join(available_engines())})")


def cpu_has_avx() -> Optional[bool]:
    """True/False where we can tell, None where we cannot."""
    try:
        if platform.system() == "Linux":
            text = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="ignore")
            return " avx " in f" {text} " or "\tavx" in text or " avx\n" in text
        if platform.system() == "Windows":
            return None            # needs a CPUID probe; left unknown on purpose
        if platform.system() == "Darwin":
            return True            # every Mac that runs our Python has AVX
    except Exception:
        return None
    return None


def engine_report(settings: Optional[Settings] = None) -> Dict[str, Dict[str, Any]]:
    """What each engine needs and whether it can run on this machine.

    It answers the one question the checklist asks on the work PC: which
    engine actually runs here.
    """
    out: Dict[str, Dict[str, Any]] = {}

    tess: Dict[str, Any] = {"available": False, "why": ""}
    try:
        import pytesseract
        tess["available"] = True
        try:
            tess["version"] = str(pytesseract.get_tesseract_version())
        except Exception as exc:
            tess["available"] = False
            tess["why"] = f"pytesseract مثبت لكن برنامج tesseract غير موجود: {exc}"
    except Exception as exc:
        tess["why"] = f"pytesseract غير مثبت: {exc}"
    if settings is not None and settings.ocr.tessdata_dir:
        tess["tessdata_dir"] = settings.ocr.tessdata_dir
        if not Path(settings.ocr.tessdata_dir).exists():
            tess["available"] = False
            tess["why"] = "مجلد tessdata غير موجود"
    out["tesseract"] = tess

    pad: Dict[str, Any] = {"available": False, "why": ""}
    avx = cpu_has_avx()
    pad["cpu_has_avx"] = avx
    try:
        import paddleocr  # noqa: F401
        pad["available"] = True
        if avx is False:
            pad["available"] = False
            pad["why"] = "المعالج بدون AVX - Paddle لن يعمل"
    except Exception as exc:
        pad["why"] = f"paddleocr غير مثبت: {exc}"
    out["paddle"] = pad

    cloud_key = os.environ.get("PF_CLOUD_OCR_API_KEY", "")
    out["cloud"] = {"available": bool(cloud_key),
                    "why": "" if cloud_key else "لا يوجد مفتاح - والخدمة مغلقة افتراضيًا"}
    return out


def time_engine(settings: Settings, name: str, image_path: str | Path) -> Dict[str, Any]:
    """Run one engine on one page and report how long it took.

    The preprocess step is included, because that is what the pharmacy PC pays.
    """
    import time as _time
    from ..imaging import preprocess as prep_mod

    started = _time.perf_counter()
    prep = prep_mod.prepare(
        Path(image_path), auto_orient=settings.ocr.auto_orient,
        deskew=settings.ocr.deskew, denoise=settings.ocr.denoise,
        upscale_target_px=settings.ocr.upscale_target_px)
    prep_seconds = _time.perf_counter() - started
    engine = get_engine(settings, name)
    started = _time.perf_counter()
    result = engine.recognize(prep.gray)
    ocr_seconds = _time.perf_counter() - started
    return {
        "engine": engine.name,
        "page": str(image_path),
        "preprocess_seconds": round(prep_seconds, 2),
        "ocr_seconds": round(ocr_seconds, 2),
        "total_seconds": round(prep_seconds + ocr_seconds, 2),
        "tokens": len(result.tokens),
        "mean_confidence": round(result.mean_confidence, 3),
    }

