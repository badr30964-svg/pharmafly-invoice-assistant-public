from pharmafly_assistant.barcode.normalize import (ean13_check_digit,
                                                   is_valid_barcode, make_ean13)


def test_check_digit_known_value():
    assert ean13_check_digit("622100100001") == 9
    assert make_ean13("622100100001") == "6221001000019"


def test_validation():
    assert is_valid_barcode("6221001000019")
    assert not is_valid_barcode("6221001000018")


def test_scanner_noise_is_stripped():
    assert is_valid_barcode(" 6221001000019\n")
