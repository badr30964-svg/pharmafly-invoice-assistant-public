"""Any folder works, and his folder is never touched."""
import hashlib

import pytest
from PIL import Image

from pharmafly_assistant.config import load_settings
from pharmafly_assistant.imaging.preprocess import OrientationUncertain
from pharmafly_assistant.intake.source import check_source
from pharmafly_assistant.intake.watcher import FolderIntake
from pharmafly_assistant.review import intake_window as iw


def snapshot(folder):
    out = {}
    for p in sorted(folder.rglob("*")):
        st = p.stat()
        out[str(p.relative_to(folder))] = (st.st_size, st.st_mtime_ns,
                                           hashlib.sha256(p.read_bytes()).hexdigest()
                                           if p.is_file() else "")
    return out


@pytest.fixture()
def env(tmp_path):
    s = load_settings()
    s.paths.data_root = str(tmp_path / "appdata")
    s.ensure_dirs()
    usb = tmp_path / "USB_E" / "photos from phone"      # not the Inbox, odd name
    usb.mkdir(parents=True)
    img = usb / "فاتورة 1.jpg"
    Image.new("RGB", (400, 300), "white").save(img)
    intake = FolderIntake(usb, None, s.jobs_db, create_inbox=False)
    return s, usb, img, intake


class Res:
    review_json = "x.json"


def test_file_in_any_folder_is_processed_and_source_untouched(env):
    s, usb, img, intake = env
    before = snapshot(usb)
    out = iw.process_path(img, s, intake, process=lambda p, st: Res())
    assert out["ok"] and out["source"] == str(img)
    assert snapshot(usb) == before            # no new file, no move, same mtime/bytes


def test_refused_page_gives_arabic_refusal_and_retake(env):
    s, usb, img, intake = env
    before = snapshot(usb)

    def refuse(p, st):
        e = OrientationUncertain.__new__(OrientationUncertain)
        RuntimeError.__init__(e, "undecided")
        raise e
    out = iw.process_path(img, s, intake, process=refuse)
    assert not out["ok"]
    assert out["message_ar"] == iw.REFUSAL_AR and out["retake_ar"] == iw.RETAKE_AR
    assert snapshot(usb) == before and img.exists()
    # a refused page is not remembered as entered, so a retake is not a "duplicate"
    assert intake.inspect(img).duplicate_of is None


def test_other_failure_never_raises(env):
    s, usb, img, intake = env

    def boom(p, st):
        raise RuntimeError("x")
    assert iw.process_path(img, s, intake, process=boom)["ok"] is False


def test_bad_sources_are_refused_in_arabic(tmp_path):
    (tmp_path / "a.txt").write_text("hi")
    (tmp_path / "e.jpg").write_bytes(b"")
    for p in (tmp_path / "none.jpg", tmp_path / "a.txt", tmp_path / "e.jpg", ""):
        path, why = check_source(p)
        assert path is None and why


def test_watch_register_does_not_move(env):
    s, usb, img, intake = env
    before = snapshot(usb)
    item = intake.scan()[0]
    intake.register(item)
    assert snapshot(usb) == before
    assert intake.scan()[0].duplicate_of is not None


def test_real_drop_event_reaches_the_queue(env, monkeypatch):
    import sys
    from pharmafly_assistant.review.qt_compat import QtCore, QtWidgets
    s, usb, img, intake = env
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
    got = []
    z = iw.DropZone(lambda paths: got.extend(paths))
    mime = QtCore.QMimeData()
    mime.setUrls([QtCore.QUrl.fromLocalFile(str(img))])
    from pharmafly_assistant.review.qt_compat import QtGui
    ev = QtGui.QDropEvent(QtCore.QPointF(5, 5), QtCore.Qt.CopyAction, mime,
                          QtCore.Qt.LeftButton, QtCore.Qt.NoModifier)
    z.dropEvent(ev)
    # a Qt URL gives forward slashes on Windows; compare the paths, not the text
    import os
    assert [os.path.normcase(os.path.normpath(p)) for p in got] == [
        os.path.normcase(os.path.normpath(str(img)))]
