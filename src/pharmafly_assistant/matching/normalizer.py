"""Name normalisation for matching (display text is never modified)."""
from __future__ import annotations

import re

from ..parsing.normalize import normalize_arabic

_NOISE = [
    "pharma", "pharmaceutical", "pharmaceuticals", "co", "company", "ltd",
    "egypt", "for", "trade", "distribution", "import", "export",
    "شركة", "للتجارة", "التوزيع", "للادوية", "الادوية", "ش.م.م", "مصر",
]
_PUNCT = re.compile(r"[^\w\u0600-\u06FF]+", re.UNICODE)


def normalize_name(text: str) -> str:
    t = normalize_arabic(text).lower()
    t = _PUNCT.sub(" ", t)
    tokens = [w for w in t.split() if w and w not in _NOISE]
    return " ".join(tokens)


def tokens(text: str) -> set[str]:
    return set(normalize_name(text).split())
