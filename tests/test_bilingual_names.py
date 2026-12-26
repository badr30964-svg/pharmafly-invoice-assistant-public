from pharmafly_assistant.config import MatchingSettings
from pharmafly_assistant.matching.matcher import ProductMatcher
from pharmafly_assistant.models import CatalogItem
from pharmafly_assistant.parsing.line_parser import name_reading_order
from pharmafly_assistant.ports.ocr import OcrToken


def _order(*words):
    tokens = [OcrToken(word, 1, (i * 10, 0, i * 10 + 8, 10))
              for i, word in enumerate(words)]
    return [token.text for token in name_reading_order(tokens)]


def test_latin_row_is_ltr_on_rtl_table():
    assert _order('FLAGYL', '500', 'MG', 'TAB') == ['FLAGYL', '500', 'MG', 'TAB']


def test_arabic_row_with_latin_strength_keeps_run_in_place():
    assert _order('قرص', '500', 'MG', 'فلاجيل') == ['فلاجيل', '500', 'MG', 'قرص']


def test_latin_row_with_arabic_run_keeps_run_in_place():
    assert _order('FLAGYL', '500', 'MG', 'للبلع', 'اقراص', 'TAB') == [
        'FLAGYL', '500', 'MG', 'اقراص', 'للبلع', 'TAB']


def test_catalogue_uses_either_name_and_reports_field():
    item = CatalogItem(id=1, code='1', name_en='FLAGYL 500MG 20 TAB',
                       name_ar='فلاجيل 500 مجم 20 قرص')
    matcher = ProductMatcher([item], MatchingSettings())
    for field in ('name_en', 'name_ar'):
        result = matcher.match(getattr(item, field))
        assert result.item_id == 1
        assert result.matched_name_field == field
        assert result.alternatives == []
