"""Read the first sheet of an .xlsx with nothing but the standard library.

His catalogue leaves Pharma Fly through Reports -> Excel, which writes
`Book1.xlsx`. Asking him to open Excel, choose Save As and pick CSV is one more
step that can go wrong on the pharmacy PC, so the program reads the workbook he
already has.

No openpyxl, no pandas, no COM: an .xlsx is a zip of XML, and that is all this
module needs. It reads the first sheet, in order, as text rows, which is the
shape the CSV importer already understands. Numbers come back as their stored
text, and shared strings are resolved, which is what Excel writes for text.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import Dict, List, Optional
from xml.etree import ElementTree as ET

NS_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
NS_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
NS_PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
CELL_RE = re.compile(r"([A-Z]+)(\d+)")


class XlsxError(ValueError):
    """A workbook this reader cannot use, with the reason for the log."""


def _column_index(ref: str) -> int:
    """A1 -> 0, B1 -> 1, AA1 -> 26."""
    letters = CELL_RE.match(ref or "")
    if not letters:
        return 0
    index = 0
    for ch in letters.group(1):
        index = index * 26 + (ord(ch) - ord("A") + 1)
    return index - 1


def _text_of(node) -> str:
    """All the <t> under a node, joined: a rich-text cell is several runs."""
    parts = [t.text or "" for t in node.iter(NS_MAIN + "t")]
    return "".join(parts)


def _shared_strings(zf: zipfile.ZipFile) -> List[str]:
    try:
        raw = zf.read("xl/sharedStrings.xml")
    except KeyError:
        return []
    root = ET.fromstring(raw)
    return [_text_of(si) for si in root.findall(NS_MAIN + "si")]


def _first_sheet_path(zf: zipfile.ZipFile) -> str:
    """The file behind the first sheet, in workbook order."""
    try:
        book = ET.fromstring(zf.read("xl/workbook.xml"))
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    except KeyError:
        names = sorted(n for n in zf.namelist()
                       if n.startswith("xl/worksheets/") and n.endswith(".xml"))
        if not names:
            raise XlsxError("no worksheet inside the workbook")
        return names[0]
    sheets = book.find(NS_MAIN + "sheets")
    if sheets is None or not len(sheets):
        raise XlsxError("the workbook holds no sheet")
    first = sheets[0]
    rid = first.get(NS_REL + "id")
    for rel in rels.findall(NS_PKG_REL + "Relationship"):
        if rid and rel.get("Id") == rid:
            target = (rel.get("Target") or "").lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            return target
    raise XlsxError("the first sheet has no file behind it")


def rows(path: str | Path) -> List[List[str]]:
    """The first sheet as rows of text, in sheet order.

    Empty cells are kept as "" so a column's position never shifts, and fully
    empty rows are dropped: an Excel export pads its used range with them.
    """
    p = Path(path)
    try:
        zf = zipfile.ZipFile(p)
    except (OSError, zipfile.BadZipFile) as exc:
        raise XlsxError(f"not an .xlsx workbook: {exc}")
    with zf:
        shared = _shared_strings(zf)
        sheet_path = _first_sheet_path(zf)
        try:
            raw = zf.read(sheet_path)
        except KeyError as exc:
            raise XlsxError(f"the sheet file is missing: {exc}")
    root = ET.fromstring(raw)
    data = root.find(NS_MAIN + "sheetData")
    if data is None:
        return []
    out: List[List[str]] = []
    for row in data.findall(NS_MAIN + "row"):
        cells: Dict[int, str] = {}
        for cell in row.findall(NS_MAIN + "c"):
            idx = _column_index(cell.get("r") or "")
            kind = cell.get("t") or ""
            value = ""
            if kind == "s":
                v = cell.find(NS_MAIN + "v")
                if v is not None and (v.text or "").strip():
                    try:
                        value = shared[int(v.text.strip())]
                    except (ValueError, IndexError):
                        value = ""
            elif kind == "inlineStr":
                is_node = cell.find(NS_MAIN + "is")
                value = _text_of(is_node) if is_node is not None else ""
            else:
                v = cell.find(NS_MAIN + "v")
                value = (v.text or "") if v is not None else ""
            cells[idx] = value
        if not cells:
            continue
        width = max(cells) + 1
        line = [cells.get(i, "") for i in range(width)]
        if any(cell.strip() for cell in line):
            out.append(line)
    return out
