"""Qt import shim.

The pharmacy PC runs Windows 7, where PySide6 cannot be installed at all: it
needs Python 3.9+ and Windows 10+. So the review window defaults to PyQt5
there, and it says which backend it loaded instead of falling back quietly -
a silent swap is how a window ends up behaving differently than the one we
tested.

Override with PF_QT_API=pyside6 or PF_QT_API=pyqt5 when a machine really has
the other one.
"""
from __future__ import annotations

import os
import sys

QT_API = ""
QT_NOTE = ""


def choose_qt_backend(platform: str | None = None, env: dict | None = None,
                      py_version: tuple | None = None) -> str:
    """Which Qt binding to load, before trying: PyQt5 on the Windows 7 target."""
    platform = platform if platform is not None else sys.platform
    env = env if env is not None else os.environ
    py_version = py_version if py_version is not None else sys.version_info[:2]
    forced = (env.get("PF_QT_API") or "").strip().lower()
    if forced in ("pyqt5", "pyside6"):
        return "PyQt5" if forced == "pyqt5" else "PySide6"
    # Windows 7 era: win32 platform or a Python old enough to be the 3.8 ceiling
    if platform.startswith("win") or tuple(py_version) < (3, 9):
        return "PyQt5"
    return "PySide6"


def _load(name: str):
    if name == "PyQt5":
        from PyQt5 import QtCore, QtGui, QtWidgets  # type: ignore
        from PyQt5.QtCore import Qt  # type: ignore
        return QtCore, QtGui, QtWidgets, Qt
    from PySide6 import QtCore, QtGui, QtWidgets  # type: ignore
    from PySide6.QtCore import Qt  # type: ignore
    return QtCore, QtGui, QtWidgets, Qt


_preferred = choose_qt_backend()
try:
    QtCore, QtGui, QtWidgets, Qt = _load(_preferred)
    QT_API = _preferred
except Exception:                     # the other binding, but never silently
    _other = "PySide6" if _preferred == "PyQt5" else "PyQt5"
    QtCore, QtGui, QtWidgets, Qt = _load(_other)
    QT_API = _other
    QT_NOTE = (f"{_preferred} غير مثبت على هذا الجهاز - استُخدم {_other}. "
               f"على Windows 7 مع Python 3.8 المتوقع هو PyQt5؛ "
               f"لتثبيت الاختيار: PF_QT_API.")

Signal = QtCore.Signal if hasattr(QtCore, "Signal") else QtCore.pyqtSignal
__all__ = ["QtCore", "QtGui", "QtWidgets", "Qt", "Signal", "QT_API", "QT_NOTE",
           "choose_qt_backend"]
