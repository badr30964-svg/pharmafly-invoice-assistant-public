"""Batch entry: every settled row in one pass, then read back and reconcile.

The operator asked for this shape: type the whole invoice, then look at it in
Pharma Fly's own grid. Row-by-row approval before typing is gone, so three
things carry the safety that used to sit in that gate:

  * only settled rows are typed. A blocked row is left blank and listed.
  * the invoice is read back from the program and compared with the plan
    (`validation.reconcile`). The first row that disagrees stops the batch:
    what is already typed stays for the operator to fix, nothing after it is
    typed.
  * the tool never presses Finish and never saves. It refuses to write into an
    invoice that already has rows, and it refuses to run twice on the same
    invoice, because the program allows duplicate lines silently and a second
    pass would double the invoice.

Nothing here knows any particular invoice: the plan comes from the review
session, the expected numbers come from the plan, and the actual numbers come
from the program.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..entry_paths import ENTRY_BLOCKED, READ_ONLY_CELLS
from ..validation.reconcile import ReconcileReport, reconcile
from .base import EntryAborted, RowMismatch

LEDGER_NAME = "written_invoices.json"


def build_batch_payload(plan: Dict[str, Any]):
    """Split a write plan into the rows to type and the rows to leave blank.

    The per-line cells are lifted out of `typed` and handed to the driver as
    `line_cells`: the discount and the tax are read-only (they come from the
    item card), the bonus is typed into an empty cell, and any cell that
    disagrees with the paper stops the batch instead of being overwritten.
    """
    items: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    for original in plan.get("items") or []:
        item = dict(original)
        line = item.get("line")
        if item.get("path") == ENTRY_BLOCKED:
            skipped.append({
                "line": line,
                "name": item.get("name") or item.get("raw_name") or "",
                "blockers": list(item.get("blockers") or []),
                "reason_ar": "، ".join(item.get("blocked_reason_ar") or []),
            })
            continue
        typed = dict(item.get("typed") or {})
        for f in READ_ONLY_CELLS:
            typed.pop(f, None)
        # what the paper printed in those two cells, read from the line itself:
        # they are never typed, so they are no longer in `typed`
        cells = {f: item.get(f) for f in READ_ONLY_CELLS}
        # the bonus is the one per-line value of ours to type
        cells["bonus"] = item.get("bonus")
        item["line_cells"] = cells
        item["typed"] = typed
        # what this row claims about the screen: what it typed, the bonus it may
        # have written, and the three columns every line has. The two money cells
        # are not claims: they come from the item card, and the only thing worth
        # comparing is a printed value that disagrees with the screen, which is
        # caught before anything is typed.
        item["compared_fields"] = sorted(set(list(typed) + ["bonus", "code",
                                                           "qty", "total"]))
        items.append(item)
    payload = dict(plan)
    payload["items"] = items
    payload["skipped"] = skipped
    # the discount and the tax come from the item card; only the bonus is typed
    payload["read_only_cells"] = list(READ_ONLY_CELLS)
    return payload, skipped


class InvoiceLedger:
    """Which invoices this tool has already typed, so none is typed twice."""

    def __init__(self, path: Optional[str | Path] = None):
        self.path = Path(path) if path else None

    @staticmethod
    def key(supplier: Any, invoice_no: Any) -> str:
        return f"{(supplier or '').strip()}|{(invoice_no or '').strip()}"

    def _load(self) -> Dict[str, Any]:
        if self.path is None or not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def has(self, supplier: Any, invoice_no: Any) -> bool:
        return self.key(supplier, invoice_no) in self._load()

    def entry(self, supplier: Any, invoice_no: Any) -> Dict[str, Any]:
        return self._load().get(self.key(supplier, invoice_no), {})

    def record(self, supplier: Any, invoice_no: Any, *, job_id: str = "",
               lines: Optional[List[int]] = None, verified: bool = False) -> None:
        if self.path is None:
            return
        data = self._load()
        data[self.key(supplier, invoice_no)] = {
            "job_id": job_id,
            "lines": list(lines or []),
            "verified": bool(verified),
            "at": datetime.now().isoformat(timespec="seconds"),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                             encoding="utf-8")


@dataclass
class WriteRun:
    job_id: str = ""
    invoice_no: str = ""
    supplier: str = ""
    typed_lines: List[int] = field(default_factory=list)
    skipped: List[Dict[str, Any]] = field(default_factory=list)
    report: Optional[ReconcileReport] = None
    halted_at: Optional[int] = None
    refused: str = ""
    error: str = ""
    finished_at: str = ""

    @property
    def started(self) -> bool:
        return not self.refused

    @property
    def ok(self) -> bool:
        return (self.started and not self.error and self.report is not None
                and self.report.ok)

    def summary(self) -> Dict[str, Any]:
        out = {
            "job_id": self.job_id,
            "invoice_no": self.invoice_no,
            "supplier": self.supplier,
            "refused": self.refused,
            "error": self.error,
            "halted_at": self.halted_at,
            "typed_lines": list(self.typed_lines),
            "skipped_lines": [s.get("line") for s in self.skipped],
            "ok": self.ok,
            "finished_at": self.finished_at,
        }
        if self.report is not None:
            out["reconcile"] = self.report.summary()
        return out

    def to_dict(self) -> Dict[str, Any]:
        return {"summary": self.summary(),
                "skipped": list(self.skipped),
                "report": self.report.to_dict() if self.report else None}


def _typed_before(payload: Dict[str, Any], halted_at: Optional[int]) -> List[int]:
    """The lines typed before the batch stopped (or all of them)."""
    lines = [int(i.get("line") or 0) for i in payload.get("items") or []]
    if halted_at is None:
        return lines
    return [ln for ln in lines if ln < int(halted_at)]


def run_batch(plan: Dict[str, Any], driver: Any, *,
              job_id: str = "",
              ledger_path: Optional[str | Path] = None,
              allow_existing_rows: bool = False,
              audit: Any = None) -> WriteRun:
    """Type every settled row in one pass, then read the invoice back.

    `driver` implements `automation.base.PharmaFlyDriver`. It is passed in, so
    the same code runs against the dry run in CI and against the real screen.
    """
    payload, skipped = build_batch_payload(plan)
    run = WriteRun(job_id=job_id,
                   invoice_no=str(payload.get("invoice_no") or ""),
                   supplier=str(payload.get("supplier") or ""),
                   skipped=skipped)

    if not payload["items"]:
        run.refused = "no_settled_rows"
        return run

    # 1. never write into an invoice that already has rows
    try:
        existing = int(driver.grid_row_count())
    except Exception as exc:                      # noqa: BLE001 - driver surface
        run.refused = f"cannot_read_grid:{exc}"
        return run
    if existing and not allow_existing_rows:
        run.refused = f"invoice_not_empty:{existing}"
        return run

    # 2. never type the same invoice twice
    ledger = InvoiceLedger(ledger_path)
    if ledger.has(run.supplier, run.invoice_no):
        run.refused = "already_written"
        return run

    if audit is not None:
        audit.write("batch_start", job_id=job_id, invoice_no=run.invoice_no,
                    rows=len(payload["items"]),
                    skipped=[s.get("line") for s in skipped])

    # 3. one pass over the settled rows
    try:
        driver.enter_invoice(payload)
    except RowMismatch as exc:
        run.halted_at = exc.line
        run.error = str(exc)
    except EntryAborted as exc:
        run.error = str(exc)
    run.typed_lines = _typed_before(payload, run.halted_at)

    # 4. read the invoice back and compare it with the plan
    try:
        readback = driver.read_invoice() or {}
    except EntryAborted as exc:
        readback = {}
        run.error = run.error or str(exc)
    if readback:
        run.report = reconcile(payload, readback)
        if run.halted_at is None and run.report.first_bad_line is not None:
            run.halted_at = run.report.first_bad_line
            run.error = run.error or (
                f"سطر {run.halted_at}: الشاشة لا تطابق الورقة")

    run.finished_at = datetime.now().isoformat(timespec="seconds")

    if run.typed_lines:
        ledger.record(run.supplier, run.invoice_no, job_id=job_id,
                      lines=run.typed_lines,
                      verified=bool(run.report and run.report.ok))
    if audit is not None:
        audit.write("batch_end", job_id=job_id, invoice_no=run.invoice_no,
                    typed=run.typed_lines, halted_at=run.halted_at,
                    ok=run.ok)
    return run
