"""Arabic to Latin transliteration, for matching Arabic invoices to a Latin catalog.

Pharma Fly's catalog is mostly Latin; one supplier prints Latin and another
prints Arabic, so a name similarity that compares scripts scores zero. This
module turns an Arabic name into a Latin skeleton that can be compared with the
catalog name. It is for matching only: nothing here rewrites a name that is
shown to a person.
"""
from __future__ import annotations

import re

from ..parsing.normalize import to_ascii_digits

_MAP = {
    "ا": "a", "أ": "a", "إ": "a", "آ": "a", "ٱ": "a",
    "ب": "b", "ت": "t", "ث": "th", "ج": "j", "ح": "h", "خ": "kh",
    "د": "d", "ذ": "dh", "ر": "r", "ز": "z", "س": "s", "ش": "sh",
    "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "ع": "a", "غ": "gh",
    "ف": "f", "ق": "q", "ك": "k", "ل": "l", "م": "m", "ن": "n",
    "ه": "h", "و": "w", "ي": "y", "ى": "a", "ة": "a", "ء": "",
    "ئ": "e", "ؤ": "o", "پ": "p", "ڤ": "v", "چ": "ch", "گ": "g",
    "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4",
    "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9",
}
_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670\u06D6-\u06ED]")
_ARABIC_RUN = re.compile(r"[\u0600-\u06FF]+")
_VOWELS = re.compile(r"[aeiouy]")

# fold the spellings that differ between the two scripts
_FOLD = [
    ("ph", "f"), ("ck", "k"), ("cq", "k"), ("qu", "kw"), ("q", "k"),
    # soft c is an s sound, and Egyptian drug names spell it that way:
    # CEFAXONE is printed سيفاكسون, while KENACOMB keeps its hard k
    ("ce", "se"), ("ci", "si"), ("cy", "sy"),
    ("c", "k"), ("x", "ks"), ("z", "s"), ("dh", "d"), ("th", "t"),
    ("sh", "s"), ("gh", "g"), ("kh", "k"), ("w", "u"), ("y", "i"),
]


def transliterate(text: str) -> str:
    """Arabic letters to Latin ones; Latin text is passed through."""
    if not text:
        return ""
    out = []
    for ch in _DIACRITICS.sub("", to_ascii_digits(text)):
        out.append(_MAP.get(ch, ch))
    return "".join(out)


def skeleton(text: str) -> str:
    """Consonant skeleton used for the cross-script comparison.

    KENACOMB and كيناكومب differ in every vowel and in how the k/c and s/z
    sounds are spelled, so the comparison drops vowels and folds the
    equivalents; what is left is the part the two spellings agree on.
    """
    if not text:
        return ""
    t = transliterate(text).lower()
    t = re.sub(r"[^a-z0-9]+", "", t)
    for a, b in _FOLD:
        t = t.replace(a, b)
    t = re.sub(r"(.)\1+", r"\1", t)      # doubled letters carry no information
    return _VOWELS.sub("", t)


def has_arabic(text: str) -> bool:
    return bool(_ARABIC_RUN.search(text or ""))
