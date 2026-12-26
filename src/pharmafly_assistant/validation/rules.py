"""Validation rules (module 9). Blocking issues stop entry; warnings do not."""
from __future__ import annotations

from datetime import date
from typing import Optional

from ..config import ValidationSettings
from ..entry_paths import BLOCK_LABELS_AR, ENTRY_BLOCKED, ENTRY_NEW
from ..models import Invoice, InvoiceItem, ValidationIssue, ValidationReport


def _line_total(item: InvoiceItem) -> Optional[float]:
    if item.quantity is None or item.unit_price is None:
        return None
    gross = item.quantity * item.unit_price
    disc = (item.discount_primary or 0.0) + (item.discount_extra or 0.0)
    tax = item.tax or 0.0
    return round(gross - disc + tax, 2)


def validate_invoice(invoice: Invoice, settings: ValidationSettings,
                     today: Optional[date] = None) -> ValidationReport:
    rep = ValidationReport()
    today = today or date.today()
    add = rep.issues.append

    if not invoice.invoice_no.value:
        note = (invoice.invoice_no.note or "").strip()
        if note.startswith("read as "):
            # the program did read something; it read more than one thing. Show
            # him what it saw instead of a flat "unreadable".
            add(ValidationIssue("invoice_no_unsettled", "blocking",
                                "رقم الفاتورة غير مؤكد: قُرئ " + note[len("read as "):]
                                + " - اكتبه بيدك",
                                "supplier invoice number read more than one way",
                                "invoice", field="invoice_no"))
        else:
            add(ValidationIssue("invoice_no_missing", "blocking",
                                "رقم فاتورة المورد غير مقروء - لا يمكن الإدخال بدونه",
                                "supplier invoice number missing", "invoice",
                                field="invoice_no"))
    if not invoice.invoice_date.value:
        add(ValidationIssue("invoice_date_missing", "blocking",
                            "تاريخ الفاتورة غير مقروء",
                            "invoice date missing", "invoice",
                            field="invoice_date"))
    if not invoice.supplier_name.value:
        note = (invoice.supplier_name.note or "").strip()
        if note.startswith("read as "):
            add(ValidationIssue("supplier_unsettled", "blocking",
                                "اسم المورد غير مؤكد: قُرئ " + note[len("read as "):]
                                + " - اختره بيدك",
                                "supplier name read but not settled", "invoice",
                                field="supplier_name"))
        else:
            add(ValidationIssue("supplier_missing", "blocking",
                                "اسم المورد غير محدد - يجب اختياره قبل الإدخال",
                                "supplier missing", "invoice", field="supplier_name"))
    if not invoice.items:
        add(ValidationIssue("no_items", "blocking",
                            "لم يتم استخراج أي صنف من الفاتورة",
                            "no items extracted", "invoice"))

    seen_names: dict[str, int] = {}
    computed = 0.0
    computed_lines = 0
    for item in invoice.items:
        line = item.line_no
        path = item.entry_path
        if item.quantity is None or item.quantity <= 0:
            add(ValidationIssue("qty_invalid", "blocking",
                                f"سطر {line}: الكمية غير مقروءة أو غير صحيحة",
                                "invalid quantity", "item", line, "quantity"))
        # the price is only ours to supply for a new item: for an existing item
        # Pharma Fly fills it from the quantity and the price set before
        if path == ENTRY_NEW:
            if item.unit_price is None or item.unit_price <= 0:
                add(ValidationIssue("new_item_price_missing", "blocking",
                                    f"سطر {line}: صنف جديد - سعر الشراء مطلوب قبل الإدخال",
                                    "new item without a purchase price", "item", line,
                                    "unit_price"))
            if not item.barcode:
                add(ValidationIssue("new_item_barcode_missing", "warning",
                                    f"سطر {line}: صنف جديد بدون باركود - أكّد الباركود أو امسحه",
                                    "new item without a barcode", "item", line, "barcode"))
        elif item.unit_price is None:
            add(ValidationIssue("price_not_printed", "info",
                                f"سطر {line}: السعر غير مطبوع - Pharma Fly سيحسبه من الكمية",
                                "price not printed; Pharma Fly computes it", "item", line,
                                "unit_price"))
        elif item.unit_price <= 0:
            add(ValidationIssue("price_invalid", "warning",
                                f"سطر {line}: سعر الشراء المطبوع غير صحيح - راجع الخانة",
                                "invalid printed unit price", "item", line, "unit_price"))
        if item.match and item.match.barcode_conflict:
            add(ValidationIssue("barcode_conflict", "warning",
                                f"سطر {line}: الباركود {item.match.barcode_conflict} مسجل على صنف آخر - لم يُضف",
                                "barcode already on another item", "item", line,
                                "barcode"))
        if item.discount_primary is not None and item.unit_price is not None \
                and item.discount_primary > item.unit_price:
            add(ValidationIssue("discount_gt_price", "warning",
                                f"سطر {line}: الخصم أكبر من السعر - راجع الخانة",
                                "discount greater than price", "item", line,
                                "discount_primary"))
        if item.expiry:
            try:
                exp = date.fromisoformat(item.expiry)
                if exp < today:
                    add(ValidationIssue("expiry_past", "warning",
                                        f"سطر {line}: تاريخ الصلاحية {item.expiry} منتهي",
                                        "expiry in the past", "item", line, "expiry"))
                elif exp.year - today.year > settings.max_future_expiry_years:
                    add(ValidationIssue("expiry_far", "warning",
                                        f"سطر {line}: تاريخ صلاحية بعيد جدًا ({item.expiry})",
                                        "expiry far in the future", "item", line, "expiry"))
            except ValueError:
                add(ValidationIssue("expiry_bad", "warning",
                                    f"سطر {line}: تاريخ صلاحية غير صالح",
                                    "bad expiry", "item", line, "expiry"))
        # A row that is not settled cannot be typed and cannot be saved, and
        # it does not fall through to "create a new item": that is a separate
        # decision a human makes after looking at the line.
        if path == ENTRY_BLOCKED:
            labels = [BLOCK_LABELS_AR.get(b, b) for b in item.blockers]
            add(ValidationIssue("row_blocked", "blocking",
                                f"سطر {line}: محجوب - {'؛ '.join(labels)}",
                                "row blocked: " + ", ".join(item.blockers),
                                "item", line))
            if item.match is not None:
                for c in item.match.conflicts[:3]:
                    add(ValidationIssue("attribute_conflict", "blocking",
                                        f"سطر {line}: تعارض - {c}",
                                        "attribute conflict: " + c, "item", line))
                if item.match.suggested_code and item.match.band != "high":
                    add(ValidationIssue("candidate_offered", "info",
                                        f"سطر {line}: أقرب صنف {item.match.suggested_code} "
                                        f"{item.match.suggested_name} ({item.match.score:.2f}) - "
                                        f"اختره أو أنشئ صنفًا جديدًا صراحة",
                                        "candidate offered; pick it or create a new item",
                                        "item", line))

        key = (item.raw_name or "").strip().lower()
        if key:
            seen_names[key] = seen_names.get(key, 0) + 1
            if seen_names[key] == 2:
                add(ValidationIssue("duplicate_item", "warning",
                                    f"سطر {line}: الصنف مكرر في نفس الفاتورة",
                                    "duplicate item in invoice", "item", line))

        lt = _line_total(item)
        if lt is not None:
            computed += lt
            computed_lines += 1
            if item.line_total is not None:
                diff = abs(lt - item.line_total)
                tol = max(settings.total_tolerance_abs, abs(item.line_total) * settings.total_tolerance_pct)
                if diff > tol:
                    add(ValidationIssue("line_total_mismatch", "warning",
                                        f"سطر {line}: الإجمالي المطبوع {item.line_total} "
                                        f"والمحسوب {lt} (فرق {diff:.2f})",
                                        "line total mismatch", "item", line, "line_total"))

    rep.computed_total = round(computed, 2) if computed_lines else None
    printed = invoice.grand_total.value
    if printed is None:
        printed = invoice.subtotal.value
    rep.printed_total = printed
    if printed is not None and rep.computed_total is not None:
        diff = round(rep.computed_total - printed, 2)
        rep.total_difference = diff
        tol = max(settings.total_tolerance_abs, abs(printed) * settings.total_tolerance_pct)
        if abs(diff) > tol:
            add(ValidationIssue("total_mismatch", "warning",
                                f"إجمالي الأصناف {rep.computed_total} يختلف عن إجمالي الفاتورة "
                                f"{printed} بفرق {diff}. لن يتم تعديل أي سعر تلقائيًا.",
                                "invoice total mismatch", "invoice"))
    return rep
