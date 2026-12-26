"""Arabic to Latin transliteration for cross-script matching."""
from pharmafly_assistant.matching import translit


def test_latin_text_is_left_alone():
    assert translit.transliterate("SACROFER 5 ML S AMP").lower().startswith("sacrofer")


def test_arabic_is_turned_into_latin_letters():
    out = translit.transliterate("كيناكومب")
    assert out.isascii()
    assert out.startswith("k")


def test_the_skeleton_drops_vowels_and_folds_spellings():
    assert translit.skeleton("KENACOMB") == translit.skeleton("كيناكومب")
    assert translit.skeleton("CEFAXONE") == translit.skeleton("سيفاكسون")


def test_skeletons_do_not_collapse_different_products():
    assert translit.skeleton("SACROFER") != translit.skeleton("HEXITOL")


def test_has_arabic():
    assert translit.has_arabic("كولجستال 20 قرص")
    assert not translit.has_arabic("GLUCOPHA GE XR")
