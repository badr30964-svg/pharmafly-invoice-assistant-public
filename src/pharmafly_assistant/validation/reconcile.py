"""Compare what was typed with what Pharma Fly itself shows (batch entry).

Batch entry types every settled row in one pass and the operator reviews the
invoice afterwards inside Pharma Fly's own grid. That only works if the
program's own figures are read back and compared with the plan, which is what
this module does and all it does: no screen access, no locators, and no
arithmetic of its own beyond adding up the numbers the program reported.

Three rules shape it:

  * the comparison is driven by the plan and by the program's figures, so
    nothing here knows any particular invoice, supplier, item or row count;
  * a field the program shows but we could not read is "unreadable", never a
    silent pass;
  * a field that disagrees is a mismatch, and the batch stops there.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

# Money on the screen is printed to two decimals; a cent of rounding is not a
# disagreement. Quantities are counts, so they compare exactly.
MONEY_TOLERANCE = 0.011
COUNT_TOLERANCE = 0.001

VERDICT_MATCH = "match"
VERDICT_MISMATCH = "mismatch"
VERDICT_UNREADABLE = "unreadable"
VERDICT_MISSING = "missing"

# plan field -> field name in the read-back row
COMPARED_FIELDS = (
    ("code", "code"),
    ("qty", "qty"),
    ("discount_primary", "discount_primary"),
    ("discount_extra", "discount_extra"),
    ("tax", "tax"),
    ("bonus", "bonus"),
    ("total", "total"),
)

COUNT_FIELDS = {"qty", "bonus"}


def _digits(value: Any) -> str:
    return "".join(ch for ch in str(value or "") if ch.isdigit())


def _number(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None


@dataclass
class FieldCheck:
    field: str
    expected: Any
    shown: Any
    kind: str                      # mismatch | unreadable

    def to_dict(self) -> Dict[str, Any]:
        return {"field": self.field, "expected": self.expected,
                "shown": self.shown, "kind": self.kind}


@dataclass
class RowCheck:
    line: int
    verdict: str = VERDICT_MATCH
    problems: List[FieldCheck] = field(default_factory=list)
    plan: Dict[str, Any] = field(default_factory=dict)
    shown: Dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.verdict == VERDICT_MATCH

    def to_dict(self) -> Dict[str, Any]:
        return {"line": self.line, "verdict": self.verdict,
                "problems": [p.to_dict() for p in self.problems],
                "plan": self.plan, "shown": self.shown}


@dataclass
class InvoiceCheck:
    problems: List[FieldCheck] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    base_total: Optional[float] = None
    grand_total: Optional[float] = None
    tax_total: Optional[float] = None
    extra_rows: int = 0

    @property
    def ok(self) -> bool:
        return not self.problems

    def to_dict(self) -> Dict[str, Any]:
        return {"ok": self.ok,
                "problems": [p.to_dict() for p in self.problems],
                "warnings": list(self.warnings),
                "base_total": self.base_total,
                "grand_total": self.grand_total,
                "tax_total": self.tax_total,
                "extra_rows": self.extra_rows}


@dataclass
class ReconcileReport:
    rows: List[RowCheck] = field(default_factory=list)
    invoice: InvoiceCheck = field(default_factory=InvoiceCheck)

    @property
    def first_bad_line(self) -> Optional[int]:
        for row in self.rows:
            if not row.ok:
                return row.line
        return None

    @property
    def ok(self) -> bool:
        return self.invoice.ok and all(r.ok for r in self.rows)

    @property
    def unreadable_lines(self) -> List[int]:
        return [r.line for r in self.rows if r.verdict == VERDICT_UNREADABLE]

    @property
    def mismatched_lines(self) -> List[int]:
        return [r.line for r in self.rows if r.verdict == VERDICT_MISMATCH]

    def summary(self) -> Dict[str, Any]:
        return {"rows": len(self.rows),
                "matched": sum(1 for r in self.rows if r.verdict == VERDICT_MATCH),
                "mismatched": self.mismatched_lines,
                "unreadable": self.unreadable_lines,
                "missing": [r.line for r in self.rows
                            if r.verdict == VERDICT_MISSING],
                "invoice_ok": self.invoice.ok,
                "invoice_problems": [p.to_dict() for p in self.invoice.problems],
                "warnings": list(self.invoice.warnings),
                "ok": self.ok}

    def to_dict(self) -> Dict[str, Any]:
        return {"rows": [r.to_dict() for r in self.rows],
                "invoice": self.invoice.to_dict(),
                "summary": self.summary()}


def compare_row(plan_item: Dict[str, Any], shown_row: Dict[str, Any]) -> RowCheck:
    """One planned row against the same row as the program shows it."""
    line = int(plan_item.get("line") or shown_row.get("row") or 0)
    check = RowCheck(line=line, plan=dict(plan_item), shown=dict(shown_row))
    # a plan that says which fields it wrote is compared on those only: a column
    # nobody typed is not a claim about the screen
    claimed = plan_item.get("compared_fields")
    for plan_key, shown_key in COMPARED_FIELDS:
        if claimed is not None and plan_key not in claimed:
            continue
        expected = plan_item.get(plan_key)
        if expected is None:
            continue                     # the plan claims nothing here
        shown = shown_row.get(shown_key)
        if shown is None:
            check.problems.append(FieldCheck(plan_key, expected, None,
                                             VERDICT_UNREADABLE))
            continue
        if plan_key == "code":
            if _digits(expected) != _digits(shown):
                check.problems.append(FieldCheck(plan_key, expected, shown,
                                                 VERDICT_MISMATCH))
            continue
        want, got = _number(expected), _number(shown)
        if want is None or got is None:
            check.problems.append(FieldCheck(plan_key, expected, shown,
                                             VERDICT_UNREADABLE))
            continue
        tolerance = COUNT_TOLERANCE if plan_key in COUNT_FIELDS else MONEY_TOLERANCE
        if abs(want - got) > tolerance:
            check.problems.append(FieldCheck(plan_key, expected, shown,
                                             VERDICT_MISMATCH))
    kinds = {p.kind for p in check.problems}
    if VERDICT_MISMATCH in kinds:
        check.verdict = VERDICT_MISMATCH
    elif VERDICT_UNREADABLE in kinds:
        check.verdict = VERDICT_UNREADABLE
    return check


def _check_invoice(plan: Dict[str, Any], readback: Dict[str, Any],
                   rows: List[RowCheck]) -> InvoiceCheck:
    invoice = InvoiceCheck()
    totals = readback.get("totals") or {}
    base = _number(totals.get("base_total"))
    grand = _number(totals.get("grand_total"))
    tax = _number(totals.get("tax"))
    extra_discount = _number(totals.get("discount_extra"))
    additional_costs = _number(totals.get("additional_costs"))
    invoice.base_total, invoice.grand_total, invoice.tax_total = base, grand, tax

    if base is None or grand is None:
        invoice.problems.append(FieldCheck("totals", "readable totals", None,
                                          VERDICT_UNREADABLE))
        return invoice

    # the line totals the program shows must add up to its own base total
    shown_totals = [_number(r.shown.get("total")) for r in rows]
    if shown_totals and all(t is not None for t in shown_totals):
        summed = round(sum(shown_totals), 3)
        if abs(summed - base) > MONEY_TOLERANCE:
            invoice.problems.append(FieldCheck("base_total", summed, base,
                                               VERDICT_MISMATCH))

    # and the grand total is the base total plus the tax the program shows
    expected_grand = round(base + (tax or 0.0), 3)
    if abs(expected_grand - grand) > MONEY_TOLERANCE:
        invoice.problems.append(FieldCheck("grand_total", expected_grand, grand,
                                           VERDICT_MISMATCH))

    # he does not use the invoice-level extra discount: anything but zero here
    # came from somewhere we cannot explain, so it stops the batch
    if extra_discount is not None and abs(extra_discount) > MONEY_TOLERANCE:
        invoice.problems.append(FieldCheck("discount_extra", 0.0,
                                           extra_discount, VERDICT_MISMATCH))
    if additional_costs is not None and abs(additional_costs) > MONEY_TOLERANCE:
        invoice.problems.append(FieldCheck("additional_costs", 0.0,
                                           additional_costs, VERDICT_MISMATCH))
    return invoice


def reconcile(plan: Dict[str, Any], readback: Dict[str, Any]) -> ReconcileReport:
    """Compare the whole plan with what the program shows for the invoice.

    `plan` is the batch payload: ``{"items": [{"line": .., "code": ..,
    "qty": .., "discount_primary": .., "tax": .., "total": ..}, ..]}``.
    `readback` is what the driver read off the screen:
    ``{"rows": [{"row": .., "code": .., "qty": .., ..., "total": ..}, ..],
    "totals": {"base_total": .., "grand_total": .., "tax": ..,
    "discount_extra": .., "additional_costs": ..}}``.

    Rows are compared in the order they were typed, which is the order the
    program lists them in.
    """
    planned = list(plan.get("items") or [])
    shown_rows = list(readback.get("rows") or [])
    rows: List[RowCheck] = []
    for index, item in enumerate(planned):
        if index < len(shown_rows):
            rows.append(compare_row(item, shown_rows[index]))
        else:
            rows.append(RowCheck(line=int(item.get("line") or 0),
                                 verdict=VERDICT_MISSING, plan=dict(item)))
    invoice = _check_invoice(plan, readback, rows)
    typed_bonus = [int(i.get("line") or 0) for i in planned
                   if i.get("bonus") not in (None, "", 0, 0.0)]
    if typed_bonus:
        invoice.warnings.append(
            "bonus on line(s) " + ", ".join(str(n) for n in typed_bonus)
            + " - typed by this tool, check it on screen")
    if len(shown_rows) > len(planned):
        invoice.extra_rows = len(shown_rows) - len(planned)
        invoice.warnings.append(
            f"the invoice shows {invoice.extra_rows} row(s) we did not write - "
            "review them by hand")
    return ReconcileReport(rows=rows, invoice=invoice)
