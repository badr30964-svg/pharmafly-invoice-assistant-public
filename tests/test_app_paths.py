"""Where the packaged app keeps its files: frozen vs source checkout."""
from __future__ import annotations

from pathlib import Path

from pharmafly_assistant import app_paths


def test_source_checkout_bundle_is_the_repo_root():
    bundle = app_paths.bundle_dir(frozen=False)
    assert (bundle / "src" / "pharmafly_assistant" / "app_paths.py").exists()


def test_frozen_bundle_is_the_meipass_folder():
    assert app_paths.bundle_dir(frozen=True, meipass="/tmp/_MEI123") == Path("/tmp/_MEI123")
    # no _MEIPASS (onedir builds): the folder holding the exe
    assert app_paths.bundle_dir(frozen=True, meipass=None,
                                executable="/apps/PharmaFlyAssistant.exe") == Path("/apps")


def test_app_dir_is_next_to_the_exe_when_that_folder_is_writable(tmp_path,
                                                                 monkeypatch):
    # the imported catalogue sits beside the program, so it is re-read once and
    # he can see where it went. The probe folder is a pytest temp dir, which the
    # temp guard would otherwise reject, so the guard is answered here.
    monkeypatch.setattr(app_paths, "_inside_temp", lambda _p: False)
    exe = tmp_path / "PharmaFlyAssistant.exe"
    exe.write_bytes(b"MZ")
    got = app_paths.app_dir(frozen=True, localappdata="/home/ph/.local",
                            executable=str(exe), platform="win32")
    assert got == tmp_path


def test_app_dir_uses_localappdata_when_the_exe_folder_is_not_writable(monkeypatch):
    # Program Files: the writable folder must never be the read-only bundle.
    # Writability is answered here rather than read off the filesystem: a
    # Windows runner will happily create D:\proc\1, and a test that depends on
    # a path being unwritable fails on the machine it ships from.
    monkeypatch.setattr(app_paths, "_writable", lambda _p: False)
    got = app_paths.app_dir(frozen=True, localappdata="/home/ph/.local",
                            executable="/apps/PharmaFlyAssistant.exe",
                            platform="win32")
    assert got == Path("/home/ph/.local") / app_paths.APP_NAME


def test_app_dir_refuses_a_temp_folder_under_the_exe(tmp_path):
    # a one-file exe run straight from a zip unpacks into temp, which is wiped:
    # a catalogue written there would be imported again on every launch
    import tempfile
    exe = Path(tempfile.gettempdir()) / "pf-test" / "PharmaFlyAssistant.exe"
    got = app_paths.app_dir(frozen=True, localappdata=str(tmp_path / "local"),
                            executable=str(exe), platform="win32")
    assert got == tmp_path / "local" / app_paths.APP_NAME


def test_app_dir_falls_back_next_to_the_exe(monkeypatch):
    monkeypatch.setattr(app_paths, "_writable", lambda _p: False)
    got = app_paths.app_dir(frozen=True, localappdata="",
                            executable="/apps/PharmaFlyAssistant.exe",
                            platform="win32")
    assert got == Path("/apps") / app_paths.APP_NAME


def test_bundled_tesseract_and_tessdata(tmp_path):
    assert app_paths.bundled_tesseract(tmp_path) is None
    assert app_paths.bundled_tessdata(tmp_path) is None
    exe = tmp_path / "tesseract" / "tesseract.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    assert app_paths.bundled_tesseract(tmp_path) == exe
    data = tmp_path / "tessdata"
    data.mkdir()
    (data / "ara.traineddata").write_bytes(b"x")
    assert app_paths.bundled_tessdata(tmp_path) == data


def test_env_overrides_point_at_the_bundled_engine(tmp_path):
    app = tmp_path / "app"
    bundle = tmp_path / "bundle"
    (bundle / "tessdata").mkdir(parents=True)
    (bundle / "tessdata" / "ara.traineddata").write_bytes(b"x")
    env = app_paths.env_overrides(app, bundle)
    assert env["PF_DATA_ROOT"].endswith("runtime")
    assert env["PF_OCR_ENGINE"] == "tesseract"
    assert env["TESSDATA_PREFIX"].endswith("tessdata")


def test_seed_files_copies_config_and_data_once(tmp_path):
    app = tmp_path / "app"
    bundle = tmp_path / "bundle"
    (bundle / "config").mkdir(parents=True)
    (bundle / "config" / "config.example.json").write_text("{}", encoding="utf-8")
    (bundle / "data").mkdir()
    (bundle / "data" / "column_vocabulary.json").write_text("{}", encoding="utf-8")
    (bundle / "data" / "catalog_sample.csv").write_text("a,b\n", encoding="utf-8")
    (bundle / "data" / "ignore.png").write_bytes(b"x")
    app.mkdir()

    first = app_paths.seed_files(app, bundle)
    assert (app / "config" / "config.json").exists()
    assert (app / "data" / "column_vocabulary.json").exists()
    assert (app / "data" / "catalog_sample.csv").exists()
    assert not (app / "data" / "ignore.png").exists()
    assert len(first) == 3

    # a second run must not overwrite what the user may have edited
    (app / "config" / "config.json").write_text('{"edited": true}', encoding="utf-8")
    second = app_paths.seed_files(app, bundle)
    assert second == []
    assert "edited" in (app / "config" / "config.json").read_text(encoding="utf-8")
