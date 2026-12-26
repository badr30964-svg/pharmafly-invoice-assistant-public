"""What gets typed into the three cells, and what must never be typed.

The 16 December 2026 session on the pharmacy PC settled the shape of a line:
three typed stops, item code, then the quantity, then the expiry, with Enter
between them. It also settled the formats the program accepts, in his words: the
quantity is the whole quantity as a plain number, and the date is six digits,
`MMYYYY`. This module turns what the reader got off the paper into exactly the
keystrokes for those cells, and refuses the values a person should look at first.

Two rules shape it:

* **The paper's date and the program's date are not the same string.** The paper
  prints `07/07/2028`; the cell takes `072028`. Losing the day is fine, keeping
  the wrong month is not, so an ambiguous day/month is keyed but flagged.
* **Nothing is invented.** A value that cannot be read, or that is implausible,
  raises with a sentence in Arabic rather than being guessed or defaulted. The
  batch then stops on that line, which is the behaviour the whole design rests
  on.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Optional

from ..messages_ar import (CODE_UNREADABLE_AR, EXPIRY_AMBIGUOUS_MONTH_AR,
                           EXPIRY_FAR_AR, EXPIRY_PAST_AR, EXPIRY_UNREADABLE_AR,
                           QTY_BONUS_FOLDED_AR, QTY_NOT_WHOLE_AR)
from ..parsing.normalize import parse_date, to_ascii_digits

# His own catalogue export (36,772 rows) holds codes from one to five digits:
# 6 of one digit, 50 of two, 604 of three, 7,263 of four and 28,849 of five. So a
# short code is a real code, and a minimum length would refuse real items. What
# actually catches a name read into the code cell is the numeric check below,
# plus the rule that the code always comes from the catalogue, never from OCR.
MIN_CODE_DIGITS = 1
MAX_CODE_DIGITS = 8
MAX_QUANTITY = 9999
MAX_YEARS_AHEAD = 10


class NotKeyable(ValueError):
    """A value a person has to decide on before anything is typed."""

    def __init__(self, field: str, reason: str, message_ar: str):
        super().__init__(f"{field}: {reason}")
        self.field = field
        self.reason = reason
        self.message_ar = message_ar


@dataclass(frozen=True)
class Keyed:
    """A value ready to type, plus anything a person should be told about it."""

    text: str
    warning: str = ""
    iso: str = ""


def _digits(raw) -> str:
    return to_ascii_digits(str(raw or "")).strip()


def code_keystrokes(raw) -> Keyed:
    """The item code exactly as the code cell wants it."""
    s = _digits(raw).replace(" ", "")
    if not s:
        raise NotKeyable("code", "empty", CODE_UNREADABLE_AR)
    if not s.isdigit():
        raise NotKeyable("code", f"not a number: {s!r}", CODE_UNREADABLE_AR)
    if not MIN_CODE_DIGITS <= len(s) <= MAX_CODE_DIGITS:
        raise NotKeyable("code", f"length {len(s)}", CODE_UNREADABLE_AR)
    return Keyed(s)


def quantity_keystrokes(raw) -> Keyed:
    """The quantity as one plain number, with any bonus already folded in.

    The paper prints the supplier's deal as a plus form, 5+2, and he types the
    total, 7. The بونص column is never touched, so the sum is the value this cell
    takes. A half or a decimal is still refused: the cell takes a whole count.
    """
    s = _digits(raw).replace(" ", "")
    if not s:
        raise NotKeyable("quantity", "empty", QTY_NOT_WHOLE_AR)

    terms = s.split("+")
    if len(terms) > 1:
        if not all(t.isdigit() and int(t) > 0 for t in terms):
            raise NotKeyable("quantity", f"bad plus form: {s!r}", QTY_NOT_WHOLE_AR)
        total = sum(int(t) for t in terms)
        if total > MAX_QUANTITY:
            raise NotKeyable("quantity", f"too large: {total}", QTY_NOT_WHOLE_AR)
        return Keyed(str(total), QTY_BONUS_FOLDED_AR.format(raw=s, total=total))

    if not s.isdigit():
        raise NotKeyable("quantity", f"not a whole number: {s!r}", QTY_NOT_WHOLE_AR)
    value = int(s)
    if value <= 0:
        raise NotKeyable("quantity", f"not positive: {value}", QTY_NOT_WHOLE_AR)
    if value > MAX_QUANTITY:
        raise NotKeyable("quantity", f"too large: {value}", QTY_NOT_WHOLE_AR)
    return Keyed(str(value))


def _expiry_date(raw, today: Optional[date]) -> tuple:
    """The calendar date a value stands for, or (None, reason)."""
    s = _digits(raw).replace(" ", "")
    if not s:
        return None, "empty"

    # MMYYYY, which is what the cell itself holds
    m = re.fullmatch(r"(0[1-9]|1[0-2])(\d{4})", s)
    if m:
        try:
            return date(int(m.group(2)), int(m.group(1)), 1), ""
        except ValueError:
            return None, "invalid calendar date"

    # MM/YYYY or MM-YYYY, the printed form in the grid
    m = re.fullmatch(r"(0?[1-9]|1[0-2])[./-](\d{4})", s)
    if m:
        try:
            return date(int(m.group(2)), int(m.group(1)), 1), ""
        except ValueError:
            return None, "invalid calendar date"

    return parse_date(s, today=today)


def expiry_keystrokes(raw, today: Optional[date] = None) -> Keyed:
    """Six digits for the expiry cell, from the paper's date.

    The paper writes `DD/MM/YYYY` over a batch number; the day is dropped because
    the cell has no room for it, and the month is what must survive. When the day
    and the month are both small the two readings disagree about the month, so
    the value is still keyed, from the day-first reading the supplier prints, and
    flagged so the review window can show it.
    """
    parsed, reason = _expiry_date(raw, today)
    if parsed is None:
        raise NotKeyable("expiry", reason, EXPIRY_UNREADABLE_AR)

    today = today or date.today()
    if parsed < date(today.year, today.month, 1):
        raise NotKeyable("expiry", f"past: {parsed.isoformat()}", EXPIRY_PAST_AR)
    if parsed.year > today.year + MAX_YEARS_AHEAD:
        raise NotKeyable("expiry", f"far: {parsed.isoformat()}", EXPIRY_FAR_AR)

    warning = ""
    parts = re.findall(r"\d+", _digits(raw))
    if len(parts) == 3:
        first, second = int(parts[0]), int(parts[1])
        if first != second and first <= 12 and second <= 12:
            warning = EXPIRY_AMBIGUOUS_MONTH_AR

    return Keyed(f"{parsed.month:02d}{parsed.year:04d}", warning,
                 parsed.isoformat())


def keystrokes_for(field: str, raw, today: Optional[date] = None) -> Keyed:
    """One entry point for the batch: the cell's name in, the keys out."""
    if field == "code":
        return code_keystrokes(raw)
    if field == "quantity":
        return quantity_keystrokes(raw)
    if field == "expiry":
        return expiry_keystrokes(raw, today=today)
    raise NotKeyable(field, "unknown cell", "الخلية دي مش من الخلايا اللي بنكتبها.")
