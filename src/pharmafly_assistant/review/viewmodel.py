"""Headless review session: all the logic of the review screen, no Qt.

Keeping it separate means the review behaviour (edit, approve, block) is
covered by unit tests that run on a machine with no display.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..config import Settings
from ..entry_paths import (
    ENTRY_BLOCKED, ENTRY_EXISTING, ENTRY_NEW, NEW_ITEM_REQUIRED, PHARMAFLY_COMPUTES,
    fields_for, is_computed)
from ..models import Invoice, InvoiceItem, ValidationReport
from ..validation.rules import validate_invoice


@dataclass
class ReviewSession:
    invoice: Invoice
    report: ValidationReport
    job_id: str = ""
    source_path: str = ""
    status: str = "pending_review"
    edits: List[Dict[str, Any]] = field(default_factory=list)
    settings: Optional[Settings] = None
    # a row is typed only after a human settled it: a matched row still needs
    # his click, exactly like a row he picked from a shortlist
    accepted_lines: List[int] = field(default_factory=list)
    # manual catalog search, injected by whoever owns the catalog (the app uses
    # the export, the renderer uses an in-memory list); read-only either way
    catalog_search: Optional[Callable[[str, int], List[Dict[str, Any]]]] = None
    # candidates a human has said are the wrong item, per line. Recorded, not
    # hidden: this is the evidence of what the matcher gets wrong.
    rejected: Dict[int, List[int]] = field(default_factory=dict)
    rejected_codes_map: Dict[int, List[str]] = field(default_factory=dict)
    # the batch run, once one has happened: this is what the audit view shows
    write_run: Optional[Any] = None

    @classmethod
    def load(cls, job_json: str | Path, settings: Optional[Settings] = None) -> "ReviewSession":
        data = json.loads(Path(job_json).read_text(encoding="utf-8"))
        inv = Invoice.from_dict(data["invoice"])
        rep = ValidationReport()
        from ..models import ValidationIssue
        for i in data.get("validation", {}).get("issues", []):
            rep.issues.append(ValidationIssue(**i))
        rep.computed_total = data.get("validation", {}).get("computed_total")
        rep.printed_total = data.get("validation", {}).get("printed_total")
        rep.total_difference = data.get("validation", {}).get("total_difference")
        return cls(invoice=inv, report=rep, job_id=data.get("job_id", ""),
                   source_path=data.get("source_path", ""),
                   status=data.get("status", "pending_review"), settings=settings)

    def item(self, line_no: int) -> Optional[InvoiceItem]:
        for it in self.invoice.items:
            if it.line_no == line_no:
                return it
        return None

    def set_field(self, line_no: int, field: str, value: Any) -> None:
        """Apply a manual correction and remember it in the audit trail."""
        item = self.item(line_no)
        if item is None or not hasattr(item, field):
            return
        old = getattr(item, field)
        if value in ("", None):
            value = None
        elif field in ("quantity", "units", "unit_price", "sell_price",
                       "discount_primary", "discount_extra", "tax", "bonus",
                       "line_total"):
            try:
                value = float(str(value).replace(",", "."))
            except ValueError:
                return
        setattr(item, field, value)
        item.user_edited = True
        if field in ("quantity", "units") and value is not None:
            # a human supplied the count, so the parser's rejection note no
            # longer describes this line and the block it caused is gone
            item.notes = [n for n in item.notes
                          if not n.startswith(item.QUANTITY_NOTE_MARKS)]
        if is_computed(item.entry_path, field):
            item.notes.append(
                f"تعديل يدوي على خانة يحسبها Pharma Fly ({field}) - لن تُكتب")
        self.edits.append({"line": line_no, "field": field, "old": old,
                           "new": value, "entry_path": item.entry_path})

    # entry path: existing item (name + quantity) or new item (full entry)
    # acceptance: what makes a row settable
    def mark_accepted(self, line_no: int, how: str = "") -> None:
        """A human settled this line, so it may be typed.

        A line that still carries a blocker is not settled, whatever was pressed:
        an unread quantity or a missing expiry is exactly what he would have to
        notice and undo on Pharma Fly's screen. The quantity and the expiry are
        preconditions here, not advice.
        """
        item = self.item(line_no)
        if item is not None and item.blockers:
            return
        if line_no in self.accepted_lines:
            return
        self.accepted_lines.append(line_no)
        self.edits.append({"line": line_no, "field": "accepted", "old": "",
                           "new": "yes", "reason": how or "settled in review"})

    def is_accepted(self, line_no: int) -> bool:
        return line_no in self.accepted_lines

    def unsettled_lines(self) -> List[int]:
        """Rows that carry no block but that nobody has confirmed yet."""
        return [it.line_no for it in self.invoice.items
                if it.entry_path != ENTRY_BLOCKED and not self.is_accepted(it.line_no)]

    def search_catalog(self, query: str, limit: int = 8) -> List[Dict[str, Any]]:
        """Manual search by name, code or barcode. Read-only, never writes.

        A row with no candidate must not push him towards creating an item: this
        is the search he does first, and only an empty result makes "new item"
        the honest answer.
        """
        q = (query or "").strip().replace("\u200f", "")
        if len(q) < 2:
            return []
        if self.catalog_search is not None:
            return list(self.catalog_search(q, limit))[:limit]
        settings = self.settings
        db = Path(getattr(settings, "catalog_db", "") or "")
        if not db.exists():
            return []
        from ..catalog.store import CatalogStore
        out: List[Dict[str, Any]] = []
        with CatalogStore(db) as store:
            hit = store.find_by_barcode(q)
            if hit is not None:
                out.append({"item_id": hit.id or 0, "code": hit.code,
                            "name": hit.display_name,
                            "barcode": q})
            for it in store.search_prefix(q, limit):
                if all(it.id != o["item_id"] for o in out):
                    out.append({"item_id": it.id or 0, "code": it.code,
                                "name": it.display_name,
                                "barcode": (it.barcodes[0] if it.barcodes else "")})
            if len(out) < limit:
                for it in store.search_contains(q, limit):
                    if all(it.id != o["item_id"] for o in out):
                        out.append({"item_id": it.id or 0, "code": it.code,
                                    "name": it.display_name,
                                    "barcode": (it.barcodes[0] if it.barcodes else "")})
        return out[:limit]

    def entry_path(self, line_no: int) -> str:
        item = self.item(line_no)
        return item.entry_path if item else ENTRY_NEW

    def editable_fields(self, line_no: int) -> List[str]:
        """Only the fields a human types for this line are editable."""
        item = self.item(line_no)
        if item is None:
            return []
        # the OCR name can always be corrected: it is what the matcher reads
        editable = ["raw_name"]
        editable += [f for f in fields_for(item.entry_path, item.entry_mode)
                     if f != "name"]
        return editable

    def entry_mode(self, line_no: int) -> str:
        item = self.item(line_no)
        return item.entry_mode if item else ""

    def matched_item(self, line_no: int) -> Dict[str, Any]:
        """What the line will resolve to in Pharma Fly."""
        item = self.item(line_no)
        if item is None or item.match is None:
            return {}
        m = item.match
        return {"code": m.code, "name": m.name, "band": m.band,
                "score": m.score, "barcode": m.barcode_to_type,
                "method": m.method,
                "suggested_code": m.suggested_code,
                "suggested_name": m.suggested_name}

    def alternatives(self, line_no: int) -> List[Dict[str, Any]]:
        """Catalog items this line could be, most likely first.

        Candidates a human has already rejected are gone from the list, so the
        shortlist he sees is only what is still possible.
        """
        item = self.item(line_no)
        if item is None or item.match is None:
            return []
        m = item.match
        gone = set(self.rejected.get(line_no, []))
        out = []
        if m.suggested_item_id and m.suggested_item_id not in gone:
            out.append({"item_id": m.suggested_item_id, "code": m.suggested_code,
                        "name": m.suggested_name, "score": m.score})
        for alt in m.alternatives:
            if alt.item_id and alt.item_id not in gone and \
                    alt.item_id not in [o["item_id"] for o in out]:
                out.append({"item_id": alt.item_id, "code": alt.code,
                            "name": alt.name, "score": alt.score})
        return out

    def rejected_codes(self, line_no: int) -> List[str]:
        return list(self.rejected_codes_map.get(line_no, []))

    def _note_rejection(self, line_no: int, item_id: int, code: str) -> None:
        self.rejected.setdefault(line_no, []).append(item_id)
        self.rejected_codes_map.setdefault(line_no, []).append(code)
        if line_no in self.accepted_lines:
            self.accepted_lines.remove(line_no)
        self.edits.append({"line": line_no, "field": "rejected_candidate",
                           "old": code, "new": "",
                           "reason": "رفضه إنسان: مش الصنف الصح"})

    @staticmethod
    def _clear_match(m, note: str) -> None:
        """The row no longer resolves to anything: it blocks until he decides."""
        m.item_id = 0
        m.code = ""
        m.name = ""
        m.barcode_to_type = ""
        m.band = "none"
        m.method = "rejected"
        m.conflicts = []
        m.reasons.append(note)

    def reject_candidate(self, line_no: int) -> bool:
        """He says the candidate is the wrong item: drop it, keep the rest.

        A rejection never creates anything and never guesses a replacement. It
        takes that item out of the shortlist and, if the row had already
        resolved to it, the row goes back to blocked, so the only ways forward
        are the next candidate, a manual search, or a deliberate new item.
        """
        item = self.item(line_no)
        if item is None or item.match is None:
            return False
        m = item.match
        cands = self.alternatives(line_no)
        if cands:
            top = cands[0]
            self._note_rejection(line_no, top["item_id"], top["code"])
            if m.item_id and m.item_id == top["item_id"]:
                self._clear_match(m, "رفض إنسان الصنف المقترح")
            return True
        if m.item_id and item.entry_path == ENTRY_EXISTING:
            self._note_rejection(line_no, m.item_id, m.code)
            self._clear_match(m, "رفض إنسان الصنف المقترح")
            return True
        return False

    def choose_item(self, line_no: int, item_id: int, code: str = "",
                    name: str = "", barcode: str = "") -> None:
        """A human fixed the match: the line now points at this item."""
        item = self.item(line_no)
        if item is None:
            return
        old = item.match.code if item.match else ""
        if item.match is None:
            from ..models import MatchResult
            item.match = MatchResult()
        m = item.match
        m.item_id = item_id
        m.code = code
        m.name = name or m.name
        m.barcode_to_type = barcode or m.barcode_to_type
        m.band = "high"
        m.method = "manual"
        m.reasons.append("اختير يدويًا من المراجعة")
        item.entry_path_override = ""
        self._record_accepted_conflicts(item, line_no)
        self.edits.append({"line": line_no, "field": "match", "old": old,
                           "new": code, "reason": "manual pick"})
        self.mark_accepted(line_no, "manual pick")

    def resolve_barcode(self, line_no: int, barcode: str) -> bool:
        """A human typed the barcode for a line: look the item up locally."""
        item = self.item(line_no)
        if item is None or not barcode:
            return False
        settings = self.settings
        if settings is None:
            return False
        from pathlib import Path
        db = Path(getattr(settings, "catalog_db", ""))
        if not db.exists():
            return False
        from ..catalog.store import CatalogStore
        with CatalogStore(db) as store:
            found = store.find_by_barcode(barcode)
        if found is None:
            return False
        self.choose_item(line_no, found.id or 0, found.code, found.display_name,
                         barcode)
        return True

    def is_editable(self, line_no: int, field: str) -> bool:
        return field in self.editable_fields(line_no)

    def required_fields(self, line_no: int) -> List[str]:
        item = self.item(line_no)
        if item is None or item.entry_path != ENTRY_NEW:
            return []
        return list(NEW_ITEM_REQUIRED)

    def missing_required(self, line_no: int) -> List[str]:
        item = self.item(line_no)
        if item is None or item.entry_path != ENTRY_NEW:
            return []
        out = []
        for f in NEW_ITEM_REQUIRED:
            value = item.display_name if f == "name" else getattr(item, f, None)
            if value in (None, ""):
                out.append(f)
        return out

    def _record_accepted_conflicts(self, item, line_no: int) -> None:
        """A human looked at the conflict and chose the item anyway.

        The conflicts are cleared so the row can be typed, but they stay in the
        audit trail: whoever reads it later can see the route, strength or form
        that disagreed and that a person accepted it.
        """
        m = item.match
        if m is None or not m.conflicts:
            return
        accepted = list(m.conflicts)
        m.conflicts = []
        item.notes.append("قبل إنسان تعارضًا مسجلًا: " + "؛ ".join(accepted))
        self.edits.append({"line": line_no, "field": "conflicts",
                           "old": "؛ ".join(accepted), "new": "",
                           "reason": "human accepted the conflict"})

    def mark_supply(self, line_no: int, reason: str = "") -> bool:
        """A human says this line is a supply, so it is entered without expiry.

        The name alone cannot settle it: a cream with a strength is a medicine
        and one without is usually a supply, so the program asks. The decision is
        recorded like every other human edit, and the expiry cell is then left
        blank rather than filled with a date nobody read.
        """
        item = self.item(line_no)
        if item is None or item.supply_override:
            return False
        item.supply_override = True
        item.user_edited = True
        item.notes.append("مستلزم: يُدخل بلا صلاحية (تأكيد إنسان)")
        self.edits.append({"line": line_no, "field": "supply_override",
                           "old": False, "new": True, "reason": reason})
        return True

    def set_entry_path(self, line_no: int, path: str, reason: str = "") -> None:
        """A human decision that overrides the matcher for this line."""
        item = self.item(line_no)
        if item is None or path not in (ENTRY_EXISTING, ENTRY_NEW):
            return
        old = item.entry_path
        item.entry_path_override = path
        item.notes.append(f"مسار الإدخال: {old} -> {path} {reason}".strip())
        self.edits.append({"line": line_no, "field": "entry_path", "old": old,
                           "new": path, "reason": reason})
        if path == ENTRY_NEW:
            self.mark_accepted(line_no, reason or "new item")

    def use_suggested_item(self, line_no: int) -> bool:
        """Accept the candidate the row is showing, whatever put it there."""
        item = self.item(line_no)
        if item is None or item.match is None:
            return False
        cands = self.alternatives(line_no)
        if not cands:
            return False
        top = cands[0]
        m = item.match
        m.item_id = top["item_id"]
        m.code = top["code"]
        m.name = top["name"]
        m.band = "high"
        m.method = "manual"
        m.reasons.append("اختير يدويًا من المراجعة")
        item.entry_path_override = ""
        self._record_accepted_conflicts(item, line_no)
        item.notes.append("تم اختيار الصنف الموجود يدويًا")
        self.edits.append({"line": line_no, "field": "match", "old": "",
                           "new": m.code, "reason": "manual pick"})
        self.mark_accepted(line_no, "accepted candidate")
        return self.is_accepted(line_no)

    def computed_fields(self, line_no: int) -> List[str]:
        """Fields Pharma Fly fills by itself for this line."""
        item = self.item(line_no)
        if item is None or item.entry_path != ENTRY_EXISTING:
            return []
        return list(PHARMAFLY_COMPUTES)

    def set_header(self, field: str, value: Any) -> None:
        if hasattr(self.invoice, field) and hasattr(getattr(self.invoice, field), "value"):
            fld = getattr(self.invoice, field)
            old = fld.value
            fld.value = value
            fld.confidence = 1.0
            fld.note = "تم التعديل يدويًا"
            self.edits.append({"scope": "header", "field": field,
                               "old": old, "new": value})

    def revalidate(self) -> ValidationReport:
        settings = self.settings
        rules = settings.validation if settings else None
        if rules is None:
            from ..config import ValidationSettings
            rules = ValidationSettings()
        self.report = validate_invoice(self.invoice, rules)
        return self.report

    @property
    def can_approve(self) -> bool:
        """No block anywhere, and every row confirmed by a human."""
        blocked = any(it.entry_path == ENTRY_BLOCKED for it in self.invoice.items)
        return (self.report.can_enter and bool(self.invoice.items)
                and not blocked and not self.unsettled_lines())

    def approve(self) -> Dict[str, Any]:
        """Freeze the reviewed data for entry. Never called without the button."""
        if not self.can_approve:
            raise RuntimeError("لا يمكن الاعتماد: توجد مشاكل مانعة أو سطور لم تُؤكد")
        self.status = "approved"
        return {
            "job_id": self.job_id,
            "status": "approved",
            "invoice": self.invoice.to_dict(),
            "edits": self.edits,
            "catalog_updates": self.catalog_updates(),
        }

    # batch entry: type every settled row in one pass, then review what went in
    def write_plan(self) -> Dict[str, Any]:
        """Everything the batch needs: every line with its entry path.

        A line whose entry path is blocked is not typed at all; the batch leaves
        it blank and lists it for the operator. That is the whole of the gate
        now: the row's own blockers, not a click per row.
        """
        from ..automation.base import invoice_to_payload
        return invoice_to_payload(self.invoice, self.settings)

    def run_batch(self, driver: Any = None, *,
                  ledger_path: Optional[str | Path] = None,
                  allow_existing_rows: bool = False,
                  audit: Any = None) -> Any:
        """Type the whole invoice, read it back, and keep the audit.

        The driver is passed in: the dry run in CI, the real screen on the
        pharmacy PC. Nothing is saved here and Finish is never pressed.
        """
        from ..automation.batch import LEDGER_NAME, run_batch
        from ..automation.dry_run import DryRunDriver
        if driver is None:
            driver = DryRunDriver()
        if ledger_path is None and self.settings is not None:
            ledger_path = self.settings.data_root / LEDGER_NAME
        self.write_run = run_batch(self.write_plan(), driver, job_id=self.job_id,
                                   ledger_path=ledger_path,
                                   allow_existing_rows=allow_existing_rows,
                                   audit=audit)
        if self.write_run.refused:
            self.status = "refused"
        elif self.write_run.ok:
            self.status = "written"
        else:
            self.status = "written_with_problems"
        return self.write_run

    def audit_rows(self) -> List[Dict[str, Any]]:
        """One entry per printed line: what went in and what the screen shows."""
        run = self.write_run
        if run is None:
            return []
        checks = {c.line: c for c in (run.report.rows if run.report else [])}
        skipped = {s.get("line") for s in run.skipped}
        rows = []
        for item in self.invoice.items:
            line = item.line_no
            check = checks.get(line)
            if check is not None:
                verdict = check.verdict
                problems = [p.to_dict() for p in check.problems]
                shown = dict(check.shown)
            elif line in skipped:
                verdict, problems, shown = "skipped", [], {}
            else:
                verdict, problems, shown = "not_written", [], {}
            match = item.match
            rows.append({
                "line": line,
                "printed_name": item.raw_name,
                "printed_qty": item.quantity,
                "printed_discount": item.discount_primary,
                "printed_tax": item.tax,
                "matched_code": match.code if match else "",
                "matched_name": match.name if match else "",
                "band": match.band if match else "",
                "typed": item.typed_values,
                "shown": shown,
                "verdict": verdict,
                "problems": problems,
            })
        return rows

    def blocked_rows(self) -> List[Dict[str, Any]]:
        """Lines left blank, with the reason, so the operator can do them."""
        if self.write_run is not None:
            return list(self.write_run.skipped)
        from ..automation.base import invoice_to_payload
        plan = invoice_to_payload(self.invoice, self.settings)
        return [{"line": i.get("line"), "name": i.get("name") or "",
                 "blockers": list(i.get("blockers") or []),
                 "reason_ar": "، ".join(i.get("blocked_reason_ar") or [])}
                for i in plan["items"] if i.get("path") == ENTRY_BLOCKED]

    def audit_summary(self) -> Dict[str, Any]:
        """The numbers the audit header shows: written, verified, left blank."""
        if self.write_run is None:
            return {"status": self.status, "rows": len(self.invoice.items)}
        summary = self.write_run.summary()
        summary["rows"] = len(self.invoice.items)
        summary["blocked"] = len(self.write_run.skipped)
        return summary

    def catalog_updates(self) -> List[Dict[str, Any]]:
        """Barcodes to attach to items already in the catalog.

        A second barcode on an existing item is added beside the first; it never
        becomes a second item.
        """
        updates = []
        for item in self.invoice.items:
            m = item.match
            if not m or m.band != "high" or not m.item_id or not m.barcodes_to_attach:
                continue
            updates.append({"item_id": m.item_id, "code": m.code,
                            "barcodes": list(m.barcodes_to_attach)})
        return updates

    def save(self, path: str | Path) -> Path:
        p = Path(path)
        p.write_text(json.dumps({
            "job_id": self.job_id,
            "status": self.status,
            "source_path": self.source_path,
            "invoice": self.invoice.to_dict(),
            "validation": self.report.to_dict(),
            "edits": self.edits,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        return p
