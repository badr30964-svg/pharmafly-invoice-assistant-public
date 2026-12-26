"""Dry-run driver: runs the whole entry sequence without touching Pharma Fly.

It is what CI and the sandbox can test, and what the user can run to see exactly
which values would be typed where before letting the real driver act.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..entry_paths import (BLOCK_CODE_MISSING, BLOCK_LABELS_AR, ENTRY_BLOCKED,
                           ENTRY_EXISTING, LINE_CELLS, plan_cells)
from ..validation.reconcile import compare_row
from .base import (EntryAborted, FocusLost, RowMismatch, StepRecord,
                   line_entry_values)

# The order fields are typed in, per path. Pharma Fly fills everything else.
# the same order the live adapter sends (automation/live_sequence.py): the item,
# then the quantity, then the expiry, and nothing from the money cells, which the
# item card fills when the item is chosen
TYPE_ORDER_NEW = ("name", "unit_price", "barcode", "expiry", "batch_no", "bonus")
# an existing item is typed by its catalogue code, then quantity, then expiry.
# There is no name path: a name in the code cell is an entry he never asked for.
TYPE_ORDER_CODE = ("code", "quantity", "expiry")
TYPE_ORDER_BARCODE = TYPE_ORDER_CODE
TYPE_ORDER_NAME = TYPE_ORDER_CODE


class DryRunDriver:
    name = "dry_run"

    def __init__(self, fail_at: Optional[str] = None, sink: Optional[list] = None,
                 existing_rows: int = 0,
                 prefilled_money: Optional[Dict[str, Any]] = None,
                 mangle: Optional[Dict[int, Dict[str, Any]]] = None,
                 tax_total: float = 0.0,
                 invoice_discount_extra: float = 0.0,
                 lose_focus_before: Optional[tuple] = None):
        self.fail_at = fail_at
        self.log: List[Dict[str, Any]] = sink if sink is not None else []
        # what the fake program already has on screen
        self.existing_rows = existing_rows
        self.prefilled_money = dict(prefilled_money or {})
        # a wrong value the fake program will show back, per row
        self.mangle = dict(mangle or {})
        self.tax_total = tax_total
        self.invoice_discount_extra = invoice_discount_extra
        # ("press_enter", 2) means the program stops being in front of us just
        # before that keystroke would have been sent
        self.lose_focus_before = lose_focus_before
        # every key this driver would have sent, in order
        self.keys_sent: List[str] = []
        self.last_verified_row = 0
        self.resumable = True
        self.saved = False
        self._rows: List[Dict[str, Any]] = []

    def _step(self, name: str, **detail: Any) -> None:
        if self.lose_focus_before is not None:
            want_step, want_idx = self.lose_focus_before
            if name.startswith(want_step + ":") and name.split(":")[-1] == str(want_idx):
                # nothing is sent for this step: the run stops here, says which
                # row it had verified, and cannot resume or save
                self.resumable = False
                self.log.append({"step": name, "ok": False, "lost_focus": True,
                                 "last_verified_row": self.last_verified_row})
                raise FocusLost(name, self.last_verified_row,
                                "focus moved or a window opened on top")
        if self.fail_at == name:
            self.log.append({"step": name, "ok": False, **detail})
            raise EntryAborted(f"فشل متعمد في الخطوة: {name}", step=name,
                               screen_state={"expected": name})
        self.log.append({"step": name, "ok": True, **detail})

    def completed_steps(self) -> List[str]:
        return [s["step"] for s in self.log if s.get("ok")]

    # what the batch needs from any driver
    def grid_row_count(self) -> int:
        """Rows already on the invoice before we type anything."""
        return int(self.existing_rows)

    def read_invoice(self) -> Dict[str, Any]:
        """The invoice as the fake program shows it back.

        The fake shows what was typed plus the line totals the plan carried, so
        the reconciliation exercises the real comparison. It does not model
        Pharma Fly's own arithmetic: the real driver reads those numbers off
        the screen, and nothing here should become the source of a value we
        compare against.
        """
        rows = []
        for row in self._rows:
            shown = dict(row)
            for field, value in (self.mangle.get(row["row"]) or {}).items():
                shown[field] = value
            rows.append(shown)
        base = round(sum(float(r.get("total") or 0.0) for r in rows), 3)
        return {
            "rows": rows,
            "totals": {
                "base_total": base,
                "grand_total": round(base + float(self.tax_total or 0.0), 3),
                "tax": float(self.tax_total or 0.0),
                "discount_extra": float(self.invoice_discount_extra or 0.0),
                "additional_costs": 0.0,
            },
        }

    def enter_invoice(self, payload: Dict[str, Any]) -> List[StepRecord]:
        self._rows = []
        self._step("open_purchase_invoice")
        self._step("set_supplier", value=payload.get("supplier"))
        self._step("set_invoice_no", value=payload.get("invoice_no"))
        self._step("set_invoice_date", value=payload.get("invoice_date"))
        for idx, item in enumerate(payload.get("items", []), start=1):
            path = item.get("path") or (ENTRY_EXISTING if item.get("code")
                                        else ENTRY_BLOCKED)
            if path == ENTRY_BLOCKED:
                # nothing is typed and nothing is saved for a row the review
                # could not settle. The run stops here rather than leaving a
                # half-entered invoice behind.
                blockers = item.get("blockers") or []
                self.log.append({"step": f"refuse_blocked:{idx}", "ok": False,
                                 "line": item.get("line"), "blockers": blockers})
                raise EntryAborted(
                    f"سطر {item.get('line')} محجوب: {'، '.join(blockers)}",
                    step=f"refuse_blocked:{idx}",
                    screen_state={"line": item.get("line"), "blockers": blockers})
            typed = item.get("typed")
            if typed is None:      # a plain payload built by hand
                order = (TYPE_ORDER_CODE if path == ENTRY_EXISTING
                         else TYPE_ORDER_NEW)
                typed = {k: item.get(k) for k in order if item.get(k) is not None}
            if path == ENTRY_EXISTING:
                order = TYPE_ORDER_CODE
                code_value, qty_value, expiry_value = line_entry_values(item, typed)
                if not str(code_value or "").strip():
                    # the code cell takes the catalogue code and nothing else: a
                    # name typed there is an entry path he never asked for, so a
                    # line that arrives without a code stops here
                    self.log.append({"step": f"refuse_code_missing:{idx}", "ok": False,
                                     "line": item.get("line")})
                    raise EntryAborted(
                        f"سطر {item.get('line')} "
                        f"{BLOCK_LABELS_AR[BLOCK_CODE_MISSING]}",
                        step=f"refuse_code_missing:{idx}",
                        screen_state={"line": item.get("line"),
                                      "blocker": BLOCK_CODE_MISSING})
            else:
                order = TYPE_ORDER_NEW
            self._step(f"enter_item:{idx}", path=path, code=item.get("code"),
                       item_name=item.get("name") or item.get("raw_name"),
                       fields=[f for f in order if f in typed])
            if path == ENTRY_EXISTING:
                # the three values the live line is typed with, from the one
                # function the live path uses
                pairs = (("code", code_value), ("quantity", qty_value),
                         ("expiry", expiry_value))
            else:
                pairs = [(fname, typed.get(fname)) for fname in order]
            for fname, value in pairs:
                if value in (None, ""):
                    if fname == "expiry" and path == ENTRY_EXISTING:
                        # a supply: the expiry cell is left blank, and no date
                        # is invented to fill it
                        self._step(f"skip_expiry:{idx}", reason="supply")
                    continue
                self._step(f"type_{fname}:{idx}", value=value)
                if fname == "code" and path == ENTRY_EXISTING:
                    # Pharma Fly resolves the item from its code
                    self._step(f"pharmafly_resolves_item:{idx}", code=value)
            if path == ENTRY_EXISTING:
                # nothing else is typed: Pharma Fly computes these itself
                self._step(f"skip_computed:{idx}",
                           fields=list(item.get("computed_by_pharmafly") or []))
            else:
                missing = item.get("missing_required") or []
                self._step(f"confirm_new_item:{idx}", missing=missing)
            # the Enter that moves to the next line is a keystroke like any other
            self._step(f"press_enter:{idx}")
            self.keys_sent.append(f"enter:{idx}")
            # the line is verified once its keys are sent and its Enter landed
            self.last_verified_row = idx
            for bc in item.get("new_barcodes") or []:
                self._step(f"attach_barcode:{idx}", barcode=bc)

            money_after = dict(typed)
            cells_printed = item.get("line_cells")
            if cells_printed:
                # the discount and the tax come from the item card and are only
                # compared; the bonus is typed into an empty cell. A cell that
                # disagrees with the paper stops the batch, never overwritten.
                shown = {f: self.prefilled_money.get(f) for f in LINE_CELLS}
                to_type, problems = plan_cells(cells_printed, shown)
                if problems:
                    self.log.append({"step": f"refuse_money:{idx}", "ok": False,
                                     "line": item.get("line"),
                                     "problems": problems})
                    raise RowMismatch(int(item.get("line") or 0), problems,
                                      step=f"refuse_money:{idx}",
                                      message=problems[0]["message_ar"])
                for fname, value in to_type.items():
                    self._step(f"type_{fname}:{idx}", value=value)
                    money_after[fname] = value
                for fname in LINE_CELLS:
                    if fname in to_type:
                        continue
                    self._step(f"keep_{fname}:{idx}", shown=shown.get(fname))
                    money_after[fname] = shown.get(fname)

            row = {
                "row": idx,
                "code": item.get("code") or "",
                "name": item.get("name") or item.get("raw_name") or "",
                "qty": money_after.get("quantity"),
                "discount_primary": money_after.get("discount_primary"),
                "discount_extra": money_after.get("discount_extra"),
                "tax": money_after.get("tax"),
                "bonus": money_after.get("bonus"),
                "total": item.get("total"),
            }
            self._rows.append(row)
            # the batch verifies each row as it lands: a row the fake program
            # shows back wrong stops the pass here, and nothing after it is typed
            shown = dict(row)
            for field, value in (self.mangle.get(idx) or {}).items():
                shown[field] = value
            # a plan built by the batch says what it claims; a hand-built
            # payload for a driver test does not, and is not compared
            check = (compare_row(item, shown)
                     if item.get("compared_fields") is not None else None)
            if check is not None and not check.ok:
                raise RowMismatch(int(item.get("line") or 0),
                                  [p.to_dict() for p in check.problems],
                                  step=f"readback:{idx}",
                                  message=f"سطر {item.get('line')}: الشاشة لا تطابق الورقة")
        self._step("verify_rows", expected=len(payload.get("items", [])))
        return [StepRecord(step=s["step"], ok=s["ok"], detail=s) for s in self.log]
