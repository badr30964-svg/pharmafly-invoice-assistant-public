"""Pull drug attributes out of a printed item name.

Nothing here decides a match on its own - these attributes act as hard
constraints so that "600 MG" can never match "200 MG".

Two things matter for the Egyptian invoices this was built against:

* the dose is printed in Arabic on half of them ("1 جرام", "8 مجم"), so the
  unit vocabulary has to cover both scripts and map onto one canonical unit,
  otherwise the dose gate never fires on an Arabic line and four different
  strengths of the same brand look identical;
* Latin form words are matched on word boundaries. Substring matching made
  "SHAMPOO" contain "AMP", which handed a hair shampoo the ampoule bonus on an
  ampoule invoice.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, Optional

from ..parsing.normalize import normalize_arabic, to_ascii_digits

UNITS = r"(mg/ml|mg/5ml|mcg|ug|mg|gm|gram|grams|gr|g|ml|cc|iu|i\.u|%)"

# every spelling of a unit maps to one canonical unit, so "1GM" in the catalog
# and "1 جرام" on the invoice compare as the same dose
UNIT_CANON: Dict[str, str] = {
    "mg": "mg", "mcg": "mcg", "ug": "mcg",
    "g": "g", "gm": "g", "gram": "g", "grams": "g", "gr": "g",
    "ml": "ml", "cc": "ml", "mg/ml": "mg/ml", "mg/5ml": "mg/5ml",
    "iu": "iu", "i.u": "iu", "%": "%",
}

# Arabic unit words, longest first so "مليجرام" wins over "مجم" and "مللي"
# over "مل". The lookahead stops a match in the middle of a longer word.
_AR_UNITS = [
    ("مليجرام", "mg"), ("مجم", "mg"), ("جرام", "g"), ("غرام", "g"),
    ("جم", "g"), ("مليلتر", "ml"), ("مللي", "ml"), ("مللى", "ml"),
    ("سيسي", "ml"), ("مل", "ml"), ("كجم", "g"), ("وحدة دولية", "iu"),
]
_AR_UNIT_RX = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*("
    + "|".join(re.escape(w) for w, _ in _AR_UNITS)
    + r")(?![\u0600-\u06FF])")
_AR_UNIT_MAP = dict(_AR_UNITS)

FORMS = {
    "tablet": ["tablet", "tablets", "tab", "tabs", "اقراص", "قرص", "أقراص"],
    "capsule": ["capsule", "capsules", "cap", "caps", "كبسولات", "كبسولة", "برشام"],
    "syrup": ["syrup", "syp", "syr", "شراب", "شرب"],
    "suspension": ["suspension", "susp", "معلق", "معلقة"],
    "sachet": ["sachet", "sachets", "اكياس", "كيس", "أكياس"],
    "cream": ["cream", "كريم", "مرهم كريم"],
    "ointment": ["ointment", "مرهم"],
    "drops": ["drops", "drop", "قطرة", "قطر", "نقط"],
    "ampoule": ["ampoule", "ampoules", "amp", "امبول", "أمبول", "امبولات"],
    "vial": ["vial", "vials", "فيال", "فيالة"],
    "suppository": ["suppository", "supp", "لبوس", "تحاميل"],
    "spray": ["spray", "بخاخ", "سبراي"],
    "inhaler": ["inhaler", "بخاخة", "استنشاق"],
    "gel": ["gel", "جل"],
    "lotion": ["lotion", "لوشن"],
    "solution": ["solution", "sol", "محلول"],
    "powder": ["powder", "sachet powder", "بودرة", "مسحوق"],
    "infusion": ["infusion", "محلول وريد"],
    "device": ["device", "جهاز", "مقياس"],
}

# two form words in the same family are the same kind of product, so a
# mismatch inside a family is not disqualifying - an ampoule and a vial are
# both an injectable, and suppliers print them interchangeably. A mismatch
# across families still is: an ampoule is never a cream.
FORM_FAMILY = {
    "tablet": "oral_solid", "capsule": "oral_solid", "sachet": "oral_solid",
    "powder": "oral_solid", "suppository": "rectal",
    "syrup": "oral_liquid", "suspension": "oral_liquid",
    "cream": "topical", "ointment": "topical", "gel": "topical",
    "lotion": "topical", "spray": "topical",
    "ampoule": "injectable", "vial": "injectable", "infusion": "injectable",
    "drops": "liquid", "solution": "liquid",
    "inhaler": "inhaled", "device": "device",
}

# administration route, which suppliers print in place of a form word
ROUTES = {
    "im": ["عضل", "عضلى", "عضلي", "عضلية", "عضليه", "im"],
    "iv": ["وريدى", "وريدي", "وريد", "iv"],
}

PACK_RE = [
    re.compile(r"(\d+)\s*(?:x\s*(\d+))?\s*(tab|tabs|tablets|cap|caps|capsules|"
               r"amp|ampoules|sachet|sachets|قرص|اقراص|كبسول|امبول|كيس|اكياس)",
               re.IGNORECASE),
    re.compile(r"(\d+)\s*(?:ml|gm|g)\b", re.IGNORECASE),
    re.compile(r"(\d+)\s*'?s\b", re.IGNORECASE),
]


def _latin_form_rx(words: list[str]) -> Optional[re.Pattern]:
    latin = [w for w in words if w.isascii()]
    if not latin:
        return None
    return re.compile(r"(?<![a-z])(" + "|".join(re.escape(w) for w in latin)
                      + r")(?![a-z])", re.IGNORECASE)


_LATIN_FORM_RX = {form: _latin_form_rx(words) for form, words in FORMS.items()}
_LATIN_ROUTE_RX = {route: _latin_form_rx(words) for route, words in ROUTES.items()}


def _arabic_words(words: list[str]) -> list[str]:
    return [normalize_arabic(w) for w in words if not w.isascii()]


_AR_FORM_WORDS = {form: _arabic_words(words) for form, words in FORMS.items()}
_AR_ROUTE_WORDS = {route: _arabic_words(words) for route, words in ROUTES.items()}


@dataclass
class Attributes:
    strength_value: Optional[float] = None
    strength_unit: str = ""
    form: str = ""
    pack_size: Optional[int] = None
    pack_unit: str = ""
    route: str = ""

    @property
    def form_family(self) -> str:
        return FORM_FAMILY.get(self.form, "")

    def key(self) -> tuple:
        return (self.strength_value, self.strength_unit, self.form,
                self.pack_size, self.route)


def _strength(raw: str) -> tuple[Optional[float], str]:
    low = raw.lower()
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*" + UNITS + r"(?![a-z0-9])", low)
    if m:
        unit = UNIT_CANON.get(m.group(2).lower(), m.group(2).lower())
        return float(m.group(1).replace(",", ".")), unit
    norm_ar = normalize_arabic(raw)
    m = _AR_UNIT_RX.search(norm_ar)
    if m:
        return float(m.group(1).replace(",", ".")), _AR_UNIT_MAP[m.group(2)]
    return None, ""


def _form(raw: str) -> str:
    low = raw.lower()
    norm_ar = normalize_arabic(raw)
    for form in FORMS:
        rx = _LATIN_FORM_RX.get(form)
        if rx is not None and rx.search(low):
            return form
        if any(w and w in norm_ar for w in _AR_FORM_WORDS[form]):
            return form
    return ""


def _route(raw: str) -> str:
    low = raw.lower()
    norm_ar = normalize_arabic(raw)
    for route in ROUTES:
        rx = _LATIN_ROUTE_RX.get(route)
        if rx is not None and rx.search(low):
            return route
        if any(w and w in norm_ar for w in _AR_ROUTE_WORDS[route]):
            return route
    return ""


def extract(name: str) -> Attributes:
    if not name:
        return Attributes()
    raw = to_ascii_digits(name)
    attrs = Attributes()
    attrs.strength_value, attrs.strength_unit = _strength(raw)
    attrs.form = _form(raw)
    attrs.route = _route(raw)

    low = raw.lower()
    norm_ar = normalize_arabic(raw)
    for rx in PACK_RE:
        pm = rx.search(low) or rx.search(norm_ar)
        if pm:
            try:
                attrs.pack_size = int(pm.group(1))
                groups = [g for g in pm.groups() if g]
                attrs.pack_unit = groups[-1].lower() if len(groups) > 1 else ""
            except (TypeError, ValueError):
                pass
            break
    return attrs
