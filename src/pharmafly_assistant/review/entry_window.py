"""The invoice entry window: one photo in, one screen of lines, one button.

Built for the shop owner, not for whoever wrote it:
  * the first screen is invoice entry, with no engine check and no diagnostics;
    a fault appears as one plain Arabic line at the bottom, nothing else;
  * every line shows the printed name, the quantity, the discount and the tax,
    and the item it resolves to, with one of three states: matched (accept it),
    needs a choice (a shortlist, most likely first), blocked (why, in plain
    Arabic);
  * accepting the candidate is the obvious action on every row; creating a new
    item is never next to it;
  * keyboard first: arrows move, Enter accepts, S skips;
  * this build is review-only; the entry control explains why it is disabled.

Arabic RTL, large type, laid out for 1024x768.
"""
from __future__ import annotations

import re
from typing import List, Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox, QPushButton, QScrollArea, QSizePolicy,
    QStackedWidget, QVBoxLayout, QWidget)

from ..entry_paths import (BLOCK_LABELS_AR, ENTRY_BLOCKED, ENTRY_EXISTING,
                           ENTRY_NEW, one_reason)
from ..models import Invoice, InvoiceItem
from .viewmodel import ReviewSession

GREEN_BG, GREEN_LINE = "#e8f5e9", "#2e7d32"
AMBER_BG, AMBER_LINE = "#fff4e0", "#b26a00"
RED_BG, RED_LINE = "#fdecea", "#c62828"
GREY = "#5f6368"

STATE_LABELS = {
    ENTRY_EXISTING: "مطابق",
    ENTRY_BLOCKED: "محجوب",
    ENTRY_NEW: "صنف جديد",
}
ACCEPTED_LABEL = "مقبول"

# the review screen reads as a table: these four widths are shared by the
# header strip and every row, so the columns line up down the page
COL_STATE, COL_CODE, COL_QTY, COL_EXPIRY = 92, 104, 92, 104


def _font(size: int, bold: bool = False) -> QFont:
    f = QFont()
    f.setPointSize(size)
    f.setBold(bold)
    return f


def expiry_label(value) -> str:
    """The expiry the way he types it into Pharma Fly: MMYYYY.

    The reader keeps an ISO date because that is what a date is; the screen has
    to show what his fingers would enter, so 2029-08-01 reads 082029.
    """
    text = str(value or "").strip()
    if not text:
        return ""
    digits = "".join(ch for ch in text if ch.isdigit())
    if len(digits) == 8:                      # 20290801 or 01082029
        year, month = (digits[:4], digits[4:6]) if digits[:2] in ("19", "20") \
            else (digits[4:], digits[2:4])
        if len(year) == 4:
            return f"{month}{year}"
    if len(digits) == 6:
        return digits
    return text


def _tokens(text: str) -> list:
    """The words that carry meaning in a product name: MG, ML, IV, 500..."""
    return [t for t in re.split(r"[^0-9A-Za-z\u0600-\u06FF]+", (text or "").upper())
            if t]


def _diff_note(printed: str, candidate: str) -> str:
    """What the candidate says that the printed line does not.

    This is the cheapest way to make a wrong candidate obvious: the words that
    only one side has, side by side, instead of a similarity score he has to
    interpret.
    """
    have = set(_tokens(printed))
    extra = [t for t in _tokens(candidate) if t not in have]
    return " ".join(extra)


class RowCard(QFrame):
    """One invoice line, with everything a person needs to decide it.

    Four short lines: the printed name, the numbers, what it resolves to (or
    why it is blocked), and the actions. The state chip sits on the right, and
    the actions have their own line so a long Arabic reason is never squeezed.
    """

    changed = pyqtSignal()
    selected = pyqtSignal(int)

    def __init__(self, session: ReviewSession, item: InvoiceItem, parent=None):
        super().__init__(parent)
        self.session = session
        self.item = item
        self._selected = False
        self.setObjectName("row")
        # a long printed name or a long blocked reason must wrap inside the
        # card instead of pushing it past the window edge: the card grows
        # downward, never sideways
        self.setMinimumHeight(110)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(10, 6, 10, 6)
        outer.setSpacing(10)

        self.chip = QLabel()
        self.chip.setAlignment(Qt.AlignCenter)
        self.chip.setFixedWidth(92)
        self.chip.setFont(_font(12, True))
        outer.addWidget(self.chip)

        # the three values he scans down the page: the code that will be typed,
        # the quantity, and the expiry. Fixed widths, so row 12 sits exactly
        # under row 1 instead of drifting with the length of a product name.
        self.code_col = QLabel()
        self.code_col.setFixedWidth(COL_CODE)
        self.code_col.setAlignment(Qt.AlignCenter)
        self.code_col.setFont(_font(12, True))
        outer.addWidget(self.code_col)
        self.qty_col = QLabel()
        self.qty_col.setFixedWidth(COL_QTY)
        self.qty_col.setAlignment(Qt.AlignCenter)
        self.qty_col.setFont(_font(12, True))
        outer.addWidget(self.qty_col)
        self.expiry_col = QLabel()
        self.expiry_col.setFixedWidth(COL_EXPIRY)
        self.expiry_col.setAlignment(Qt.AlignCenter)
        self.expiry_col.setFont(_font(11))
        outer.addWidget(self.expiry_col)

        main = QVBoxLayout()
        main.setSpacing(1)
        self.name = QLabel()
        self.name.setFont(_font(13, True))
        self._wrap(self.name)
        main.addWidget(self.name)
        self.numbers = QLabel()
        self.numbers.setFont(_font(10))
        self.numbers.setStyleSheet(f"color:{GREY}")
        self._wrap(self.numbers)
        main.addWidget(self.numbers)
        self.item_label = QLabel()
        self.item_label.setFont(_font(11, True))
        self._wrap(self.item_label)
        main.addWidget(self.item_label)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(6)
        main.addLayout(self.actions)
        outer.addLayout(main, 1)

        self.refresh()

    @staticmethod
    def _wrap(label: QLabel) -> None:
        """Let this label wrap, and stop its text from widening the card.

        Without the ignored horizontal policy a QLabel reports its whole text as
        its width, so one long name or one long Arabic reason makes the card
        wider than the window and the left edge of every row is cut off.
        """
        label.setWordWrap(True)
        label.setMinimumWidth(1)
        label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def _money_boxes(self) -> str:
        """خصم and ضريبة: the printed value and the value that will be typed.

        Both values come from the item card when the item is chosen, so the
        review never offers to type them: it says they are the card's, and what
        the paper printed beside them when it printed anything.
        """
        parts = []
        for field, label in (("discount_primary", "خصم"), ("tax", "ضريبة")):
            printed = getattr(self.item, field, None)
            if printed is None:
                parts.append(f"{label}: من كارت الصنف")
            else:
                parts.append(f"{label}: من كارت الصنف (مطبوع {printed:g})")
        return "   ·   ".join(parts)

    def mousePressEvent(self, event) -> None:
        self.selected.emit(self.item.line_no)
        super().mousePressEvent(event)

    def set_selected(self, on: bool) -> None:
        self._selected = on
        self.refresh()

    def refresh(self) -> None:
        item = self.item
        path = self.session.entry_path(item.line_no)
        accepted = self.session.is_accepted(item.line_no)
        bg, line = {
            ENTRY_EXISTING: (GREEN_BG, GREEN_LINE),
            ENTRY_BLOCKED: (RED_BG, RED_LINE),
            ENTRY_NEW: (AMBER_BG, AMBER_LINE),
        }.get(path, (AMBER_BG, AMBER_LINE))
        width = 4 if self._selected else 2
        self.setStyleSheet(
            f"#row {{ background:{bg}; border:{width}px solid {line};"
            f" border-radius:8px; }}")
        self.chip.setText(ACCEPTED_LABEL if accepted
                          else STATE_LABELS.get(path, path))
        self.chip.setStyleSheet(
            f"color:{line}; border:1px solid {line}; border-radius:8px; padding:2px;")

        self.name.setText(f"{item.line_no}.  {item.raw_name or '(بلا اسم)'}")
        qty = "الكمية: غير مقروءة" if item.quantity is None else f"الكمية: {item.quantity:g}"
        self.numbers.setText(f"{qty}   ·   {self._money_boxes()}")
        self._fill_columns(item, path)
        self.numbers.setTextFormat(Qt.RichText)

        while self.actions.count():
            w = self.actions.takeAt(0).widget()
            if w:
                # detach now: deleteLater alone leaves the old buttons painted
                # until the event loop runs, which showed stale buttons after a
                # rejection
                w.setParent(None)
                w.deleteLater()

        m = item.match
        cands = self.session.alternatives(item.line_no)
        if path == ENTRY_EXISTING:
            self._show_existing(m, accepted)
        elif path == ENTRY_BLOCKED:
            self._show_blocked(m, cands)
        else:
            self.item_label.setText("سيُنشأ صنف جديد - قرار متعمد، مش تصحيح مطابقة")
            self.item_label.setStyleSheet(f"color:{AMBER_LINE}")

        if not accepted and path != ENTRY_NEW:
            if cands or path == ENTRY_EXISTING:
                self._button("قبول (Enter)", self.accept, bold=True)
            for cand in cands[:2]:
                name = cand["name"] or ""
                if len(name) > 22:
                    name = name[:21] + "…"
                label = f"{cand['code']} · {name}" if name else cand["code"]
                self._button(label,
                             lambda _=False, c=cand: self._pick(c["item_id"], c["code"],
                                                                c["name"]),
                             tooltip=cand["name"])
            if cands or path == ENTRY_EXISTING:
                self._button("رفض (Del)", self.reject,
                             tooltip="المرشح ده مش الصنف الصح")
            if (path == ENTRY_BLOCKED and "expiry_missing" in item.blockers
                    and item.supply_candidate):
                # the name reads like a supply, so a person can settle it here;
                # nothing is assumed, and the decision is recorded
                self._button("مستلزم بلا صلاحية", self.confirm_supply,
                             tooltip="صنف مستلزم: يُدخل و خانة الصلاحية فاضية")
            # the way forward when the shortlist is wrong or empty: search the
            # catalog by hand, never create an item as a fallback
            self._button("بحث في الأصناف", self.open_search,
                         tooltip="ابحث بالاسم أو الكود أو الباركود")
        self.actions.addStretch(1)

    def _fill_columns(self, item, path: str) -> None:
        """The three scanned values, each with its own colour for a miss."""
        m = item.match
        code = (m.code or "") if m is not None else ""
        if path == ENTRY_NEW:
            code, code_colour = "جديد", AMBER_LINE
        elif code:
            code_colour = GREEN_LINE
        else:
            code, code_colour = "—", RED_LINE
        self.code_col.setText(code)
        self.code_col.setStyleSheet(f"color:{code_colour}")

        if item.quantity is None:
            self.qty_col.setText("؟")
            self.qty_col.setStyleSheet(f"color:{RED_LINE}")
        else:
            self.qty_col.setText(f"{item.quantity:g}")
            self.qty_col.setStyleSheet(f"color:{GREEN_LINE}")

        # a supply is entered with the expiry cell empty; that is a decision,
        # so the column says so instead of showing a missing value
        if item.expiry:
            self.expiry_col.setText(expiry_label(item.expiry))
            self.expiry_col.setStyleSheet(f"color:{GREEN_LINE}")
        elif item.supply_override:
            self.expiry_col.setText("مستلزم")
            self.expiry_col.setStyleSheet(f"color:{AMBER_LINE}")
        else:
            self.expiry_col.setText("؟")
            self.expiry_col.setStyleSheet(f"color:{RED_LINE}")

    def _button(self, label: str, slot, bold: bool = False, tooltip: str = "") -> None:
        btn = QPushButton(label)
        btn.setFont(_font(10, bold))
        btn.setFixedHeight(24)
        if tooltip:
            btn.setToolTip(tooltip)
        btn.clicked.connect(slot)
        self.actions.addWidget(btn)

    def _show_existing(self, m, accepted: bool) -> None:
        if m is None:
            self.item_label.setText("مطابق بلا بيانات صنف")
            return
        # the code is what goes into the line; a barcode is only a note
        barcode = m.barcode_to_type or "بلا باركود"
        score = f"{m.score * 100:.0f}%" if m.score else "؟"
        extra = _diff_note(self.item.raw_name, m.name)
        tail = f" · فرق: {extra}" if extra else ""
        if accepted:
            self.item_label.setText(
                f"تم التأكيد: {m.name} · هيتكتب الكود {m.code} · "
                f"باركود بالكتالوج {barcode}{tail}")
        else:
            self.item_label.setText(
                f"مطابق {score} · كود {m.code} · {m.name} · "
                f"باركود بالكتالوج {barcode}{tail}"
                " — محتاج تأكيدك")
        self.item_label.setStyleSheet(f"color:{GREEN_LINE}")

    def _show_blocked(self, m, cands) -> None:
        """One short sentence in the row; the whole story behind it.

        He asked for the row to say what to do, not five reasons strung
        together. Everything the row used to print - every blocker, the conflict,
        what the reader saw and the first candidate's difference - is still one
        hover away.
        """
        item = self.item
        self.item_label.setText(one_reason(item.blockers))
        self.item_label.setStyleSheet(f"color:{RED_LINE}")
        detail = [" · ".join(BLOCK_LABELS_AR.get(b, b) for b in item.blockers)]
        if m and m.conflicts:
            detail.append("تعارض: " + m.conflicts[0].split(": ", 1)[-1])
        if cands:
            gap = _diff_note(item.raw_name, cands[0]["name"])
            if gap:
                detail.append("فرق المرشح الأول: " + gap)
        read_note = next((n for n in item.notes if n.startswith("قرأتها")), "")
        if read_note:
            detail.append(read_note)
        rejected = self.session.rejected_codes(item.line_no)
        if rejected:
            detail.append("رفضت: " + "، ".join(rejected))
        self.item_label.setToolTip("\n".join(detail))

    def _pick(self, item_id: int, code: str, name: str) -> None:
        self.session.choose_item(self.item.line_no, item_id, code, name)
        self.refresh()
        self.changed.emit()

    def accept(self) -> None:
        """Enter: settle this row with the candidate it is showing."""
        line = self.item.line_no
        if self.session.is_accepted(line):
            return
        m = self.item.match
        if m is not None and self.session.alternatives(line):
            ok = self.session.use_suggested_item(line)
        else:
            ok = True
            self.session.mark_accepted(line, "accepted in review")
        if ok:
            self.refresh()
            self.changed.emit()

    def confirm_supply(self) -> None:
        """A human confirms this line is a supply: entered with no expiry."""
        if self.session.mark_supply(self.item.line_no,
                                    "confirmed in review: supply"):
            self.refresh()
            self.changed.emit()

    def reject(self) -> None:
        """Del: that candidate is the wrong item. Show the next one."""
        if self.session.reject_candidate(self.item.line_no):
            self.refresh()
            self.changed.emit()

    def open_search(self) -> None:
        dlg = CatalogSearchDialog(self.session, self.item.line_no, self)
        if dlg.exec_() == QDialog.Accepted:
            self.refresh()
            self.changed.emit()


class CatalogSearchDialog(QDialog):
    """Manual catalog search: by name, code or barcode.

    A row the matcher could not settle must not push him towards creating an
    item. This is the search he does first; only an empty result makes "new
    item" the honest answer, and that stays a separate decision in the footer.
    """

    def __init__(self, session: ReviewSession, line_no: int, parent=None):
        super().__init__(parent)
        self.session = session
        self.line_no = line_no
        self.picked: Optional[dict] = None
        self.setLayoutDirection(Qt.RightToLeft)
        self.setWindowTitle(f"بحث في الأصناف - السطر {line_no}")
        self.resize(720, 470)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(8)
        item = session.item(line_no)
        title = QLabel(f"بحث في الأصناف - السطر {line_no}: {item.raw_name if item else ''}")
        title.setFont(_font(13, True))
        lay.addWidget(title)

        self.query = QLineEdit()
        self.query.setFont(_font(13))
        self.query.setMinimumHeight(34)
        self.query.setPlaceholderText("اكتب الاسم الإنجليزي أو الكود أو الباركود")
        self.query.textChanged.connect(self._search)
        lay.addWidget(self.query)

        self.results = QListWidget()
        self.results.setFont(_font(12))
        self.results.itemDoubleClicked.connect(lambda _i: self.pick())
        lay.addWidget(self.results, 1)

        self.note = QLabel("")
        self.note.setFont(_font(11))
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color:{GREY}")
        lay.addWidget(self.note)

        row = QHBoxLayout()
        row.addStretch(1)
        back = QPushButton("رجوع (Esc)")
        back.setFont(_font(12))
        back.setMinimumHeight(36)
        back.clicked.connect(self.reject)
        row.addWidget(back)
        self.choose_btn = QPushButton("اختيار (Enter)")
        self.choose_btn.setFont(_font(13, True))
        self.choose_btn.setMinimumHeight(36)
        self.choose_btn.setEnabled(False)
        self.choose_btn.setStyleSheet(
            "QPushButton { background:#1e8e3e; color:white; border-radius:8px; padding:0 18px; }"
            "QPushButton:disabled { background:#dadce0; color:#80868b; }")
        self.choose_btn.clicked.connect(self.pick)
        row.addWidget(self.choose_btn)
        lay.addLayout(row)

    def _search(self, text: str) -> None:
        self.results.clear()
        hits = self.session.search_catalog(text, 8)
        for hit in hits:
            label = f"كود {hit['code']}  ·  {hit['name']}"
            if hit.get("barcode"):
                label += f"  ·  باركود {hit['barcode']}"
            entry = QListWidgetItem(label)
            entry.setData(Qt.UserRole, hit)
            self.results.addItem(entry)
        if hits:
            self.results.setCurrentRow(0)
            self.note.setText(f"{len(hits)} صنف. اختار الصنف الصح بـ Enter.")
        elif len(text.strip()) >= 2:
            self.note.setText(
                "لا يوجد صنف بالاسم أو الباركود ده. جرّب الاسم الإنجليزي أو الكود. "
                "ولو مش موجود، الصنف الجديد قرار منفصل في الشريط السفلي، مش من هنا.")
        else:
            self.note.setText("اكتب حرفين على الأقل.")
        self.choose_btn.setEnabled(bool(hits))

    def pick(self) -> None:
        entry = self.results.currentItem()
        if entry is None:
            return
        hit = entry.data(Qt.UserRole)
        self.session.choose_item(self.line_no, hit["item_id"], hit["code"],
                                 hit["name"], hit.get("barcode", ""))
        self.picked = hit
        self.accept()


class EntryWindow(QMainWindow):
    def __init__(self, session: Optional[ReviewSession] = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("فواتير المشتريات")
        self.setLayoutDirection(Qt.RightToLeft)
        self.resize(1024, 720)
        self.session = session
        self.cards: List[RowCard] = []
        self.selected = 0
        # the launcher fills this in: the window asks for a file, it never opens
        # one itself and never touches the catalogue database
        self.on_import_catalog = None
        self.on_refresh_catalog = None

        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self.stack.addWidget(self._load_page())
        self.rows_page = self._rows_page()
        self.stack.addWidget(self.rows_page)
        if session is not None:
            self.load_session(session)

    def _load_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(40, 30, 40, 24)
        lay.addStretch(1)
        title = QLabel("فاتورة مشتريات")
        title.setFont(_font(26, True))
        title.setAlignment(Qt.AlignCenter)
        lay.addWidget(title)
        lay.addSpacing(24)
        pick = QPushButton("اختار صورة الفاتورة")
        self.pick_btn = pick
        pick.setFont(_font(17, True))
        pick.setMinimumHeight(64)
        pick.setStyleSheet(
            "QPushButton { background:#1a73e8; color:white; border-radius:10px; }"
            "QPushButton:hover { background:#1765cc; }")
        pick.clicked.connect(self.pick_invoice)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(pick, 2)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addSpacing(14)
        # the catalogue line: loaded, how many items, and when it was last read.
        # He asked whether he has to import it every time; this line is the
        # answer, in the place he asked it.
        self.catalog_note = QLabel("الكتالوج مش محمّل لسه.")
        self.catalog_note.setFont(_font(11))
        self.catalog_note.setAlignment(Qt.AlignCenter)
        self.catalog_note.setStyleSheet(f"color:{GREY}")
        self.catalog_note.setWordWrap(True)
        lay.addWidget(self.catalog_note)
        lay.addSpacing(10)
        # the catalogue import is a quiet link at the bottom: he needs it once,
        # not on every launch, and it is not part of the sentence on screen
        self.catalog_btn = QPushButton("استيراد كتالوج الأصناف")
        self.catalog_btn.setFont(_font(10))
        self.catalog_btn.setFlat(True)
        self.catalog_btn.setCursor(Qt.PointingHandCursor)
        self.catalog_btn.setStyleSheet(
            "QPushButton { border:none; background:transparent; color:#8a8a8a;"
            " text-decoration:underline; }")
        self.catalog_btn.clicked.connect(self.import_catalog)
        # reading the item list from Pharma Fly's own table needs no file from
        # him at all; the link only appears once that path exists on the machine
        self.refresh_btn = QPushButton("تحديث الكتالوج من Pharma Fly")
        self.refresh_btn.setFont(_font(10))
        self.refresh_btn.setFlat(True)
        self.refresh_btn.setCursor(Qt.PointingHandCursor)
        self.refresh_btn.setStyleSheet(
            "QPushButton { border:none; background:transparent; color:#8a8a8a;"
            " text-decoration:underline; }")
        self.refresh_btn.clicked.connect(self.refresh_catalog)
        self.refresh_btn.setVisible(False)
        cat_row = QHBoxLayout()
        cat_row.addStretch(1)
        cat_row.addWidget(self.catalog_btn)
        cat_row.addSpacing(18)
        cat_row.addWidget(self.refresh_btn)
        cat_row.addStretch(1)
        lay.addLayout(cat_row)
        lay.addStretch(2)
        self.status = QLabel("")
        self.status.setFont(_font(12))
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        return page

    def _rows_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)

        head = QHBoxLayout()
        self.header = QLabel("")
        self.header.setFont(_font(16, True))
        head.addWidget(self.header, 1)
        self.counter = QLabel("")
        self.counter.setFont(_font(12))
        self.counter.setStyleSheet(f"color:{GREY}")
        head.addWidget(self.counter)
        lay.addLayout(head)

        # the header: one strip, the same widths and margins as a row, so the
        # screen reads as a table and the eye can go straight down a column
        head_strip = QFrame()
        head_strip.setObjectName("rowhead")
        head_strip.setStyleSheet(
            "#rowhead { background:#f1f3f4; border-radius:6px; }")
        strip = QHBoxLayout(head_strip)
        strip.setContentsMargins(10, 4, 10, 4)
        strip.setSpacing(10)
        for text, width in (("الحالة", COL_STATE), ("الكود", COL_CODE),
                            ("الكمية", COL_QTY), ("الصلاحية", COL_EXPIRY)):
            cell = QLabel(text)
            cell.setFont(_font(10, True))
            cell.setStyleSheet(f"color:{GREY}")
            cell.setAlignment(Qt.AlignCenter)
            cell.setFixedWidth(width)
            strip.addWidget(cell)
        name_cell = QLabel("الصنف والسبب")
        name_cell.setFont(_font(10, True))
        name_cell.setStyleSheet(f"color:{GREY}")
        strip.addWidget(name_cell, 1)
        lay.addWidget(head_strip)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.rows_host = QWidget()
        self.rows_lay = QVBoxLayout(self.rows_host)
        self.rows_lay.setSpacing(8)
        self.rows_lay.addStretch(1)
        scroll.setWidget(self.rows_host)
        lay.addWidget(scroll, 1)

        foot = QHBoxLayout()
        # the new-item action is a plain link, at the opposite end of the footer
        # from the enter button, and it asks before it does anything
        self.new_btn = QPushButton("صنف جديد للسطر المحدد")
        self.new_btn.setFont(_font(11))
        self.new_btn.setFlat(True)
        self.new_btn.setCursor(Qt.PointingHandCursor)
        self.new_btn.setStyleSheet(
            "QPushButton { border:none; background:transparent; color:#8a5a00;"
            " text-decoration:underline; padding:4px 6px; }"
            "QPushButton:disabled { color:#9aa0a6; text-decoration:none; }")
        self.new_btn.setEnabled(False)
        self.new_btn.setToolTip("إجراء منفصل: لا يُنشئ صنفًا إلا بعد تأكيد صريح")
        self.new_btn.clicked.connect(self.make_new_for_selected)
        foot.addWidget(self.new_btn)
        foot.addStretch(1)
        # no hint line: the rows carry their one reason and nothing else
        foot.addSpacing(24)
        self.enter_btn = QPushButton("إدخال في Pharma Fly")
        self.enter_btn.setFont(_font(16, True))
        self.enter_btn.setMinimumHeight(56)
        self.enter_btn.setMinimumWidth(280)
        self.enter_btn.setEnabled(False)
        self.enter_btn.setToolTip("النسخة دي للمراجعة فقط. الإدخال التلقائي لسه مش جاهز.")
        self.enter_btn.setStyleSheet(
            "QPushButton { background:#1e8e3e; color:white; border-radius:10px; }"
            "QPushButton:disabled { background:#dadce0; color:#80868b; }")
        foot.addWidget(self.enter_btn)
        lay.addLayout(foot)
        return page

    def select_line(self, line_no: int) -> None:
        self.selected = max(0, min(len(self.cards) - 1, line_no - 1))
        for idx, card in enumerate(self.cards):
            card.set_selected(idx == self.selected)
        self.refresh_counts()

    def new_item_box(self, line: int, raw_name: str) -> QMessageBox:
        """The confirm that names the line before anything is created."""
        box = QMessageBox(self)
        box.setLayoutDirection(Qt.RightToLeft)
        box.setWindowTitle("صنف جديد")
        box.setIcon(QMessageBox.Question)
        box.setText(f"إنشاء صنف جديد للسطر {line}؟")
        box.setInformativeText(
            f"{raw_name}\n\n"
            "ده مش تصحيح لمطابقة. هيتعمل صنف جديد في Pharma Fly، "
            "وتكتب بياناته كاملة: الاسم والسعر والباركود.")
        yes = box.addButton("إنشاء الصنف", QMessageBox.AcceptRole)
        box.addButton("رجوع", QMessageBox.RejectRole)
        box.setDefaultButton(yes)
        box._yes_btn = yes
        return box

    def make_new_for_selected(self) -> None:
        """The one place a row becomes a new item, and only after a confirm."""
        if not self.cards:
            return
        card = self.cards[self.selected]
        line = card.item.line_no
        if self.session.entry_path(line) != ENTRY_BLOCKED:
            return
        if self.session.alternatives(line):
            # a candidate exists: accept it or search the catalog, never create
            return
        box = self.new_item_box(line, card.item.raw_name or "")
        box.exec_()
        if box.clickedButton() is not getattr(box, "_yes_btn", None):
            return
        self.session.set_entry_path(line, ENTRY_NEW, "قرار يدوي بعد تأكيد")
        card.refresh()
        self.refresh_counts()

    def set_pick_handler(self, fn) -> None:
        """The launcher owns the file dialog and the OCR run."""
        self.pick_handler = fn

    def set_busy(self, on: bool) -> None:
        self.pick_btn.setEnabled(not on)

    def import_catalog(self) -> None:
        """Ask the launcher for a catalogue file; it does the rest."""
        if self.on_import_catalog is not None:
            self.on_import_catalog()

    def set_status(self, text: str) -> None:
        self.status.setText(text)

    def set_catalog_status(self, text: str) -> None:
        """The grey line under the button: loaded, how many, last read when."""
        self.catalog_note.setText(text)

    def set_refresh_available(self, on: bool) -> None:
        self.refresh_btn.setVisible(bool(on))

    def refresh_catalog(self) -> None:
        if self.on_refresh_catalog is not None:
            self.on_refresh_catalog()

    def pick_invoice(self) -> None:
        handler = getattr(self, "pick_handler", None)
        if handler is not None:
            handler()
            return
        # no launcher attached (the renderer and the tests): say so plainly
        self.status.setText("اختيار الصورة وقراءتها في المشغّل.")

    def load_session(self, session: ReviewSession) -> None:
        self.session = session
        for card in self.cards:
            card.setParent(None)
        self.cards = []
        inv: Invoice = session.invoice
        # supplier and invoice number on one line, and a few words where the
        # page did not give us one of them
        number = inv.invoice_no.value or "رقم الفاتورة مش مقروء"
        supplier = inv.supplier_name.value or "المورد مش مقروء"
        self.header.setText(f"فاتورة {number}  ·  {supplier}")
        if not inv.items:
            # a photo the parser found no lines in: say so once, in plain
            # Arabic, instead of an empty page that looks broken
            self.empty_note = QLabel(
                "الصورة دي مقروءش منها ولا سطر.\n"
                "جرّب صورة أوضح، وخد الورقة كاملة من فوق.")
            self.empty_note.setFont(_font(14, True))
            self.empty_note.setAlignment(Qt.AlignCenter)
            self.empty_note.setStyleSheet(f"color:{GREY}")
            self.empty_note.setWordWrap(True)
            self.rows_lay.insertWidget(0, self.empty_note)
        for item in inv.items:
            card = RowCard(session, item)
            card.changed.connect(self.refresh_counts)
            card.selected.connect(self.select_line)
            self.rows_lay.insertWidget(self.rows_lay.count() - 1, card)
            self.cards.append(card)
        self.stack.setCurrentIndex(1)
        self.select_line(1)

    def refresh_counts(self) -> None:
        total = len(self.cards)
        settled = sum(1 for c in self.cards
                      if self.session.is_accepted(c.item.line_no))
        matched_waiting = sum(
            1 for c in self.cards
            if self.session.entry_path(c.item.line_no) != ENTRY_BLOCKED
            and not self.session.is_accepted(c.item.line_no))
        if total == 0:
            self.counter.setText("مفيش سطور")
            self.enter_btn.setEnabled(False)
            self.new_btn.setEnabled(False)
            return
        self.counter.setText(f"{settled} من {total} محسومة")
        all_settled = total > 0 and settled == total
        self.enter_btn.setEnabled(False)
        current = self.cards[self.selected] if self.cards else None
        can_create = bool(current) and self.session.entry_path(
            current.item.line_no) == ENTRY_BLOCKED and not self.session.alternatives(
            current.item.line_no)
        self.new_btn.setEnabled(can_create)
        if matched_waiting:
            self.counter.setText(
                f"{settled} من {total} محسومة  ·  {matched_waiting} محتاج تأكيدك")

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if not self.cards:
            return super().keyPressEvent(event)
        if key in (Qt.Key_Down, Qt.Key_Up):
            step = 1 if key == Qt.Key_Down else -1
            self.select_line(self.selected + 1 + step)
            return
        if key in (Qt.Key_Return, Qt.Key_Enter):
            self.cards[self.selected].accept()
            return
        if key in (Qt.Key_Delete, Qt.Key_Backspace):
            # one key to say "that is the wrong item", then look at the next
            self.cards[self.selected].reject()
            return
        if key == Qt.Key_S:
            self.select_line(self.selected + 2)
            return
        return super().keyPressEvent(event)
