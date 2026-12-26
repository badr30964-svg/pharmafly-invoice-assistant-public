from pharmafly_assistant.catalog.store import CatalogItem
from pharmafly_assistant.config import MatchingSettings
from pharmafly_assistant.matching.matcher import ProductMatcher

ITEMS = [
    CatalogItem(id=1, code="A1", name_en="FLAGYL 500MG 20 TAB", strength="500mg",
                form="tablet", pack_size=20, barcodes=["6221001000033"]),
    CatalogItem(id=2, code="A2", name_en="FLAGYL 200MG 20 TAB", strength="200mg",
                form="tablet", pack_size=20),
    CatalogItem(id=3, code="A3", name_en="FLAGYL 500MG 10 TAB", strength="500mg",
                form="tablet", pack_size=10),
    CatalogItem(id=4, code="A4", name_en="DEXAPHEN 120ML SYP", strength="120ml",
                form="syrup", pack_size=1),
]


def matcher():
    return ProductMatcher(ITEMS, MatchingSettings())


def test_barcode_wins():
    res = matcher().match("something unreadable", barcode="6221001000033")
    assert res.band == "high" and res.method == "barcode" and res.code == "A1"


def test_strength_mismatch_is_not_a_match():
    res = matcher().match("FLAGYL 200MG 20 TAB")
    assert res.code == "A2"
    assert res.score > 0.8


def test_wrong_strength_never_returns_the_other_strength():
    res = matcher().match("FLAGYL 1000MG 20 TAB")
    assert res.code != "A1"


def test_pack_size_mismatch_is_penalised():
    res = matcher().match("FLAGYL 500MG 10 TAB")
    assert res.code == "A3"


def test_unknown_product_stays_unknown():
    res = matcher().match("SOMETHING NOT IN CATALOG XYZ")
    assert res.band in ("none", "low")
    assert res.item_id is None


# the two real failures from a photographed sheet

ARABIC_ITEMS = [
    # the row that actually belongs on the line
    CatalogItem(id=10, code="12050", name_en="CEFAXONE 1GM عضل"),
    CatalogItem(id=11, code="64452", name_en="جيسيكريل امبولات شعر"),
    CatalogItem(id=12, code="6246", name_en="CEFAXONE 500MG IM VIAL"),
]


def arabic_matcher():
    return ProductMatcher(ARABIC_ITEMS, MatchingSettings())


def test_arabic_line_ranks_the_right_brand_above_a_shared_form_word():
    """سيفاكسون must reach CEFAXONE, not an Arabic shampoo that is also an ampoule.

    Both rows are ampoules and neither prints a dose, so the only thing that
    separates them is the brand: the two spellings share the skeleton sfksn.
    """
    res = arabic_matcher().match("سيفاكسون 1 جرام امبولات وريدى 2+ مذيب")
    assert res.suggested_code == "12050"
    assert res.band in ("medium", "high")


def test_arabic_dose_gates_the_other_strengths():
    res = arabic_matcher().match("سيفاكسون 1 جرام امبولات وريدى 2+ مذيب")
    assert "6246" not in [a.code for a in res.alternatives]


def test_shampoo_is_not_an_ampoule():
    """'AMP' inside 'SHAMPOO' used to hand a shampoo the ampoule bonus."""
    from pharmafly_assistant.matching import attributes as attr
    assert attr.extract("SEBEX SHAMPOO 120ML").form == ""
    assert attr.extract("SUCCINYLGHOLINE 100ML AMP").form == "ampoule"


def test_arabic_units_are_read_as_doses():
    from pharmafly_assistant.matching import attributes as attr
    one_gram = attr.extract("سيفاكسون 1 جرام امبولات")
    assert (one_gram.strength_value, one_gram.strength_unit) == (1.0, "g")
    assert attr.extract("فلوريادكس 8 مجم 30 كبسولة").strength_unit == "mg"
    assert attr.extract("CEFAXONE 1GM عضل").strength_unit == "g"
    assert attr.extract("سيفاكسون 1 جرام امبولات وريدى 2+ مذيب").route == "iv"
    assert attr.extract("CEFAXONE 1GM عضل").route == "im"


def test_a_whole_name_match_counts_as_evidence():
    """An Arabic catalog row with no dose still had to clear the band floor."""
    items = [CatalogItem(id=20, code="X1", name_en="صابونه فا 175 جم")]
    res = ProductMatcher(items, MatchingSettings()).match("صابونه فا 175 جم")
    assert res.band in ("medium", "high")
    assert res.suggested_code == "X1"


def test_a_barcode_with_a_bidi_mark_still_matches():
    """His export writes U+200F after every barcode."""
    items = [CatalogItem(id=1, code="A1", name_en="FLAGYL 500MG 20 TAB",
                         barcodes=["6221001000033\u200f"])]
    res = ProductMatcher(items, MatchingSettings()).match("anything", barcode="6221001000033")
    assert res.band == "high" and res.code == "A1"
