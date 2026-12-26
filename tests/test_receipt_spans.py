from pharmafly_assistant.parsing.line_parser import parse_items
from pharmafly_assistant.parsing.receipt_spans import locate
from pharmafly_assistant.ports.ocr import OcrToken


def _tokens(entries):
    return [OcrToken(t, .95, (x-6, y-10, x+6, y+10)) for t, x, y in entries]


def test_two_items_keep_wrapped_names_batches_and_expiries_out_of_bonus():
    words = _tokens([
        ('اسم', 2545, 1486), ('الصنف', 2450, 1486), ('الكمية', 2255, 1436),
        ('الكمية', 2082, 1524), ('التشغيلة', 1588, 1526), ('رقم', 2805, 1480),
        ('CONTROL', 2420, 1680), ('40MG', 2520, 1680), ('TABLETS', 2430, 1734),
        ('2', 2270, 1682), ('0', 2272, 1741), ('20290601', 1618, 1697),
        ('26085709', 1621, 1746), ('SECOND', 2430, 1850), ('AMP', 2440, 1900),
        ('5', 2274, 1874), ('0', 2274, 1936), ('20280701', 1618, 1889),
        ('QHE2763', 1623, 1940), ('عدد', 2446, 2128), ('اصناف', 2447, 2122),
        (':2', 2174, 2123)])
    layout, _ = locate(words, 3000, 4000, 'layout_b', [1374])
    items = parse_items(layout)
    assert [(i.raw_name, i.quantity, i.expiry, i.batch_no, i.bonus) for i in items] == [
        ('CONTROL 40MG TABLETS', 2, '2029-06-01', '26085709', None),
        ('SECOND AMP', 5, '2028-07-01', 'QHE2763', None)]
    layout, reason = locate(words[:-1], 3000, 4000, 'layout_b', [1374])
    assert layout is None and 'count' in reason


def test_name_join_preserves_visible_strength_and_detects_conflict():
    from pharmafly_assistant.parsing.receipt_spans import corroborates_strength, join_crop_name
    assert join_crop_name('CONTROLO\nC 40MG 14\nTAB') == 'CONTROLOC 40MG 14 TAB'
    assert join_crop_name('DECAPREN\nO AMP\n200.000 IU') == 'DECAPRENO AMP 200.000 IU'
    assert not corroborates_strength('CEFTRIAXONE 1000 MG', 'CEFTRIAXONE 0 MG')


def test_quantity_reread_uses_supplier_level_without_overwriting_conflict():
    import numpy as np
    from pharmafly_assistant.parsing.receipt_spans import quantity_from_supplier_line
    from pharmafly_assistant.parsing.table_detect import Column, Row

    class Engine:
        def __init__(self, *words):
            self.outputs = iter(words)

        def read_words(self, image, **kwargs):
            assert image.shape[0] < 110
            return [next(self.outputs)]

    image = np.full((400, 400), 255, np.uint8)
    row = Row([], 40, 260, line_anchor=(98, 36))
    col = Column('qty', 'qty', 100, 200)
    assert quantity_from_supplier_line(image, Engine(('1', .96), ('1', .94)), row, col) == 1
    assert quantity_from_supplier_line(image, Engine(('1', .96), ('4', .94)), row, col) is None
    row.tokens = _tokens([('2', 150, 98)])
    assert quantity_from_supplier_line(image, Engine(('1', .96), ('1', .94)), row, col) is None
