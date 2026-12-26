"""The front door: drop an image anywhere, browse to it, or watch a folder.

Any path on disk works (a USB stick, Downloads, a network share). The file is
read where it is. This window never creates, moves or renames anything beside
it, and a refused page says so in Arabic, tells him how to retake it, and offers
a retry button, so he never hunts through a Processing folder.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import List, Optional

from ..config import Settings
from ..imaging.preprocess import OrientationUncertain
from ..logging_setup import log_failure
from ..intake.source import check_source, dropped_paths
from ..intake.watcher import FolderIntake, IMAGE_SUFFIXES
from .qt_compat import QtCore, QtWidgets, Qt, Signal

from ..parsing.supplier_templates import (NotAPurchaseInvoice,  # noqa: E402
                                             TableNotFound)
from ..messages_ar import ORIENTATION_REFUSAL_AR as REFUSAL_AR
RETAKE_AR = ("للتصوير الجيد: الورقة كاملة داخل الصورة، مسطّحة، والهاتف فوقها مباشرة، "
             "وإضاءة متساوية بلا ظلّ. إذا كانت الفاتورة طويلة فصوّرها على نصفين متداخلين.")
FAILED_AR = "تعذّرت معالجة هذه الصورة. جرّب صورة أخرى أو أعد التصوير."


def process_path(path, settings: Settings, intake: FolderIntake, process=None) -> dict:
    """Run one file end to end. Never raises; returns what the window shows.

    {"ok": True, "review_json": ..., "duplicate": bool} or
    {"ok": False, "message_ar": ..., "retake_ar": ...}
    """
    src, reason = check_source(path)
    if src is None:
        return {"ok": False, "message_ar": reason, "retake_ar": ""}
    if process is None:
        from ..bootstrap import process_file as process
    try:
        item = intake.inspect(src)
        res = process(src, settings)
    except OrientationUncertain:
        return {"ok": False, "message_ar": REFUSAL_AR, "retake_ar": RETAKE_AR}
    except TableNotFound as exc:
        return {"ok": False, "message_ar": str(exc), "retake_ar": ""}
    except NotAPurchaseInvoice as exc:
        # the page named itself a price list: say so plainly and take nothing
        return {"ok": False, "message_ar": str(exc), "retake_ar": ""}
    except Exception as exc:                                  # noqa: BLE001
        log_failure("intake: process_file", exc)
        return {"ok": False, "message_ar": FAILED_AR, "retake_ar": RETAKE_AR,
                "detail": str(exc)}
    intake.register(item)
    return {"ok": True, "review_json": res.review_json,
            "duplicate": bool(item.duplicate_of), "source": str(src)}


class _Worker(QtCore.QThread):
    done = Signal(dict)

    def __init__(self, path, settings, intake_db, parent=None):
        super().__init__(parent)
        self._path, self._settings, self._db = path, settings, intake_db

    def run(self):
        # own connection: sqlite handles do not cross threads
        intake = FolderIntake(Path(self._path).parent, None, self._db,
                              create_inbox=False)
        self.done.emit(process_path(self._path, self._settings, intake))


class DropZone(QtWidgets.QLabel):
    def __init__(self, on_files):
        super().__init__("اسحب صورة الفاتورة وأفلتها هنا\nمن أي مجلد أو من الفلاشة")
        self._on_files = on_files
        self.setAcceptDrops(True)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(170)
        self._style(False)

    def _style(self, hot: bool):
        self.setStyleSheet("border:3px dashed %s;border-radius:12px;font-size:18px;"
                           "background:%s;color:#334;" %
                           ("#1f7a3f" if hot else "#8899aa", "#e6f6ea" if hot else "#f7f9fb"))

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._style(True)

    def dragLeaveEvent(self, e):
        self._style(False)

    def dropEvent(self, e):
        self._style(False)
        paths = dropped_paths(e.mimeData().urls())
        if paths:
            e.acceptProposedAction()
            self._on_files(paths)


class IntakeWindow(QtWidgets.QMainWindow):
    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self.setWindowTitle("Pharma Fly Assistant - إدخال فاتورة")
        self.setLayoutDirection(Qt.RightToLeft)
        self.resize(720, 520)
        self._queue: List[str] = []
        self._busy = False
        self._last: Optional[str] = None
        self._worker = None
        self._review = None
        self._watch_dir: Optional[Path] = None
        self._watch_seen: set = set()
        self._cfg = settings.data_root / "intake.json"

        box = QtWidgets.QWidget()
        self.setCentralWidget(box)
        lay = QtWidgets.QVBoxLayout(box)
        self.drop = DropZone(self.add_files)
        lay.addWidget(self.drop)

        row = QtWidgets.QHBoxLayout()
        self.browse_btn = QtWidgets.QPushButton("اختيار صورة من الجهاز...")
        self.browse_btn.clicked.connect(self.browse)
        self.watch_btn = QtWidgets.QPushButton("مراقبة مجلد (اختياري)...")
        self.watch_btn.clicked.connect(self.pick_watch_folder)
        self.stop_btn = QtWidgets.QPushButton("إيقاف المراقبة")
        self.stop_btn.clicked.connect(self.stop_watching)
        self.stop_btn.setVisible(False)
        for b in (self.browse_btn, self.watch_btn, self.stop_btn):
            row.addWidget(b)
        lay.addLayout(row)

        self.status = QtWidgets.QLabel("جاهز.")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("font-size:15px;")
        lay.addWidget(self.status)

        self.refusal = QtWidgets.QGroupBox("تعذّرت قراءة الصورة")
        self.refusal.setStyleSheet("QGroupBox{color:#a40000;font-weight:600;}")
        rl = QtWidgets.QVBoxLayout(self.refusal)
        self.refusal_msg = QtWidgets.QLabel("")
        self.refusal_msg.setWordWrap(True)
        self.retake_msg = QtWidgets.QLabel("")
        self.retake_msg.setWordWrap(True)
        self.retake_msg.setStyleSheet("color:#444;")
        rl.addWidget(self.refusal_msg)
        rl.addWidget(self.retake_msg)
        rrow = QtWidgets.QHBoxLayout()
        self.retry_btn = QtWidgets.QPushButton("إعادة المحاولة بنفس الصورة")
        self.retry_btn.clicked.connect(self.retry)
        self.other_btn = QtWidgets.QPushButton("اختيار صورة أخرى...")
        self.other_btn.clicked.connect(self.browse)
        rrow.addWidget(self.retry_btn)
        rrow.addWidget(self.other_btn)
        rl.addLayout(rrow)
        self.refusal.setVisible(False)
        lay.addWidget(self.refusal)
        lay.addStretch(1)

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._poll_watch)
        self._load_cfg()

    # ---- entry points ------------------------------------------------
    def browse(self):
        start = ""
        if self._last:
            start = str(Path(self._last).parent)
        exts = " ".join("*" + s for s in sorted(IMAGE_SUFFIXES))
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self, "اختر صورة الفاتورة", start,
            f"صور وPDF ({exts});;كل الملفات (*.*)")
        if paths:
            self.add_files(paths)

    def add_files(self, paths):
        for p in paths:
            self._queue.append(str(p))
        self._next()

    def retry(self):
        if self._last:
            self.add_files([self._last])

    # ---- processing --------------------------------------------------
    def _next(self):
        if self._busy or not self._queue:
            return
        path = self._queue.pop(0)
        src, reason = check_source(path)
        if src is None:
            self._show_refusal({"message_ar": reason, "retake_ar": ""}, path)
            return self._next()
        self._busy = True
        self._last = str(src)
        self.refusal.setVisible(False)
        self.status.setText(f"جارٍ قراءة {src.name} ... قد يستغرق دقيقة.")
        self._worker = _Worker(str(src), self.settings, self.settings.jobs_db, self)
        self._worker.done.connect(self._finished)
        self._worker.start()

    def _finished(self, result: dict):
        self._busy = False
        if result.get("ok"):
            msg = "تمت القراءة."
            if result.get("duplicate"):
                msg += " تنبيه: هذه الصورة سبق إدخالها."
            self.status.setText(msg)
            self.refusal.setVisible(False)
            self._open_review(result["review_json"])
        else:
            self._show_refusal(result, self._last)
        self._next()

    def _show_refusal(self, result: dict, path):
        self.status.setText("")
        self.refusal_msg.setText(result.get("message_ar", FAILED_AR))
        self.retake_msg.setText(result.get("retake_ar", ""))
        self.retry_btn.setEnabled(bool(path) and Path(str(path)).is_file())
        self.refusal.setVisible(True)

    def _open_review(self, review_json: str):
        from .app import ReviewWindow
        from .viewmodel import ReviewSession
        session = ReviewSession.load(review_json, self.settings)
        self._review = ReviewWindow(session, self.settings)
        self._review.show()

    # ---- optional watched folder (any folder, read-only) --------------
    def pick_watch_folder(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "اختر المجلد المراقَب")
        if d:
            self.start_watching(d)

    def start_watching(self, folder: str):
        self._watch_dir = Path(folder)
        # files already there are not processed: only ones that arrive later
        self._watch_seen = {p.name for p in self._list(self._watch_dir)}
        self.timer.start(3000)
        self.stop_btn.setVisible(True)
        self.status.setText(f"المراقبة تعمل على: {folder}\nلن يُنقل أو يُكتب أي شيء في هذا المجلد.")
        self._save_cfg()

    def stop_watching(self):
        self.timer.stop()
        self._watch_dir = None
        self.stop_btn.setVisible(False)
        self.status.setText("توقفت المراقبة.")
        self._save_cfg()

    @staticmethod
    def _list(folder: Path):
        try:
            return [p for p in sorted(folder.iterdir())
                    if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES]
        except OSError:
            return []

    def _poll_watch(self):
        if not self._watch_dir:
            return
        for p in self._list(self._watch_dir):
            if p.name not in self._watch_seen:
                self._watch_seen.add(p.name)
                self.add_files([str(p)])

    def _load_cfg(self):
        try:
            d = json.loads(self._cfg.read_text(encoding="utf-8"))
            if d.get("watch") and Path(d["watch"]).is_dir():
                self.start_watching(d["watch"])
        except Exception:                                      # noqa: BLE001
            pass

    def _save_cfg(self):
        try:
            self._cfg.parent.mkdir(parents=True, exist_ok=True)
            self._cfg.write_text(json.dumps(
                {"watch": str(self._watch_dir) if self._watch_dir else ""}),
                encoding="utf-8")
        except OSError:
            pass


def run_intake(settings: Settings, screenshot: Optional[str] = None) -> int:
    settings.ensure_dirs()
    # Arabic reading data, checked before any window opens: without it the engine
    # reads Arabic as Latin junk and the screen would look like a bad photo
    from ..ocr import tessdata
    directory = Path(settings.ocr.tessdata_dir) if settings.ocr.tessdata_dir else None
    tessdata.apply_to_environment(directory)
    data_refusal = tessdata.check(directory)
    if data_refusal is not None:
        print(data_refusal, file=sys.stderr)
        return 4
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
    win = IntakeWindow(settings)
    win.show()
    if screenshot:
        for _ in range(3):
            app.processEvents()
        win.grab().save(screenshot)
        win.close()
        return 0
    return app.exec_() if hasattr(app, "exec_") else app.exec()
