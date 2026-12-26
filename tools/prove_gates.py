"""Prove the entry gate on a synthetic invoice and an isolated catalog.

Nothing here reads his catalog export or a real invoice, and nothing writes
anywhere near Pharma Fly: the catalog is a handful of hand-written rows held in
memory, and the invoice is built in code. What it shows, row by row:

  * a settled row is the only one that gets typed;
  * an ambiguous row (two catalog rows the margin rule cannot separate) is not
    typed and not saved;
  * a row with a route conflict is not typed and not saved, even when the
    matcher is confident;
  * a row with an unsure quantity is not typed and not saved.

    python tools/prove_gates.py
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

# a Windows pipe defaults to cp1252, which cannot hold the Arabic labels: without
# this the first blocked row crashes the tool instead of printing it
for _stream in (sys.stdout, sys.stderr):
    try:
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pharmafly_assistant.automation.base import EntryAborted, invoice_to_payload  # noqa: E402
from pharmafly_assistant.automation.dry_run import DryRunDriver  # noqa: E402
from pharmafly_assistant.automation.keying import NotKeyable  # noqa: E402
from pharmafly_assistant.automation.live_sequence import plan_line_keys  # noqa: E402
from pharmafly_assistant.catalog.store import CatalogItem  # noqa: E402
from pharmafly_assistant.config import MatchingSettings, ValidationSettings  # noqa: E402
from pharmafly_assistant.entry_paths import (BLOCK_LABELS_AR,  # noqa: E402
                                             ENTRY_BLOCKED, ENTRY_EXISTING)
from pharmafly_assistant.matching.matcher import ProductMatcher  # noqa: E402
from pharmafly_assistant.models import (ExtractedField, Invoice, InvoiceItem,  # noqa: E402
                                        MatchResult)
from pharmafly_assistant.validation.rules import validate_invoice  # noqa: E402

# an isolated catalog: hand-written rows, no export, no database file
CATALOG = [
    CatalogItem(id=1, code="90001", name_en="FLAGYL 500MG 20 TAB",
                barcodes=["6221001000019"]),
    # two rows the margin rule cannot separate: the ambiguity case
    CatalogItem(id=2, code="90002", name_en="DEXAPHEN 120ML SYP",
                barcodes=["6221001000026"]),
    CatalogItem(id=3, code="90012", name_en="DEXAPHEN 120ML SYP",
                barcodes=["6221001000033"]),
    # one brand, one dose, a different route: the conflict case
    CatalogItem(id=4, code="90004", name_en="CEFAXONE 1GM AMP IM",
                barcodes=["6221001000040"]),
    # a code in the catalogue and no barcode at all: the code is what is typed
    CatalogItem(id=5, code="90005", name_en="AMOXIL 250MG 12 CAP", barcodes=[]),
    # a row with no code: nothing may be typed in its place
    CatalogItem(id=6, code="", name_en="ZENTEL 400MG 1 TAB", barcodes=[]),
]

# (label, printed name, quantity, tax) - he types خصم and ضريبة himself, so a
# row whose tax cannot be read must block instead of defaulting to zero
CASES = [
    ("settled", "FLAGYL 500MG 20 TAB", 3, 0.0),
    ("ambiguous", "DEXAPHEN 120ML SYP", 2, 0.0),
    ("route conflict", "CEFAXONE 1GM AMP IV", 5, 0.0),
    ("unsure quantity", "FLAGYL 500MG 20 TAB", None, 0.0),
    ("unread tax", "FLAGYL 500MG 20 TAB", 1, None),
    ("code and no barcode", "AMOXIL 250MG 12 CAP", 4, 0.0),
    ("no catalogue code", "ZENTEL 400MG 1 TAB", 6, 0.0),
]


def build() -> list[InvoiceItem]:
    matcher = ProductMatcher(CATALOG, MatchingSettings())
    items: list[InvoiceItem] = []
    for idx, (label, text, qty, tax) in enumerate(CASES, start=1):
        res = matcher.match(text)
        it = InvoiceItem(line_no=idx, raw_name=text, quantity=qty,
                         unit_price=24.0, expiry="11/2027",
                         discount_primary=0.0, tax=tax,
                         match=res)
        it.notes.append(f"case: {label}")
        items.append(it)
    # a row the matcher would call settled but which carries a recorded route
    # conflict: the gate is at the entry layer, so confidence alone never
    # overrides it
    high_conflict = InvoiceItem(
        line_no=len(items) + 1, raw_name="CEFAXONE 1GM AMP IV", quantity=5,
        unit_price=53.60, expiry="11/2027", discount_primary=0.0, tax=0.0,
        match=MatchResult(item_id=4, code="90004", name="CEFAXONE 1GM AMP IM",
                          band="high", score=0.97, barcode_to_type="6221001000040",
                          conflicts=["S4 CEFAXONE 1GM AMP IM: طريق iv مقابل im"]))
    high_conflict.notes.append("case: route conflict at high confidence")
    items.append(high_conflict)
    return items


def invoice(items: list[InvoiceItem]) -> Invoice:
    inv = Invoice()
    inv.invoice_no = ExtractedField(value="SYNTH-1", confidence=1.0)
    inv.invoice_date = ExtractedField(value="2026-12-08", confidence=1.0)
    inv.supplier_name = ExtractedField(value="Synthetic Supplier", confidence=1.0)
    inv.items = items
    return inv


def main() -> int:
    items = build()
    inv = invoice(items)
    report = validate_invoice(inv, ValidationSettings(), today=date(2026, 12, 8))
    payload = invoice_to_payload(inv)

    print(f"{'line':4s} {'case':34s} {'band':7s} {'score':6s} {'path':13s} typed")
    print("-" * 96)
    for it, pl in zip(items, payload["items"]):
        case = next((n.split(": ", 1)[1] for n in it.notes if n.startswith("case: ")), "")
        band = it.match.band if it.match else "-"
        score = f"{it.match.score:.2f}" if it.match else "-"
        print(f"{it.line_no:<4d} {case[:34]:34s} {band:7s} {score:6s} "
              f"{it.entry_path:13s} {pl['typed'] or '-'}")
        for b in it.blockers:
            print(f"     blocked: {BLOCK_LABELS_AR.get(b, b)}")
        for c in (it.match.conflicts if it.match else []):
            print(f"     conflict: {c}")

    print(f"\nvalidation: can_enter={report.can_enter} "
          f"blocking={len(report.blocking)} warnings={len(report.warnings)}")
    for issue in report.blocking:
        print(f"  blocking {issue.code}: line {issue.item_line}")

    print(f"\npayload: existing={payload['existing_items']} new={payload['new_items']} "
          f"blocked={payload['blocked_items']}")

    # what the driver does with it
    driver = DryRunDriver()
    aborted = ""
    try:
        driver.enter_invoice(payload)
    except EntryAborted as exc:
        aborted = str(exc)
    typed = [s["step"] for s in driver.log if s["step"].startswith("type_")]
    refused = [s["step"] for s in driver.log if s["step"].startswith("refuse_blocked")]
    print(f"driver typed: {typed or 'nothing'}")
    print(f"driver refused at: {refused or 'nothing'}  {aborted}")

    ok = True
    # only the settled line may be typed, and only with code + quantity + expiry
    if typed != ["type_code:1", "type_quantity:1", "type_expiry:1"]:
        print("FAIL: something other than the settled row was typed")
        ok = False
    if payload["new_items"] != 0:
        print("FAIL: a blocked row was routed to new item")
        ok = False
    # a blocked row types nothing; a row that is not blocked must carry a code
    for it in items:
        if it.entry_path == ENTRY_BLOCKED and it.typed_values:
            print(f"FAIL: line {it.line_no} was blocked but carried typed values")
            ok = False
        if it.entry_path == ENTRY_EXISTING and not it.typed_values.get("code"):
            print(f"FAIL: line {it.line_no} was entered without a code")
            ok = False
    if not refused:
        print("FAIL: the driver never refused")
        ok = False
    # one row at a time: what the driver would type for a row on its own, and
    # what it refuses. The two cases the code path turns on are named.
    print("\nper-row entry (one synthetic row at a time)")
    print("-" * 96)
    for it in items:
        case = next((n.split(": ", 1)[1] for n in it.notes if n.startswith("case: ")), "")
        one = invoice([it])
        line_driver = DryRunDriver()
        refusal = ""
        try:
            line_driver.enter_invoice(invoice_to_payload(one))
        except EntryAborted as exc:
            refusal = str(exc)
        steps = []
        for rec in line_driver.log:
            if rec["step"].startswith("type_"):
                steps.append(f"{rec['step']}={rec.get('value')}")
            elif rec["step"].startswith("refuse_"):
                steps.append(rec["step"])
        # what the cells would actually receive, converted by the live boundary
        keys = ""
        try:
            code_k, qty_k, expiry_k = plan_line_keys(
                {"path": it.entry_path, "typed": it.typed_values})
            keys = f"keys: {code_k.text} / {qty_k.text} / {expiry_k.text}"
        except NotKeyable as exc:
            keys = f"keys refused ({exc.field}): {exc.message_ar}"
        print(f"line {it.line_no} {case[:34]:34s} {it.entry_path:13s} "
              f"{steps or 'nothing typed'}  {refusal}")
        print(f"     {keys}")

    # the two named cases must behave exactly so
    by_case = {next((n.split(": ", 1)[1] for n in it.notes if n.startswith("case: ")), ""): it
               for it in items}
    no_barcode = by_case.get("code and no barcode")
    if no_barcode is None or no_barcode.entry_path != ENTRY_EXISTING:
        print("FAIL: a row whose item has a code and no barcode was not entered")
        ok = False
    elif no_barcode.typed_values.get("code") != "90005":
        print("FAIL: the code and no barcode row did not carry its code")
        ok = False
    no_code = by_case.get("no catalogue code")
    if no_code is None or no_code.entry_path != ENTRY_BLOCKED:
        print("FAIL: a row whose item has no code was not blocked")
        ok = False
    elif "code_missing" not in no_code.blockers:
        print("FAIL: the no-code row was blocked for another reason")
        ok = False

    # the production boundary, on the two values the cells are strict about
    print("\nlive boundary (plan values to the cells' keys)")
    print("-" * 96)
    for label, plan in (
            ("numeric code, printed expiry",
             {"path": "existing_item",
              "typed": {"code": "90003", "quantity": 3, "expiry": "11/2027"}}),
            ("numeric code, full printed date",
             {"path": "existing_item",
              "typed": {"code": "90003", "quantity": 3, "expiry": "07/07/2028"}}),
            ("non-numeric code",
             {"path": "existing_item",
              "typed": {"code": "A-12", "quantity": 3, "expiry": "11/2027"}}),
            ("no code at all",
             {"path": "existing_item",
              "typed": {"quantity": 3, "expiry": "11/2027"}}),
            ("expiry that is not a month",
             {"path": "existing_item",
              "typed": {"code": "90003", "quantity": 3, "expiry": "00/2027"}}),
            ("blank expiry cell (a supply)",
             {"path": "existing_item",
              "typed": {"code": "90003", "quantity": 3}})):
        try:
            c, q, e = plan_line_keys(plan)
            print(f"{label:34s} keys {c.text} / {q.text} / {e.text}")
        except NotKeyable as exc:
            print(f"{label:34s} refused ({exc.field}) before any key: {exc.reason}")
            if label == "numeric code, printed expiry":
                ok = False     # a valid row must never be refused here

    # a supply: no expiry, because his rule says supplies are entered without
    # one, and a person confirms the class rather than the name guessing it
    print("\nsupplies (his rule: medicines with expiry, supplies without)")
    print("-" * 96)
    supply = InvoiceItem(line_no=90, raw_name="SHAMPOO HERBAL 250ML",
                         quantity=2, unit_price=20.0, expiry=None,
                         discount_primary=0.0, tax=0.0,
                         match=MatchResult(item_id=8, code="90008",
                                           name="SHAMPOO HERBAL 250ML",
                                           band="high", score=0.95))
    print(f"supply candidate: {supply.supply_candidate}, "
          f"expiry required: {supply.expiry_required}, "
          f"path: {supply.entry_path}, blockers: {supply.blockers}")
    supply.supply_override = True
    print(f"after a person confirms it: expiry required: {supply.expiry_required}, "
          f"path: {supply.entry_path}, typed: {supply.typed_values}")
    supply_driver = DryRunDriver()
    supply_driver.enter_invoice({"supplier": "S", "invoice_no": "1",
                                 "invoice_date": "",
                                 "items": [{"path": supply.entry_path, "line": 1,
                                            "typed": supply.typed_values}]})
    print("dry run steps: " + " ".join(
        s["step"] for s in supply_driver.log if s["step"].startswith(("type_", "skip_"))))

    print("\nRESULT:", "gates hold" if ok else "GATES BROKEN")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
