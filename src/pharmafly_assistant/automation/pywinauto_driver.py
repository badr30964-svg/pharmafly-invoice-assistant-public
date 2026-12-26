"""Live driver for Pharma Fly (Windows only).

Design rules taken straight from the brief:
  * Pharma Fly is never modified: no file, no database, no configuration is
    written. The driver only types into the program's own screens, after the
    review step approved the invoice. Anything else is out of bounds;
  * the program's own structure comes first: every control is found by class and
    by its offset inside its parent, never by an absolute screen position and
    never by counting keystrokes;
  * the caret is proved before it is used. The purchase grid edits through one
    text box that moves to the focused cell, so its rectangle says which cell we
    are in, and `assert_cell` refuses to type anywhere else;
  * any unexpected state raises EntryAborted and leaves the invoice resumable;
  * the driver never presses Finish and never touches the database.

The win32 backend is deliberate: these are Visual Basic 6 windows (ThunderRT6*)
and an MSFlexGrid, which UI Automation barely sees. The capture of 2026-12-15
showed exactly that.

What the grid does NOT give us is a way to read the invoice back: the
MSFlexGrid's automation surface belongs to the VB6 program hosting it, not to a
second process. Reading values is the open question the accessibility probe
answers, so `read_invoice` is not implemented here yet and the batch refuses
rather than guessing.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Tuple

from .base import EntryAborted, StepRecord
from .grid_geometry import CellMismatch, GridGeometry, Rect
from .locators import Locators


class PharmaFlyUiaDriver:
    name = "win32"

    def __init__(self, locators: Locators, settle_ms: int = 350,
                 step_timeout: float = 8.0, verify: bool = True,
                 editor_timeout: float = 6.0):
        if not locators.complete:
            raise RuntimeError(
                "ملف المحددات غير مكتمل. شغّل probe.py على جهاز العمل أولًا. "
                f"الناقص: {', '.join(locators.missing())}")
        try:
            from pywinauto import Application  # type: ignore
        except ImportError as exc:  # pragma: no cover - Windows only
            raise RuntimeError("pywinauto غير مثبت: pip install pywinauto") from exc
        self._app_cls = Application
        self.loc = locators.data
        self._locators = locators
        self.settle = settle_ms / 1000.0
        self.timeout = step_timeout
        self.editor_timeout = editor_timeout
        self.verify = verify
        self.log: List[Dict[str, Any]] = []
        self._app = None
        self._win = None
        self._grid_geo: Optional[GridGeometry] = None

    def connect(self) -> None:
        spec = self.loc["main_window"]
        exe = spec.get("path") or (str(spec.get("process") or "") + ".exe")
        if exe == ".exe":
            raise EntryAborted("لا يوجد اسم برنامج في المحددات", step="connect")
        self._app = self._app_cls(backend="win32").connect(path=exe)
        self._win = self._app.window(
            class_name=self.loc["purchase_invoice_window"]["class_name"])

    def _wait(self) -> None:
        time.sleep(self.settle)

    def _record(self, step: str, ok: bool = True, **detail: Any) -> None:
        self.log.append({"step": step, "ok": ok, **detail})

    # the cell editor: where the caret is, and whether the line is editable
    def editor_state(self) -> Tuple[Rect, bool]:
        """The editor's rectangle and whether it accepts input right now.

        While the items list or any modal window is up, the line's editor goes
        disabled. That is a state we can wait on, instead of waiting a guessed
        number of seconds.
        """
        ctrl = self._win.child_window(**self.loc["cell_editor"])
        rect = ctrl.rectangle()
        rect = Rect(rect.left, rect.top, rect.width(), rect.height())
        try:
            enabled = bool(ctrl.is_enabled())
        except Exception:                    # noqa: BLE001 - backend surface
            enabled = True
        return rect, enabled

    def wait_for_editor(self, deadline: Optional[float] = None) -> Rect:
        """Wait until the line editor is enabled and its rectangle is steady."""
        limit = deadline if deadline is not None else self.editor_timeout
        end = time.time() + limit
        last: Optional[Rect] = None
        while time.time() < end:
            rect, enabled = self.editor_state()
            if enabled and last is not None and rect == last:
                return rect
            last = rect if enabled else None
            time.sleep(0.2)
        raise EntryAborted(
            "محرر السطر لا يستجيب: إمّا أن نافذة الأصناف ما زالت مفتوحة أو أن "
            "التركيز خارج الفاتورة", step="wait_for_editor")

    def geometry(self) -> GridGeometry:
        if self._grid_geo is None:
            grid = self._win.child_window(**self.loc["items_grid"])
            rect = grid.rectangle()
            self._grid_geo = GridGeometry.from_locators(
                self._locators,
                Rect(rect.left, rect.top, rect.width(), rect.height()))
            self._record("grid_geometry", ok=True,
                         geometry=self._grid_geo.describe())
        return self._grid_geo

    def assert_cell(self, row: int, column: str) -> Rect:
        """Prove the caret is in this cell, or stop before typing anything."""
        rect = self.wait_for_editor()
        try:
            self.geometry().assert_cell(rect, row, column)
        except CellMismatch as exc:
            raise EntryAborted(str(exc), step=f"assert_cell:{row}:{column}",
                               screen_state={"editor": rect.to_dict(),
                                             "found_row": exc.found_row,
                                             "found_column": exc.found_column}) from exc
        self._record(f"assert_cell:{row}:{column}", ok=True, editor=rect.to_dict())
        return rect

    def _type(self, locator_key: str, value: Any) -> None:
        ctrl = self._win.child_window(**self.loc[locator_key])
        ctrl.wait("ready", timeout=self.timeout)
        ctrl.set_focus()
        ctrl.type_keys("^a{DEL}" + str(value), with_spaces=True)
        self._wait()
        if self.verify:
            actual = ctrl.window_text()
            if str(actual).strip() != str(value).strip():
                raise EntryAborted(
                    f"القيمة لم تُكتب كما هي في {locator_key}: {actual!r} != {value!r}",
                    step=locator_key)

    def enter_invoice(self, payload: Dict[str, Any]) -> List[StepRecord]:
        self.connect()
        self._type("supplier_field", payload.get("supplier", ""))
        self._type("invoice_no_field", payload.get("invoice_no", ""))
        if payload.get("invoice_date"):
            self._type("invoice_date_field", payload["invoice_date"])

        geometry = self.geometry()
        self._record("grid_ready", ok=True, geometry=geometry.describe())
        for idx, item in enumerate(payload.get("items", []), start=1):
            # the cell sequence is still unrecorded: what is known is that Enter
            # confirms the item choice, that the items list opens by itself and
            # that focus returns to the line's second cell. What is not known is
            # which key moves the caret between cells, so nothing is typed here.
            raise EntryAborted(
                "إدخال الأصناف يحتاج تسلسل المفاتيح الحقيقي من جهاز العمل: "
                "المعروف أن Enter يؤكد اختيار الصنف وأن قائمة الأصناف تُفتح "
                "وحدها، وغير المعروف أي مفتاح ينقل المؤشر بين الخلايا.",
                step=f"enter_item:{idx}")
        return [StepRecord(step=s["step"], ok=s["ok"], detail=s) for s in self.log]

    def read_invoice(self) -> Dict[str, Any]:
        """Not implemented: the grid gives placement, not values.

        Whether the MSFlexGrid exposes its cells to accessibility is the open
        question. Until it is answered, the batch has nothing to reconcile
        against on the real screen, so it refuses instead of pretending.
        """
        raise EntryAborted(
            "قراءة الفاتورة من الشاشة غير متاحة بعد: شبكة MSFlexGrid تعطي موضع "
            "المؤشر لا قيم الخلايا. يلزم تشغيل فحص إمكانية الوصول أولًا.",
            step="read_invoice")

    def grid_row_count(self) -> int:
        """Rows already on the invoice, from the geometry alone.

        The grid's visible height and row pitch give a ceiling, not a count, so
        this refuses rather than reporting a number it cannot stand behind.
        """
        raise EntryAborted(
            "عدد السطور الموجودة لا يمكن قراءته من الشاشة بعد (لا قراءة للقيم).",
            step="grid_row_count")
