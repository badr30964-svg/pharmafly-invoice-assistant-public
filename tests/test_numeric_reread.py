"""Empty numeric cells are read one at a time through the numeric setting."""
import numpy as np

from pharmafly_assistant.ports.ocr import OcrResult, OcrToken
from pharmafly_assistant.parsing import column_reread
from pharmafly_assistant.parsing.table_detect import Column, Row, TableLayout


class CellEngine:
    name = "cell"

    def __init__(self, value):
        self.value = value
        self.region_calls = []

    def recognize(self, image):
        return OcrResult(engine=self.name)

    def recognize_region(self, image, bbox, numeric=False):
        self.region_calls.append((tuple(bbox), numeric))
        return OcrResult(tokens=[OcrToken(self.value, 0.9, bbox)],
                         text=self.value, engine=self.name)


def _layout(with_token: bool = False):
    tokens = [OcrToken("SACROFER", 0.9, (500, 100, 560, 120))] if with_token else []
    return TableLayout(
        columns=[Column(key="qty", label="الكمية", x0=300, x1=400, cx=350)],
        rows=[Row(tokens=list(tokens), y0=100, y1=120)],
        direction="rtl")


def test_an_empty_numeric_cell_is_read_with_the_numeric_setting():
    layout = _layout()
    engine = CellEngine("2")
    added = column_reread.reread_cells_with_engine(
        layout, np.zeros((400, 800), np.uint8), engine)
    assert added == 1
    assert [t.text for t in layout.rows[0].tokens] == ["2"]
    assert engine.region_calls and all(numeric for _, numeric in engine.region_calls)


def test_a_cell_that_already_has_a_value_is_left_alone():
    layout = _layout(with_token=True)
    engine = CellEngine("9")
    added = column_reread.reread_cells_with_engine(
        layout, np.zeros((400, 800), np.uint8), engine)
    assert added == 0
    assert [t.text for t in layout.rows[0].tokens] == ["SACROFER"]


def test_a_non_numeric_answer_is_thrown_away():
    layout = _layout()
    engine = CellEngine("Oth")
    added = column_reread.reread_cells_with_engine(
        layout, np.zeros((400, 800), np.uint8), engine)
    assert added == 0
    assert layout.rows[0].tokens == []
