"""Arabic/English text and number normalisation.

Every value that reaches the model goes through here first, because pharmacy
invoices mix Arabic-Indic digits, Western digits, "." and "," as decimal
separators, and three or four different date layouts.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from typing import Optional, Tuple

ARABIC_INDIC = "٠١٢٣٤٥٦٧٨٩"
EXTENDED_ARABIC_INDIC = "۰۱۲۳۴۵۶۷۸۹"
_DIGIT_MAP = {ord(a): str(i) for i, a in enumerate(ARABIC_INDIC)}
_DIGIT_MAP.update({ord(a): str(i) for i, a in enumerate(EXTENDED_ARABIC_INDIC)})

_TASHKEEL = re.compile(r"[\u0617-\u061A\u064B-\u0652\u0670\u06D6-\u06ED]")
_TATWEEL = "\u0640"

ARABIC_MONTHS = {
    "يناير": 1, "فبراير": 2, "مارس": 3, "ابريل": 4, "أبريل": 4, "مايو": 5,
    "يونيو": 6, "يونيه": 6, "يوليو": 7, "يوليه": 7, "اغسطس": 8, "أغسطس": 8,
    "سبتمبر": 9, "اكتوبر": 10, "أكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7,
    "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}


def to_ascii_digits(text: str) -> str:
    """Convert Arabic-Indic / Persian digits to ASCII digits."""
    if not text:
        return ""
    return text.translate(_DIGIT_MAP)


def strip_control(text: str) -> str:
    """Remove bidi control characters that OCR engines like to emit."""
    if not text:
        return ""
    return "".join(ch for ch in text
                   if unicodedata.category(ch) not in {"Cf", "Cc"} or ch in "\n\t")


def normalize_arabic(text: str, keep_diacritics: bool = False) -> str:
    """Normalise Arabic for comparison only - never for display."""
    if not text:
        return ""
    t = to_ascii_digits(strip_control(text))
    if not keep_diacritics:
        t = _TASHKEEL.sub("", t)
    t = t.replace(_TATWEEL, "")
    t = re.sub("[إأآٱ]", "ا", t)
    t = t.replace("ى", "ي").replace("ئ", "ي").replace("ؤ", "و")
    t = t.replace("ة", "ه")
    t = re.sub(r"\s+", " ", t).strip()
    return t


def arabic_ratio(text: str) -> float:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    ar = sum(1 for c in letters if "\u0600" <= c <= "\u06FF")
    return ar / len(letters)


def fix_arabic_reversal(text: str, threshold: float = 0.5) -> str:
    """PaddleOCR returns Arabic in visual order (letters reversed).

    Reversing a mostly-Arabic string puts it back in logical order. Mixed
    strings are left alone because reversing them would scramble the Latin part.
    """
    if not text:
        return ""
    if arabic_ratio(text) >= threshold and arabic_ratio(text) > 0.0:
        return text[::-1]
    return text


_NUM_RE = re.compile(r"[-+]?\d[\d\s\u00A0.,\u066B\u066C]*")


def parse_number(raw: str, allow_negative: bool = False) -> Optional[float]:
    """Parse a number written in any of the usual invoice styles.

    Handles "1,234.56", "1.234,56", "1 234,56", "٥٠.٨", "12.5%", "12-".
    Returns None when the string is not a number - never a guess.
    """
    if raw is None:
        return None
    s = to_ascii_digits(strip_control(str(raw))).strip()
    if not s:
        return None
    s = s.replace("\u066B", ".").replace("\u066C", ",")
    s = s.replace("٪", "%").replace("%", "").strip()
    m = _NUM_RE.search(s)
    if not m:
        return None
    token = m.group(0).strip()
    neg = token.startswith("-")
    token = token.lstrip("+-").replace(" ", "").replace("\u00A0", "")

    if "," in token and "." in token:
        if token.rfind(",") > token.rfind("."):        # 1.234,56 (European)
            token = token.replace(".", "").replace(",", ".")
        else:                                          # 1,234.56
            token = token.replace(",", "")
    elif "," in token:
        parts = token.split(",")
        if len(parts) == 2 and len(parts[1]) in (1, 2, 3) and len(parts[0]) <= 3 \
                and len(parts[1]) == 3:
            token = token.replace(",", "")             # thousands separator
        else:
            token = token.replace(",", ".")
    try:
        val = float(token)
    except ValueError:
        return None
    if neg and not allow_negative:
        return None
    return -val if neg else val


def parse_quantity(raw: str) -> Optional[float]:
    """Quantities are usually integers, but "1/2" and "2.5" show up too."""
    if raw is None:
        return None
    s = to_ascii_digits(strip_control(str(raw))).strip()
    m = re.fullmatch(r"(\d+)\s*/\s*(\d+)", s)
    if m:
        den = int(m.group(2))
        return round(int(m.group(1)) / den, 4) if den else None
    return parse_number(s)


def parse_date(raw: str, assume_dmy: bool = True,
               today: Optional[date] = None) -> Tuple[Optional[date], str]:
    """Parse the date layouts that appear on Egyptian pharmacy invoices.

    Returns (date, reason). reason is "" on success and explains a failure
    otherwise, so the UI can show *why* a date was rejected.
    """
    if raw is None:
        return None, "empty"
    s = to_ascii_digits(strip_control(str(raw))).strip()
    if not s:
        return None, "empty"
    today = today or date.today()

    # 20290901 (yyyymmdd) - common as a batch/expiry stamp
    m = re.fullmatch(r"(20\d{2})(\d{2})(\d{2})", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))), ""
        except ValueError:
            return None, "invalid calendar date"

    m = re.fullmatch(r"(\d{1,2})[./\-](\d{1,2})[./\-](\d{2,4})", s)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y = y + 2000 if y < 100 else y
        d, mo = (a, b) if assume_dmy else (b, a)
        if d > 12 and mo <= 12:
            pass
        elif mo > 12 and d <= 12:
            d, mo = mo, d
        try:
            return date(y, mo, d), ""
        except ValueError:
            return None, "invalid calendar date"

    m = re.fullmatch(r"(\d{4})[./\-](\d{1,2})[./\-](\d{1,2})", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))), ""
        except ValueError:
            return None, "invalid calendar date"

    low = s.lower()
    for name, num in ARABIC_MONTHS.items():
        if name in low:
            rest = re.findall(r"\d+", low)
            if len(rest) >= 2:
                d, y = int(rest[0]), int(rest[1])
                y = y + 2000 if y < 100 else y
                try:
                    return date(y, num, d), ""
                except ValueError:
                    return None, "invalid calendar date"
    return None, "unrecognised date format"


def clean_text(raw: str) -> str:
    """Collapse whitespace and drop OCR junk punctuation at the edges."""
    if not raw:
        return ""
    t = strip_control(raw).replace("\n", " ")
    t = re.sub(r"\s+", " ", t).strip()
    return t.strip("|_~=•·*-— ")
