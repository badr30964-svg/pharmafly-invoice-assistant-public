"""Is this line a medicine, a supply, or something nobody has classified?

Ahmed's rule, from his own workflow (memory: pharma-fly, Dec 8 2026):
medicines are entered with an expiry date; supplies such as creams, oils and
shampoo are entered without one, and the expiry cell is left blank.

Pharma Fly holds that distinction as the item's category, set on the item card
(medicine vs supplies). The catalogue export he gave us has no category column,
so the category is not available to the program: it has to be inferred, or it
has to be decided by a person.

This module keeps that inference narrow and admits when it cannot make it:

  * a name that carries a supply word and no medicine signal is a supply;
  * a name with a dose form or a strength is a medicine;
  * anything else is unknown, and unknown is treated as a medicine: the expiry
    is required, and the row stops rather than being entered with a blank cell.

A person can settle a line in the review window (`supply_override`), and that
decision is recorded like every other human edit. Nothing here ever invents a
date: the only two answers are "this date" or "no expiry, because a human said
so or the name is plainly a supply".
"""
from __future__ import annotations

import re

CLASS_MEDICINE = "medicine"
CLASS_SUPPLY = "supply"
CLASS_UNKNOWN = "unknown"

# words that make a line a supply on their own, in either script
SUPPLY_WORDS = (
    "shampoo", "cream", "oil", "lotion", "soap", "dressing", "cotton",
    "gauze", "plaster", "bandage", "wipe", "sanitizer", "disinfectant",
    "شامبو", "كريم", "زيت", "لوشن", "صابون", "ضماد", "قطن", "شاش", "لاصق",
    "مطهر", "مناديل",
)

# a dose form or a strength means a medicine, whatever else the name says:
# BETNOVATE CREAM is a cream and a medicine
MEDICINE_WORDS = (
    "tab", "tabs", "tablet", "cap", "caps", "capsule", "syr", "syrup",
    "amp", "ampoule", "vial", "inj", "injection", "supp", "suppository",
    "drops", "dps", "sachet", "susp", "suspension", "ointment", "oint",
    "spray", "inhaler", "solution", "soln", "saline", "serum",
    "قرص", "اقراص", "كبسول", "شراب", "امبول", "فيال", "حقن", "لبوس",
    "قطرة", "قطرات", "اكياس", "معلق", "مرهم", "بخاخ", "محلول", "محلول ملح",
)

# 500MG, 1GM, 5IU, 0.5%: a dose, not a volume. 250ML on a shampoo is a bottle
# size, so a plain volume is not a medicine signal on its own.
STRENGTH_RE = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:(?:mg|gm|iu|mcg)\b|%|جم|مجم)", re.IGNORECASE)


def _has_word(text: str, words) -> bool:
    low = text.lower()
    for word in words:
        if word.isascii():
            if re.search(r"\b" + re.escape(word) + r"\b", low):
                return True
        elif word in low:
            return True
    return False


def classify(name_en: str = "", name_ar: str = "", form: str = "",
             strength: str = "") -> str:
    """medicine, supply, or unknown, from the name and whatever else we hold."""
    text = " ".join(p for p in (name_en or "", name_ar or "", form or "") if p)
    if not text.strip():
        return CLASS_UNKNOWN
    medicine = _has_word(text, MEDICINE_WORDS) or bool(
        STRENGTH_RE.search(text) or (strength or "").strip())
    supply = _has_word(text, SUPPLY_WORDS)
    if medicine:
        return CLASS_MEDICINE
    if supply:
        return CLASS_SUPPLY
    return CLASS_UNKNOWN


def classify_item(item, match=None) -> str:
    """The class of one invoice line, from the matched item when there is one."""
    source = match if match is not None else getattr(item, "match", None)
    if source is not None and getattr(source, "name", ""):
        return classify(source.name, form=getattr(source, "form", "") or "",
                        strength=getattr(source, "strength", "") or "")
    return classify(getattr(item, "raw_name", "") or "",
                    getattr(item, "name_en", "") or "")


def supply_candidate(item, match=None) -> bool:
    """The name reads like a supply, so a person may confirm it as one.

    This is evidence for the review window, never a decision: a name alone
    cannot tell BETNOVATE CREAM, a medicine, from a moisturising cream, so the
    program asks instead of assuming.
    """
    return classify_item(item, match) == CLASS_SUPPLY


def expiry_required(item, match=None) -> bool:
    """True unless a person confirmed this line as a supply.

    An unclassified line needs an expiry and a missing one stops it. The
    classifier can only offer the question; it never answers it.
    """
    return not getattr(item, "supply_override", False)
