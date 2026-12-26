"""Barcode validation (module 11).

A Datalogic USB scanner in keyboard-wedge mode types the digits and a newline,
so everything here works on plain strings. We never invent a barcode: a code
that fails its check digit is reported, not repaired.
"""
from __future__ import annotations

import re

EAN_PREFIXES_EG = ("622", "619", "620", "621", "868", "869", "50")  # Egypt + common imports


def ean13_check_digit(first12: str) -> int:
    if len(first12) != 12 or not first12.isdigit():
        raise ValueError("need 12 digits")
    total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(first12))
    return (10 - total % 10) % 10


def is_valid_barcode(code: str) -> bool:
    c = normalize_scanned(code)
    if len(c) == 13 and c.isdigit():
        return ean13_check_digit(c[:12]) == int(c[12])
    if len(c) == 12 and c.isdigit():          # UPC-A
        return ean13_check_digit("0" + c[:11]) == int(c[11])
    if len(c) == 8 and c.isdigit():           # EAN-8
        total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(c[:7]))
        return (10 - total % 10) % 10 == int(c[7])
    return False


def normalize_scanned(raw: str) -> str:
    return re.sub(r"\D", "", raw or "")


def make_ean13(first12: str) -> str:
    return first12 + str(ean13_check_digit(first12))
