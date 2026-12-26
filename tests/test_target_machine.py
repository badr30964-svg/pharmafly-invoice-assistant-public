"""Windows 7 / Python 3.8 target: backend choice, engine report, slow pages."""
from pharmafly_assistant.config import load_settings
from pharmafly_assistant.ocr.registry import engine_report
from pharmafly_assistant.review.qt_compat import choose_qt_backend


def test_windows_defaults_to_pyqt5():
    """PySide6 does not exist on Windows 7, so PyQt5 is the Windows choice."""
    assert choose_qt_backend("win32", {}, (3, 8)) == "PyQt5"
    assert choose_qt_backend("win32", {}, (3, 11)) == "PyQt5"


def test_python38_defaults_to_pyqt5_even_off_windows():
    assert choose_qt_backend("linux", {}, (3, 8)) == "PyQt5"


def test_newer_linux_machine_keeps_pyside6():
    assert choose_qt_backend("linux", {}, (3, 11)) == "PySide6"


def test_the_override_is_respected():
    assert choose_qt_backend("linux", {"PF_QT_API": "pyqt5"}, (3, 11)) == "PyQt5"
    assert choose_qt_backend("win32", {"PF_QT_API": "pyside6"}, (3, 11)) == "PySide6"


def test_engine_report_names_every_engine_and_says_why():
    report = engine_report(load_settings())
    assert set(report) == {"tesseract", "paddle", "cloud"}
    for name, info in report.items():
        assert "available" in info
        if not info["available"]:
            assert info["why"], f"{name} is unavailable without a reason"


def test_default_engine_is_tesseract():
    """Paddle is the better Arabic engine but not the default: the Windows 7
    machine cannot be relied on to run it."""
    assert load_settings().ocr.engine == "tesseract"
