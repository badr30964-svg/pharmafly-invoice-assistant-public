"""The review window (module 9 of the brief).

Arabic RTL desktop UI: the invoice photo on one side, the extracted data on the
other, confidence-coloured matches, the validation list, and one approve button
that stays disabled while anything blocking is unresolved.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

from ..config import Settings
from ..entry_paths import ENTRY_EXISTING, ENTRY_NEW, LABELS_AR
from ..messages_ar import (NOTHING_SAVED_YET_AR, PER_CELL_ONLY_AR,
                           REVIEW_SAVE_LABEL_AR, REVIEW_SAVED_FILE_AR)
from .qt_compat import QT_API, QT_NOTE, Qt, QtGui, QtWidgets
from .viewmodel import ReviewSession

CONF_COLORS = {
    "high": "#d7f5dd",
    "medium": "#fff2cc",
    "low": "#ffd9d9",
    "none": "#ffcccc",
}


class ImagePane(QtWidgets.QGraphicsView):
    """Zoomable invoice photo."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene = QtWidgets.QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHints(QtGui.QPainter.SmoothPixmapTransform |
                            QtGui.QPainter.Antialiasing)
        self.setDragMode(QtWidgets.QGraphicsView.ScrollHandDrag)
        self.setBackgroundBrush(QtGui.QColor("#f4f4f4"))

    def load(self, path: str) -> bool:
        pix = QtGui.QPixmap(path)
        if pix.isNull():
            return False
        self._scene.clear()
        self._scene.addPixmap(pix)
        self.fitInView(self._scene.itemsBoundingRect(), Qt.KeepAspectRatio)
        return True

    def wheelEvent(self, event):  # zoom with the wheel
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.scale(factor, factor)


class ReviewWindow(QtWidgets.QMainWindow):
    COLUMNS = ["#", "المسار", "الاسم في الفاتورة", "الصنف المطابق",
               "الكود المكتوب", "الكمية", "سعر الشراء", "الصلاحية", "الثقة"]
    PATH_SHORT = {ENTRY_EXISTING: "موجود", ENTRY_NEW: "جديد"}
    PATH_COLOR = {ENTRY_EXISTING: "#e3eefc", ENTRY_NEW: "#fdeccf"}
    # column -> InvoiceItem field, and whether it is typed by a human
    EDITABLE = {2: "raw_name", 4: "barcode", 5: "quantity", 6: "unit_price",
                7: "expiry"}

    def __init__(self, session: ReviewSession, settings: Settings):
        super().__init__()
        self.session = session
        self.settings = settings
        self.setWindowTitle("مراجعة فاتورة مشتريات - Pharma Fly Assistant")
        self.resize(1400, 860)
        self.setLayoutDirection(Qt.RightToLeft)

        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        outer = QtWidgets.QHBoxLayout(central)

        # ---- right side: data -----------------------------------------
        right = QtWidgets.QVBoxLayout()
        outer.addLayout(right, 3)

        title = QtWidgets.QLabel(f"فاتورة: {Path(session.source_path).name}")
        title.setStyleSheet("font-size:16px;font-weight:600;")
        right.addWidget(title)

        head = QtWidgets.QGroupBox("بيانات الفاتورة")
        form = QtWidgets.QFormLayout(head)
        self.header_widgets = {}
        for key, label in [("supplier_name", "المورد"), ("invoice_no", "رقم الفاتورة"),
                           ("invoice_date", "التاريخ"), ("grand_total", "إجمالي الفاتورة")]:
            edit = QtWidgets.QLineEdit(str(getattr(session.invoice, key).value or ""))
            edit.editingFinished.connect(
                lambda k=key, e=edit: session.set_header(k, e.text().strip() or None))
            form.addRow(label, edit)
            self.header_widgets[key] = edit
        right.addWidget(head)

        table_box = QtWidgets.QGroupBox("الأصناف")
        tlayout = QtWidgets.QVBoxLayout(table_box)
        self._loading = False
        self.table = QtWidgets.QTableWidget(len(session.invoice.items), len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(
            2, QtWidgets.QHeaderView.Stretch)
        self._fill_table()
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.cellDoubleClicked.connect(self._on_cell_double_clicked)
        tlayout.addWidget(self.table)
        right.addWidget(table_box, 1)

        issues_box = QtWidgets.QGroupBox("التحقق قبل الإدخال")
        ilayout = QtWidgets.QVBoxLayout(issues_box)
        self.issues = QtWidgets.QListWidget()
        self._fill_issues()
        ilayout.addWidget(self.issues)
        right.addWidget(issues_box, 1)

        # his instruction, 17 December 2026: the automation types and stops, and
        # the save is his. The line sits above the buttons so the screen cannot be
        # mistaken for a saved invoice.
        self.not_saved = QtWidgets.QLabel(NOTHING_SAVED_YET_AR)
        self.not_saved.setWordWrap(True)
        self.not_saved.setStyleSheet(
            "padding:8px 10px;background:#fff4d6;border:1px solid #e0c060;")
        right.addWidget(self.not_saved)
        self.per_cell = QtWidgets.QLabel(PER_CELL_ONLY_AR)
        self.per_cell.setWordWrap(True)
        right.addWidget(self.per_cell)

        buttons = QtWidgets.QHBoxLayout()
        self.approve_btn = QtWidgets.QPushButton("اعتماد وإدخال في Pharma Fly")
        self.approve_btn.setStyleSheet(
            "padding:10px 18px;font-weight:600;background:#1f7a3f;color:white;")
        self.approve_btn.setEnabled(session.can_approve)
        self.approve_btn.clicked.connect(self._approve)
        self.save_btn = QtWidgets.QPushButton(REVIEW_SAVE_LABEL_AR)
        self.save_btn.clicked.connect(self._save)
        buttons.addWidget(self.approve_btn)
        buttons.addWidget(self.save_btn)
        buttons.addStretch(1)
        right.addLayout(buttons)

        # ---- left side: the photo -------------------------------------
        left = QtWidgets.QVBoxLayout()
        outer.addLayout(left, 2)
        self.image = ImagePane()
        if session.source_path:
            self.image.load(session.source_path)
        left.addWidget(self.image, 1)
        hint = QtWidgets.QLabel(
            "الصنف الموجود: يُكتب كود الصنف ثم الكمية ثم الصلاحية، وPharma Fly يُظهر الاسم ويحسب السعر.\n"
            "الصنف الجديد: الاسم والسعر والصلاحية والباركود مطلوبة.\n"
            "انقر مرتين على خانة «الصنف المطابق» لتغيير الصنف قبل الإدخال.\n"
            "الخانات الرمادية لا تُكتب: إما أن Pharma Fly يحسبها أو أنها ليست من إدخال هذا المسار.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#555;")
        left.addWidget(hint)

    def _fill_table(self) -> None:
        self._loading = True
        for row, item in enumerate(self.session.invoice.items):
            line = item.line_no
            path = self.session.entry_path(line)
            is_new = path == ENTRY_NEW
            editable = set(self.session.editable_fields(line))
            matched = self.session.matched_item(line)
            matched_text = ""
            if matched.get("code") or matched.get("name"):
                matched_text = f"{matched.get('code','')} - {matched.get('name','')}".strip(" -")
            elif matched.get("suggested_code") or matched.get("suggested_name"):
                matched_text = ("مقترح: " + f"{matched.get('suggested_code','')} - "
                                f"{matched.get('suggested_name','')}").strip(" -")
            values = [
                str(line),
                self.PATH_SHORT.get(path, path),
                item.raw_name,
                matched_text,
                # what actually goes into the code cell: the catalogue code for
                # an existing item, the barcode a human scans for a new one
                (matched.get("code") or "") if not is_new else (item.barcode or ""),
                "" if item.quantity is None else f"{item.quantity:g}",
                "" if item.unit_price is None else f"{item.unit_price:g}",
                item.expiry or "",
                (f"{matched.get('band','')} {matched.get('score',0):.2f}"
                 if matched else ""),
            ]
            for col, val in enumerate(values):
                cell = QtWidgets.QTableWidgetItem(val)
                if col in (5, 6):
                    cell.setTextAlignment(Qt.AlignCenter)
                field = self.EDITABLE.get(col)
                can_edit = bool(field) and field in editable
                flags = Qt.ItemIsSelectable | Qt.ItemIsEnabled
                if can_edit:
                    flags |= Qt.ItemIsEditable
                cell.setFlags(flags)
                if field and not can_edit:
                    cell.setForeground(QtGui.QColor("#8a8a8a"))
                    if path == ENTRY_EXISTING:
                        cell.setToolTip("يحسبها Pharma Fly من الكمية - لا تُكتب")
                if col == 8 and item.match:
                    cell.setBackground(QtGui.QColor(CONF_COLORS.get(item.match.band, "#fff")))
                    cell.setToolTip(" | ".join(item.match.reasons))
                if col == 1:
                    cell.setTextAlignment(Qt.AlignCenter)
                    cell.setBackground(QtGui.QColor(self.PATH_COLOR.get(path, "#fff")))
                    tip = LABELS_AR.get(path, path)
                    if item.match:
                        tip += "\n" + " | ".join(item.match.reasons[:4])
                    cell.setToolTip(tip)
                if is_new and col == 4 and not item.barcode:
                    cell.setBackground(QtGui.QColor("#ffd9d9"))
                    cell.setToolTip("صنف جديد: أكّد الباركود أو امسحه")
                if item.user_edited:
                    cell.setForeground(QtGui.QColor("#0b5394"))
                self.table.setItem(row, col, cell)
        # the item name is the field that decides the entry, so it keeps the
        # space; the rest get fixed widths that fit the labels
        widths = {0: 34, 1: 64, 2: 170, 4: 118, 5: 56, 6: 84, 7: 84, 8: 74}
        for col, w in widths.items():
            self.table.setColumnWidth(col, w)
        self.table.horizontalHeader().setSectionResizeMode(
            3, QtWidgets.QHeaderView.Stretch)
        self._loading = False

    def _on_cell_double_clicked(self, row: int, col: int) -> None:
        """Double-click the matched item to pick a different one."""
        if col != 3:
            return
        line = self.session.invoice.items[row].line_no
        options = self.session.alternatives(line)
        if not options:
            QtWidgets.QMessageBox.information(
                self, "لا اقتراحات",
                "لا توجد أصناف بديلة مقترحة لهذا السطر. صحّح الاسم في الفاتورة أولًا.")
            return
        labels = [f"{o['code']} - {o['name']} ({o['score']:.2f})" for o in options]
        choice, ok = QtWidgets.QInputDialog.getItem(
            self, "اختيار الصنف", "الصنف المطابق:", labels, 0, False)
        if not ok:
            return
        picked = options[labels.index(choice)]
        self.session.choose_item(line, picked["item_id"], picked["code"],
                                 picked["name"])
        self.session.revalidate()
        self._fill_table()
        self._fill_issues()
        self.approve_btn.setEnabled(self.session.can_approve)

    def _on_item_changed(self, cell) -> None:
        if self._loading:
            return
        field = self.EDITABLE.get(cell.column())
        if not field:
            return
        item = self.session.invoice.items[cell.row()]
        text = cell.text().strip()
        self.session.set_field(item.line_no, field, text)
        if field == "barcode" and text:
            # a barcode typed by hand: point the line at that item if it exists
            self.session.resolve_barcode(item.line_no, text)
        self.session.revalidate()
        self._fill_issues()
        self.approve_btn.setEnabled(self.session.can_approve)

    def _fill_issues(self) -> None:
        self.issues.clear()
        for issue in self.session.report.issues:
            mark = "⛔" if issue.severity == "blocking" else "⚠️"
            it = QtWidgets.QListWidgetItem(f"{mark} {issue.message_ar}")
            if issue.severity == "blocking":
                it.setForeground(QtGui.QColor("#a40000"))
            self.issues.addItem(it)
        if not self.session.report.issues:
            self.issues.addItem(QtWidgets.QListWidgetItem("✅ لا توجد ملاحظات"))

    def _approve(self) -> None:
        payload = self.session.approve()
        out = self.settings.review / f"{self.session.job_id}.approved.json"
        import json
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        QtWidgets.QMessageBox.information(
            self, "تم الاعتماد",
            f"تم حفظ البيانات المعتمدة في:\n{out}\n\n"
            "الإدخال في Pharma Fly يبدأ من هذه الشاشة بعد التأكد من فتح شاشة الفاتورة.")
        self.approve_btn.setEnabled(False)

    def _save(self) -> None:
        path = self.settings.review / f"{self.session.job_id}.review.json"
        self.session.save(path)
        QtWidgets.QMessageBox.information(
            self, "حفظ المراجعة عندنا",
            REVIEW_SAVED_FILE_AR.format(path=path))


def run_review(job_json: str, settings: Settings, screenshot: Optional[str] = None) -> int:
    # say which Qt binding is in use: on the Windows 7 machine it is PyQt5,
    # and a silent swap would hide a difference the user would feel later
    print(f"review UI backend: {QT_API}")
    if QT_NOTE:
        print(f"note: {QT_NOTE}")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
    session = ReviewSession.load(job_json, settings)
    win = ReviewWindow(session, settings)
    if screenshot:
        win.show()
        app.processEvents()
        for _ in range(3):
            app.processEvents()
        pix = win.grab()
        Path(screenshot).parent.mkdir(parents=True, exist_ok=True)
        pix.save(screenshot)
        print(f"screenshot: {screenshot} ({pix.width()}x{pix.height()})")
        win.close()
        return 0
    win.show()
    return app.exec()
