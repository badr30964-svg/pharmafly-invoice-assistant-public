"""Logging and recovery (module 12 of the brief).

Two streams:
  * logs/assistant.log   human-readable rotating log: events and error types
                         only, never catalog rows, prices or invoice text
  * logs/audit.jsonl     one JSON object per event, append-only, never rewritten
The audit trail keeps the original filename, timings, OCR engine, extracted
items, match results, user edits and the automation step that failed.
"""
from __future__ import annotations

import json
import logging
import logging.handlers
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

LOGGER_NAME = "pharmafly_assistant"      # the package logger: every module's log reaches it
_LOG_CONFIGURED = False


def setup_logging(logs_dir: Path, level: int = logging.INFO) -> logging.Logger:
    global _LOG_CONFIGURED
    logs_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(LOGGER_NAME)
    if _LOG_CONFIGURED:
        return logger
    logger.setLevel(level)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")

    fh = logging.handlers.RotatingFileHandler(
        logs_dir / "assistant.log", maxBytes=5_000_000, backupCount=5,
        encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    if sys.stderr is not None:           # a windowed exe has no console
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        logger.addHandler(sh)
    logger.propagate = False
    _LOG_CONFIGURED = True
    return logger


def log_failure(where: str, exc: BaseException) -> None:
    """Record that something failed and what kind of error it was.

    The message text of an exception can carry a file name or a cell value, so
    only the class name is written.
    """
    logging.getLogger(LOGGER_NAME).error("%s failed: %s", where, type(exc).__name__)


class AuditLog:
    """Append-only JSONL audit trail."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, event: str, **fields: Any) -> None:
        rec: Dict[str, Any] = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "event": event,
        }
        rec.update(fields)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
