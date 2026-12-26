"""Composition root: the one place that wires the real adapters into the use case.

The screens, the command line and the tools call `process_file` from here. The
use case itself (`pipeline.orchestrator`) never imports an adapter.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from .catalog.store import CatalogStore
from .config import Settings
from .logging_setup import AuditLog
from .ocr.registry import get_engine
from .pipeline import orchestrator
from .pipeline.orchestrator import JobResult
from .ports.storage import AuditSink


def process_file(path: str | Path, settings: Settings, *,
                 engine_name: Optional[str] = None,
                 catalog_path: Optional[str | Path] = None,
                 orientation: Optional[int] = None,
                 move_to_review: bool = True,
                 audit: Optional[AuditSink] = None) -> JobResult:
    return orchestrator.process_file(
        path, settings,
        engine_factory=lambda: get_engine(settings, engine_name),
        open_catalog=CatalogStore,
        audit=audit or AuditLog(settings.logs_dir / "audit.jsonl"),
        catalog_path=catalog_path, orientation=orientation,
        move_to_review=move_to_review)
