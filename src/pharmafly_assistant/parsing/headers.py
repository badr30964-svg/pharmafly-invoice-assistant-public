"""Header vocabulary for Egyptian / Arabic pharmacy invoices.

These are labels seen on real supplier invoices (Ibn Sina, Al-Dawleya and the
two Arabic suppliers photographed in the pharmacy). They are only used to
recognise a printed column heading; nothing here claims Pharma Fly field names.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

COLUMN_SYNONYMS: Dict[str, List[str]] = {
    "code": ["كود الصنف", "كود", "رقم الصنف", "الكود", "item code", "code",
             "item no", "product code"],
    "name": ["اسم الصنف", "الصنف", "البيان", "اسم المنتج", "الاسم", "اسم",
             "item", "description", "product", "product name", "item name",
             "الاصناف", "اسم الدواء"],
    "qty": ["الكمية", "كمية", "العدد", "qty", "quantity", "quant"],
    "qty_total": ["اجمالي الكمية", "اجمالى الكمية", "اجمالي الكميه",
                  "اجمالى الكميه", "اجمالي الكمية المطلوبة", "total qty",
                  "total quantity"],
    "units": ["الوحدات", "الاجزاء", "أجزاء", "units", "unit"],
    "bonus": ["البونص", "بونص", "مجانا", "هدية", "bonus", "free"],
    "unit_price": ["سعر الشراء", "سعر الصيدلي", "سعر الصيدلى", "السعر", "سعر",
                   "price", "unit price", "cost", "purchase price",
                   "سعر التكلفة", "سعر الشركة", "سعر الشركه"],
    "sell_price": ["سعر الجمهور", "سعر البيع", "public price", "sell price",
                   "retail price"],
    "discount": ["الخصم", "خصم", "خصم الصيدلي", "خصم الصيدلى", "discount",
                 "disc", "الخصم الاساسي", "خصم الصيدلى الموزع", "نسبة الخصم",
                 "نسبه الخصم", "ن. الخصم"],
    "discount_extra": ["خصم اضافي", "الخصم الاضافي", "extra discount",
                       "additional discount", "خصم موزع"],
    "tax": ["الضريبة", "ضريبة", "tax", "vat"],
    "batch": ["رقم التشغيلة", "التشغيلة", "batch", "batch no", "lot", "lot no",
              "رقم التشغيله"],
    "expiry": ["الصلاحية", "تاريخ الصلاحية", "صلاحية", "expiry", "exp",
               "expiry date", "الانتهاء", "تاريخ الانتهاء", "ن. الصلاحية",
               "ن الصلاحية"],
    "total": ["الاجمالي", "اجمالي", "الاجمالى", "القيمة", "total", "amount",
              "صافي", "net", "الاجمالي الصافي", "قيمة البيع بعد الخصم",
              "قيمه البيع بعد الخصم"],
    "supplier": ["الصنف المورد", "المورد", "المصنع", "supplier", "manufacturer",
                 "الشركة", "اسم المورد"],
    "strength": ["التركيز", "strength"],
    # التكلفة is the line cost on the printed grid, not a unit price, so it gets
    # its own key and is deliberately absent from the field map: naming it stops
    # it reading as an unknown column, and nothing may set a price from it
    "cost": ["التكلفة", "تكلفة", "قيمة التكلفة", "line cost", "total cost"],
}

def _load_vocabulary() -> Dict[str, List[str]]:
    """Read the editable vocabulary file, merged over the built-in list.

    The file is the extension point: a new supplier's heading is added there
    without touching code. If it is missing or broken, the built-ins stand.
    """
    merged = {k: list(v) for k, v in COLUMN_SYNONYMS.items()}
    for candidate in (Path(__file__).resolve().parents[3] / "data" / "column_vocabulary.json",
                      Path.cwd() / "data" / "column_vocabulary.json"):
        try:
            if not candidate.exists():
                continue
            data = json.loads(candidate.read_text(encoding="utf-8"))
        except Exception:
            continue
        for key, labels in data.items():
            if key.startswith("_") or not isinstance(labels, list):
                continue
            merged.setdefault(key, [])
            for label in labels:
                if label not in merged[key]:
                    merged[key].append(label)
        break
    return merged


COLUMN_SYNONYMS = _load_vocabulary()

HEADER_LABELS: Dict[str, List[str]] = {
    "invoice_no": ["رقم الفاتورة", "فاتورة رقم", "رقم فاتورة المورد",
                   "invoice no", "invoice number", "inv no", "bill no"],
    "invoice_date": ["تاريخ الفاتورة", "التاريخ", "date", "invoice date"],
    "supplier_name": ["اسم المورد", "المورد", "supplier", "vendor", "الموزع"],
    "supplier_code": ["كود المورد", "كود العميل", "رقم المورد", "supplier code",
                      "customer code", "account"],
    "grand_total": ["اجمالي الفاتورة", "الاجمالي", "الاجمالى", "grand total",
                    "total amount", "صافي الفاتورة", "net total"],
    "subtotal": ["الاجمالي قبل الضريبة", "المجموع", "subtotal", "sub total"],
    "tax_total": ["اجمالي الضريبة", "total tax", "vat total"],
    "discount_total": ["اجمالي الخصم", "total discount"],
    "extra_costs": ["مصاريف", "تكاليف اضافية", "شحن", "extra", "charges",
                    "delivery"],
}

FOOTER_MARKERS = ["الاجمالي", "اجمالي", "المجموع", "total", "خصم", "ضريبة",
                  "صافي", "توقيع", "signature", "عدد اصناف", "عدد الأصناف",
                  "كرتونة", "شنة", "علبة", "دولاب"]
