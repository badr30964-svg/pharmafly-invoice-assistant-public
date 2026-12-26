"""Configuration module (module 13 of the brief).

Settings come from three layers, later wins:
  1. built-in defaults
  2. config/config.json  (created from config/config.example.json)
  3. environment variables (PF_*) - handy for a quick override on the work PC
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, Optional


def _env(name: str, default: Any = None) -> Any:
    v = os.environ.get(name)
    return default if v is None or v == "" else v


def _env_bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    if v is None or v == "":
        return default
    return v.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class OcrSettings:
    engine: str = "tesseract"           # tesseract | paddle | cloud
    languages: str = "ara+eng"
    paddle_lang: str = "ar"
    tesseract_psm: int = 6
    tessdata_dir: str = ""              # empty -> TESSDATA_PREFIX / system
    upscale_target_px: int = 2400
    denoise: bool = True
    deskew: bool = True
    auto_orient: bool = True
    fix_arabic_reversal: bool = True    # PaddleOCR returns Arabic in visual order
    cell_level_numeric_ocr: bool = True
    # a page slower than this is reported as a warning: on the Windows 7
    # machine that is the signal to switch the fallback plan on
    slow_page_seconds: float = 60.0


@dataclass
class MatchingSettings:
    high_threshold: float = 0.90
    medium_threshold: float = 0.65
    min_margin: float = 0.06
    barcode_trust: float = 0.99


@dataclass
class ValidationSettings:
    total_tolerance_abs: float = 1.0
    total_tolerance_pct: float = 0.005
    max_future_expiry_years: int = 6


@dataclass
class AutomationSettings:
    mode: str = "dry_run"               # dry_run | live
    locators_file: str = "config/pharmafly_locators.json"
    step_timeout_sec: float = 8.0
    settle_ms: int = 350
    verify_each_step: bool = True


@dataclass
class PathSettings:
    data_root: str = "data/runtime"
    # Pharma Fly's own folder, on the work PC. It is recorded only so the
    # program can refuse to write anywhere inside it: nothing here is ever
    # read from it or written to it. Empty means "not configured".
    pharmafly_dir: str = ""


@dataclass
class Settings:
    ocr: OcrSettings = field(default_factory=OcrSettings)
    matching: MatchingSettings = field(default_factory=MatchingSettings)
    validation: ValidationSettings = field(default_factory=ValidationSettings)
    automation: AutomationSettings = field(default_factory=AutomationSettings)
    paths: PathSettings = field(default_factory=PathSettings)
    project_root: Path = field(default_factory=lambda: Path.cwd())

    # derived paths
    @property
    def data_root(self) -> Path:
        p = Path(self.paths.data_root)
        return p if p.is_absolute() else self.project_root / p

    @property
    def inbox(self) -> Path: return self.data_root / "Inbox"
    @property
    def processing(self) -> Path: return self.data_root / "Processing"
    @property
    def review(self) -> Path: return self.data_root / "Review"
    @property
    def processed(self) -> Path: return self.data_root / "Processed"
    @property
    def errors(self) -> Path: return self.data_root / "Errors"
    @property
    def catalog_db(self) -> Path: return self.data_root / "catalog.sqlite3"
    @property
    def jobs_db(self) -> Path: return self.data_root / "jobs.sqlite3"
    @property
    def logs_dir(self) -> Path: return self.data_root / "logs"

    @property
    def pharmafly_path(self) -> Optional[Path]:
        raw = (self.paths.pharmafly_dir or "").strip()
        if not raw:
            return None
        p = Path(raw)
        return p if p.is_absolute() else self.project_root / p

    def guard_write(self, path: str | Path) -> Path:
        """Refuse to write anything inside Pharma Fly's own folder.

        The one invariant the user asked for: the program never modifies
        Pharma Fly or its data. This is the tripwire for a misconfigured path.
        """
        target = Path(path).resolve()
        pf = self.pharmafly_path
        if pf is not None:
            pf_res = pf.resolve()
            if target == pf_res or pf_res in target.parents:
                raise ValueError(
                    "مسار الكتابة داخل مجلد Pharma Fly نفسه: "
                    f"{target} - البرنامج لا يعدّل Pharma Fly ولا ملفاته.")
        return Path(path)

    def ensure_dirs(self) -> None:
        for p in (self.inbox, self.processing, self.review, self.processed,
                  self.errors, self.logs_dir):
            self.guard_write(p)
            p.mkdir(parents=True, exist_ok=True)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d.pop("project_root", None)
        return d


def _merge(dc_obj: Any, data: Dict[str, Any]) -> Any:
    for k, v in (data or {}).items():
        if not hasattr(dc_obj, k):
            continue
        cur = getattr(dc_obj, k)
        if hasattr(cur, "__dataclass_fields__") and isinstance(v, dict):
            _merge(cur, v)
        else:
            setattr(dc_obj, k, v)
    return dc_obj


def load_settings(config_path: str | os.PathLike | None = None,
                  project_root: str | os.PathLike | None = None) -> Settings:
    root = Path(project_root) if project_root else Path(__file__).resolve().parents[2]
    s = Settings(project_root=root)
    cfg = Path(config_path) if config_path else root / "config" / "config.json"
    if cfg.exists():
        _merge(s, json.loads(cfg.read_text(encoding="utf-8")))

    # environment overrides
    s.ocr.engine = _env("PF_OCR_ENGINE", s.ocr.engine)
    if _env("PF_TESSDATA_DIR"):
        s.ocr.tessdata_dir = _env("PF_TESSDATA_DIR", "")
    s.automation.mode = _env("PF_AUTOMATION_MODE", s.automation.mode)
    if _env("PF_DATA_ROOT"):
        s.paths.data_root = _env("PF_DATA_ROOT", s.paths.data_root)
        s.paths.pharmafly_dir = _env("PF_PHARMAFLY_DIR", s.paths.pharmafly_dir)
    return s


def cloud_ocr_config() -> Dict[str, Any]:
    """Cloud OCR is opt-in only: it must never run silently (brief, section 18)."""
    return {
        "enabled": _env_bool("PF_CLOUD_OCR_ENABLED", False),
        "provider": _env("PF_CLOUD_OCR_PROVIDER", ""),
        "api_key": _env("PF_CLOUD_OCR_API_KEY", ""),
    }
