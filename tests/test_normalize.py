from datetime import date

from pharmafly_assistant.parsing.normalize import (
    fix_arabic_reversal, normalize_arabic, parse_date, parse_number,
    parse_quantity, to_ascii_digits)


def test_arabic_digits_to_ascii():
    assert to_ascii_digits("١٢٣٤٥") == "12345"
    assert to_ascii_digits("۵۰.۸") == "50.8"


def test_parse_number_styles():
    assert parse_number("1,234.56") == 1234.56
    assert parse_number("1.234,56") == 1234.56
    assert parse_number("٥٠.٨") == 50.8
    assert parse_number("12.5%") == 12.5
    assert parse_number("abc") is None
    assert parse_number("-5") is None          # negatives are not valid prices


def test_parse_quantity_fraction():
    assert parse_quantity("1/2") == 0.5
    assert parse_quantity("٣") == 3


def test_parse_date_layouts():
    assert parse_date("2026-11-18")[0] == date(2026, 11, 18)
    assert parse_date("18/11/2026")[0] == date(2026, 11, 18)
    assert parse_date("20290901")[0] == date(2029, 9, 1)
    assert parse_date("18 نوفمبر 2026")[0] == date(2026, 11, 18)
    assert parse_date("32/13/2026")[0] is None


def test_normalize_arabic_variants():
    assert normalize_arabic("أحمد") == normalize_arabic("احمد")
    assert normalize_arabic("سيد") == normalize_arabic("سيد")


def test_arabic_reversal_fix():
    # PaddleOCR returns Arabic in visual order
    assert fix_arabic_reversal("مقر") == "رقم"
    assert fix_arabic_reversal("ةيمكلا") == "الكمية"
    assert fix_arabic_reversal("FLAGYL") == "FLAGYL"
