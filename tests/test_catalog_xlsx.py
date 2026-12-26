"""His Book1.xlsx, read without openpyxl and without a Save As step.

Pharma Fly's Reports -> Excel export writes a workbook; the pharmacy PC has no
Python and must not be asked to convert the file by hand. The workbook below is
built inside the test, so no real export ever enters the repository.
"""
from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from pharmafly_assistant.catalog.entry_import import (CatalogImportError,
                                                      import_catalog_file)
from pharmafly_assistant.catalog.store import CatalogStore
from pharmafly_assistant.messages_ar import CATALOG_IMPORT_UNREADABLE_AR

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _cell(ref: str, value: str, shared: bool = True) -> str:
    if shared:
        return f'<c r="{ref}" t="s"><v>{value}</v></c>'
    return f'<c r="{ref}"><v>{value}</v></c>'


def _inline(ref: str, text: str) -> str:
    return f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'


def make_workbook(path: Path, rows, strings) -> Path:
    """A minimal workbook: one sheet, shared strings, numbers as text cells."""
    sheet_rows = []
    for r, row in enumerate(rows, start=1):
        cells = []
        for c, cell in enumerate(row):
            ref = f"{chr(ord('A') + c)}{r}"
            kind, value = cell
            if kind == "s":
                cells.append(_cell(ref, str(value)))
            elif kind == "n":
                cells.append(_cell(ref, str(value), shared=False))
            else:
                cells.append(_inline(ref, str(value)))
        sheet_rows.append(f'<row r="{r}">{"".join(cells)}</row>')
    shared_xml = (f'<?xml version="1.0" encoding="UTF-8"?><sst xmlns="{NS}">'
                  + "".join(f"<si><t>{s}</t></si>" for s in strings)
                  + "</sst>")
    sheet_xml = (f'<?xml version="1.0" encoding="UTF-8"?>'
                 f'<worksheet xmlns="{NS}"><sheetData>'
                 + "".join(sheet_rows) + "</sheetData></worksheet>")
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("[Content_Types].xml",
                    '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                    '<Default Extension="xml" ContentType="application/xml"/>'
                    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                    '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                    '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
                    "</Types>")
        zf.writestr("_rels/.rels",
                    '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    f'<Relationship Id="rId1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/>'
                    "</Relationships>")
        zf.writestr("xl/workbook.xml",
                    f'<?xml version="1.0"?><workbook xmlns="{NS}" xmlns:r="{REL}">'
                    '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>')
        zf.writestr("xl/_rels/workbook.xml.rels",
                    '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    f'<Relationship Id="rId1" Type="{REL}/worksheet" Target="worksheets/sheet1.xml"/>'
                    "</Relationships>")
        zf.writestr("xl/sharedStrings.xml", shared_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return path


def test_his_workbook_imports_without_any_conversion_step(tmp_path):
    strings = ["code", "name_en", "name_ar", "barcode",
               "90001", "SYNTH PARA 500MG", "باراسيتامول صناعي 500",
               "90002", "SYNTH AMOX 250MG", "أموكسيسيلين صناعي 250"]
    rows = [
        [("s", 0), ("s", 1), ("s", 2), ("s", 3)],
        [("s", 4), ("s", 5), ("s", 6), ("i", "6221009000013\u200f")],
        [("s", 7), ("s", 8), ("s", 9), ("i", "6221009000020")],
        [("i", "90003"), ("i", "SYNTH SALINE 1L"), ("i", ""), ("i", "")],
    ]
    book = make_workbook(tmp_path / "Book1.xlsx", rows, strings)
    db = tmp_path / "catalog.sqlite3"
    stats = import_catalog_file(db, book)
    assert stats["items"] == 3
    assert stats["source"] == "Book1.xlsx"
    with CatalogStore(db) as store:
        codes = {item.code: item for item in store.all_items()}
        assert codes["90001"].name_en == "SYNTH PARA 500MG"
        assert codes["90003"].name_en == "SYNTH SALINE 1L"
        # the barcode loses the U+200F his export writes after every cell
        assert store.find_by_barcode("6221009000013") is not None


def test_a_file_that_is_not_a_workbook_is_one_arabic_sentence(tmp_path):
    broken = tmp_path / "Book1.xlsx"
    broken.write_bytes(b"this is not a zip")
    with pytest.raises(CatalogImportError) as err:
        import_catalog_file(tmp_path / "catalog.sqlite3", broken)
    assert err.value.message_ar == CATALOG_IMPORT_UNREADABLE_AR
    assert not (tmp_path / "catalog.sqlite3").exists()


def test_a_workbook_with_no_item_columns_is_refused(tmp_path):
    strings = ["one", "two", "three"]
    rows = [[("s", 0), ("s", 1)], [("s", 2), ("i", "x")]]
    book = make_workbook(tmp_path / "other.xlsx", rows, strings)
    with pytest.raises(CatalogImportError):
        import_catalog_file(tmp_path / "catalog.sqlite3", book)


def test_a_csv_still_works_through_the_same_entry_point(tmp_path):
    csv_path = tmp_path / "catalog.csv"
    csv_path.write_text("code,name_en\n90001,SYNTH PARA 500MG\n", encoding="utf-8")
    stats = import_catalog_file(tmp_path / "catalog.sqlite3", csv_path)
    assert stats["items"] == 1


def test_his_report_layout_with_a_title_row_and_arabic_headers(tmp_path):
    """The columns his export actually writes, under a printed title row."""
    strings = ["تقرير الأصناف", "كود", "اسم الصنف", "اسم المورد", "سعر البيع",
               "متوسط التكلفة", "الباركود الدولى",
               "90001", "SYNTH PARA 500MG", "مورد تجريبي",
               "90002", "SYNTH AMOX 250MG", "مورد تجريبي"]
    rows = [
        [("s", 0)],
        [("s", 1), ("s", 2), ("s", 3), ("s", 4), ("s", 5), ("s", 6)],
        [("s", 7), ("s", 8), ("s", 9), ("n", "12.5"), ("n", "9.75"),
         ("i", "6221009000013\u200f")],
        [("s", 10), ("s", 11), ("s", 12), ("n", "21"), ("n", "15.5"), ("i", "0")],
    ]
    book = make_workbook(tmp_path / "Book1.xlsx", rows, strings)
    db = tmp_path / "catalog.sqlite3"
    stats = import_catalog_file(db, book)
    assert stats["items"] == 2
    with CatalogStore(db) as store:
        items = {item.code: item for item in store.all_items()}
        assert items["90001"].name_en == "SYNTH PARA 500MG"
        assert items["90001"].supplier == "مورد تجريبي"
        assert items["90001"].sell_price == 12.5
        assert items["90001"].barcodes == ["6221009000013"]
        # a zero in the barcode cell is not a barcode
        assert items["90002"].barcodes == []
