"""Pharma Fly entry driver interface (module 10 of the brief).

INVARIANT - the one the user asked for, and the boundary this module is:
the tool never modifies Pharma Fly, its database, its data files or its
configuration. The only thing it may do is type into Pharma Fly's own screens,
the way a person would, after the invoice has been reviewed and approved.
Every write target in this project is inside our own data folder, and
`Settings.guard_write` refuses any path inside Pharma Fly's directory.

Two more rules from the requirements are encoded here as types:
  * an unexpected state stops the run (`EntryAborted`), it never continues;
  * every step is recorded, so a failed entry can be resumed, not restarted.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol

from ..entry_paths import (BLOCK_LABELS_AR, ENTRY_BLOCKED, ENTRY_EXISTING,
                           ENTRY_NEW, NEW_ITEM_REQUIRED, PHARMAFLY_COMPUTES)


class EntryAborted(RuntimeError):
    """Raised when the screen does not show what we expect."""

    def __init__(self, message: str, step: str = "", screen_state: Optional[dict] = None):
        super().__init__(message)
        self.step = step
        self.screen_state = screen_state or {}


class FocusLost(EntryAborted):
    """The program stopped being the thing in front of us.

    A legitimate Enter is still a keystroke that goes wherever focus is, so a
    window that lost focus, or a modal that opened, turns a correct Enter into an
    unknown one. The run stops before the key is sent: it reports the last row it
    had verified, and it cannot resume or save afterwards.
    """

    def __init__(self, step: str, last_verified_row: int, reason: str):
        super().__init__(f"التركيز خرج من البرنامج قبل {step}: {reason}",
                         step=step,
                         screen_state={"last_verified_row": last_verified_row,
                                       "reason": reason})
        self.last_verified_row = last_verified_row
        self.reason = reason
        from ..messages_ar import FOCUS_LOST_AR
        self.message_ar = FOCUS_LOST_AR
        self.resumable = False
        self.saved = False


class RowMismatch(EntryAborted):
    """A row does not match the plan after it was typed.

    Batch entry writes every settled row in one pass and stops here: the rows
    already typed stay in the grid for the operator to fix by hand, and nothing
    after this line is typed.
    """

    def __init__(self, line: int, problems: List[dict], step: str = "readback",
                 message: str = ""):
        text = message or f"سطر {line}: ما تعرضه الشاشة لا يطابق الورقة"
        super().__init__(text, step=step,
                         screen_state={"line": line, "problems": list(problems)})
        self.line = line
        self.problems = list(problems)


@dataclass
class StepRecord:
    step: str
    ok: bool = True
    detail: Dict[str, Any] = field(default_factory=dict)


class PharmaFlyDriver(Protocol):
    """What the batch needs from a driver.

    `enter_invoice` types every settled row in one pass. `grid_row_count` is
    read before anything is typed so an invoice that already has rows is never
    written into. `read_invoice` returns what the program itself shows, in the
    shape `validation.reconcile` expects, which is how the batch is verified.

    A driver that cannot read the screen back cannot be used in batch mode:
    an unverified invoice is not something this tool leaves behind.
    """

    def enter_invoice(self, payload: Dict[str, Any]) -> List[StepRecord]:
        ...

    def grid_row_count(self) -> int:
        ...

    def read_invoice(self) -> Dict[str, Any]:
        ...


def line_entry_values(item: Dict[str, Any],
                      typed: Optional[Dict[str, Any]] = None) -> tuple:
    """The three values one existing line is typed with, in his order.

    The code comes from the plan's typed values, which carry the catalogue code
    the review confirmed. A barcode is never a substitute and the printed name
    is never a fallback: a line without a code is refused before anything is
    typed, never entered under a name.
    """
    values = item.get("typed") if typed is None else typed
    values = values or {}
    return (values.get("code"), values.get("quantity"), values.get("expiry"))


def invoice_to_payload(invoice, settings=None) -> Dict[str, Any]:
    """Flatten a reviewed invoice into the exact values the driver needs.

    Each line carries its entry path. For an existing item the catalogue code,
    the quantity and the expiry are typed; Pharma Fly fills the price and the
    rest. For a new item the full set is typed, including the barcode.

    Only approved, reviewed data reaches this function; it never reads OCR
    output directly.
    """
    items = []
    for it in invoice.items:
        path = it.entry_path
        typed = it.typed_values
        match = it.match
        items.append({
            "line": it.line_no,
            "path": path,
            "blockers": list(it.blockers),
            "blocked_reason_ar": [BLOCK_LABELS_AR.get(b, b) for b in it.blockers],
            "mode": it.entry_mode,
            "code": (match.code if match else "") or "",
            "name": typed.get("name", it.display_name),
            "barcode_to_type": match.barcode_to_type if match else "",
            "qty": it.quantity,
            "price": it.unit_price,          # reference only for existing items
            "typed": typed,
            "computed_by_pharmafly": (list(PHARMAFLY_COMPUTES)
                                      if path == ENTRY_EXISTING else []),
            "missing_required": ([f for f in NEW_ITEM_REQUIRED
                                  if typed.get(f) in (None, "")]
                                 if path == ENTRY_NEW else []),
            "barcode": it.barcode,
            "new_barcodes": list(match.barcodes_to_attach) if match else [],
            "barcode_conflict": match.barcode_conflict if match else "",
            "total": it.line_total,          # the printed line total, if any
            "discount": it.discount_primary,
            "discount_primary": it.discount_primary,   # what the read-back compares
            "discount_extra": it.discount_extra,
            "tax": it.tax,
            "bonus": it.bonus,
            "expiry": it.expiry,
        })
    return {
        "supplier": invoice.supplier_name.value or "",
        "invoice_no": invoice.invoice_no.value or "",
        "invoice_date": invoice.invoice_date.value or "",
        "items": items,
        "new_items": sum(1 for i in items if i["path"] == ENTRY_NEW),
        "existing_items": sum(1 for i in items if i["path"] == ENTRY_EXISTING),
        "blocked_items": sum(1 for i in items if i["path"] == ENTRY_BLOCKED),
        "only_this_supplier": True,
    }
