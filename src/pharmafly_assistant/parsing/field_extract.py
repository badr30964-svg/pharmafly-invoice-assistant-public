"""Invoice-level fields: supplier, number, date, totals.

The label is found in the OCR tokens, then the nearest value token is taken.
A field with no readable value stays empty and says so - the brief forbids
guessing a number or a date.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence

from ..models import ExtractedField, SourceRef
from ..ports.ocr import OcrToken
from .headers import HEADER_LABELS
from .normalize import clean_text, normalize_arabic, parse_date, parse_number, to_ascii_digits
from .table_detect import TableLayout


def _label_key(text: str) -> Optional[str]:
    norm = normalize_arabic(text)
    if not norm:
        return None
    best = (0, "")
    for key, labels in HEADER_LABELS.items():
        for lab in labels:
            ln = normalize_arabic(lab)
            if ln and (ln == norm or ln in norm):
                if len(ln) > best[0]:
                    best = (len(ln), key)
    return best[1] or None


def _neighbour_value(label: OcrToken, tokens: Sequence[OcrToken]) -> Optional[OcrToken]:
    best: Optional[OcrToken] = None
    best_d = 1e9
    for t in tokens:
        if t is label:
            continue
        dy = abs(t.cy - label.cy)
        if dy > label.height * 1.6:
            continue
        dx = abs(t.cx - label.cx)
        if dx < 4:
            continue
        d = dx + dy * 3
        if d < best_d:
            best_d, best = d, t
    return best


def _make(value, conf: float, tok: Optional[OcrToken], note: str = "") -> ExtractedField:
    src = SourceRef(bbox=list(tok.bbox) if tok else None,
                    confidence=tok.confidence if tok else None,
                    raw_text=tok.text if tok else "")
    return ExtractedField(value=value, confidence=conf, source=src, note=note)


def extract_header(tokens: Sequence[OcrToken],
                   layout: Optional[TableLayout] = None) -> Dict[str, ExtractedField]:
    """Extract invoice header fields from the tokens above the item table."""
    header_limit = layout.header_row.y0 if (layout and layout.header_row) else 1e9
    zone = [t for t in tokens if t.cy <= header_limit]
    out: Dict[str, ExtractedField] = {}

    by_key: Dict[str, List[OcrToken]] = {}
    for t in zone:
        k = _label_key(t.text)
        if k:
            by_key.setdefault(k, []).append(t)

    for key, labels in by_key.items():
        label = labels[0]
        val = _neighbour_value(label, zone)
        if val is None:
            out[key] = _make(None, 0.0, label, "لم يتم العثور على قيمة قريبة من العنوان")
            continue
        raw = clean_text(val.text)
        if key in ("grand_total", "subtotal", "tax_total", "discount_total",
                   "extra_costs"):
            num = parse_number(raw)
            out[key] = _make(num, val.confidence, val,
                             "" if num is not None else f"قيمة غير رقمية: {raw}")
        elif key == "invoice_date":
            dt, reason = parse_date(raw)
            out[key] = _make(dt.isoformat() if dt else None, val.confidence, val,
                             "" if dt else f"تاريخ غير مفهوم: {raw} ({reason})")
        else:
            out[key] = _make(raw, val.confidence, val)

    # invoice number fallback: a long digit run near the top of the page
    if "invoice_no" not in out or not out["invoice_no"].value:
        for t in zone:
            digits = re.sub(r"\D", "", to_ascii_digits(t.text))
            if 4 <= len(digits) <= 12:
                out["invoice_no"] = _make(digits, t.confidence * 0.8, t,
                                          "رقم مرشح من أعلى الصفحة، يحتاج تأكيد")
                break
    return out
