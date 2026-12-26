"""The catalogue import he drives himself: a copy of an export, never Pharma Fly.

Every test here uses the synthetic fixture, never his real catalogue.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pharmafly_assistant.catalog.entry_import import (CatalogImportError,
                                                      import_catalog_csv)
from pharmafly_assistant.catalog.store import CatalogStore
from pharmafly_assistant.messages_ar import (CATALOG_IMPORT_EMPTY_AR,
                                             CATALOG_IMPORT_OK_AR,
                                             CATALOG_IMPORT_UNREADABLE_AR)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "catalog_synthetic.csv"


def _db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "catalog.sqlite3"


def test_a_csv_he_picks_is_imported_into_our_own_catalogue(tmp_path):
    stats = import_catalog_csv(_db(tmp_path), FIXTURE)
    assert stats["imported"] == 3
    assert stats["items"] == 3
    assert stats["source"] == "catalog_synthetic.csv"
    assert _db(tmp_path).exists()


def test_the_arabic_line_he_reads_is_filled_from_the_result(tmp_path):
    stats = import_catalog_csv(_db(tmp_path), FIXTURE)
    line = CATALOG_IMPORT_OK_AR.format(**stats)
    assert "3" in line and "catalog_synthetic.csv" in line


def test_no_staging_file_is_left_behind(tmp_path):
    db = _db(tmp_path)
    import_catalog_csv(db, FIXTURE)
    assert not db.with_name(db.name + ".importing").exists()


def test_his_export_control_characters_do_not_reach_a_stored_barcode(tmp_path):
    db = _db(tmp_path)
    import_catalog_csv(db, FIXTURE)
    with CatalogStore(db) as store:
        hit = store.find_by_barcode("6221009000013")
        assert hit is not None
        assert hit.code == "90001"


def test_the_same_file_twice_does_not_double_the_catalogue(tmp_path):
    db = _db(tmp_path)
    import_catalog_csv(db, FIXTURE)
    stats = import_catalog_csv(db, FIXTURE)
    assert stats["items"] == 3


def test_a_file_that_is_not_there_is_one_sentence(tmp_path):
    with pytest.raises(CatalogImportError) as excinfo:
        import_catalog_csv(_db(tmp_path), tmp_path / "missing.csv")
    assert excinfo.value.message_ar == CATALOG_IMPORT_UNREADABLE_AR
    assert not _db(tmp_path).exists()


def test_an_empty_file_says_so_and_leaves_no_catalogue(tmp_path):
    empty = tmp_path / "empty.csv"
    empty.write_text("\n\n", encoding="utf-8")
    with pytest.raises(CatalogImportError) as excinfo:
        import_catalog_csv(_db(tmp_path), empty)
    assert excinfo.value.message_ar == CATALOG_IMPORT_EMPTY_AR
    assert not _db(tmp_path).exists()


def test_a_csv_with_no_item_columns_is_refused_not_imported(tmp_path):
    wrong = tmp_path / "wrong.csv"
    wrong.write_text("foo,bar\n1,2\n", encoding="utf-8")
    with pytest.raises(CatalogImportError) as excinfo:
        import_catalog_csv(_db(tmp_path), wrong)
    assert excinfo.value.message_ar == CATALOG_IMPORT_UNREADABLE_AR
    assert not _db(tmp_path).exists()


def test_a_header_only_file_is_refused(tmp_path):
    header = tmp_path / "header.csv"
    header.write_text("code,name_en\n", encoding="utf-8")
    with pytest.raises(CatalogImportError) as excinfo:
        import_catalog_csv(_db(tmp_path), header)
    assert excinfo.value.message_ar == CATALOG_IMPORT_EMPTY_AR


def test_an_old_catalogue_survives_a_failed_import(tmp_path):
    """The one thing worse than refusing: replacing a good catalogue with none."""
    db = _db(tmp_path)
    import_catalog_csv(db, FIXTURE)
    with pytest.raises(CatalogImportError):
        import_catalog_csv(db, tmp_path / "missing.csv")
    with CatalogStore(db) as store:
        assert store.count() == 3


def test_the_review_screen_finds_an_imported_item_by_arabic_name(tmp_path):
    db = _db(tmp_path)
    import_catalog_csv(db, FIXTURE)
    with CatalogStore(db) as store:
        hits = store.search_prefix("باراسيتامول", 5)
        assert [h.code for h in hits] == ["90001"]


def test_the_review_screen_finds_an_imported_item_by_code(tmp_path):
    db = _db(tmp_path)
    import_catalog_csv(db, FIXTURE)
    with CatalogStore(db) as store:
        hits = store.search_contains("90002", 5)
        assert hits and hits[0].code == "90002"


def test_the_frozen_program_imports_from_a_path_it_was_given(tmp_path, monkeypatch):
    """The launcher path the exe uses, with the licence check and folders faked."""
    import launcher
    from pharmafly_assistant import app_paths
    from pharmafly_assistant.licensing import guard

    app = tmp_path / "appdata"
    app.mkdir()
    monkeypatch.setattr(app_paths, "app_dir", lambda *a, **k: app)
    monkeypatch.setattr(app_paths, "bundle_dir", lambda *a, **k: ROOT)
    monkeypatch.setattr(guard, "check",
                        lambda *a, **k: guard.Decision(state=guard.OK, message_ar=""))

    code = launcher.main(["--import-catalog", str(FIXTURE)])
    assert code == 0
    db = app / "data" / "runtime" / "catalog.sqlite3"
    assert db.exists()
    with CatalogStore(db) as store:
        assert store.count() == 3
    log = (app / "selftest.log").read_text(encoding="utf-8")
    assert "3" in log and "catalog_synthetic.csv" in log


def test_a_bad_file_on_the_command_line_is_a_refusal_not_a_traceback(tmp_path, monkeypatch):
    import launcher
    from pharmafly_assistant import app_paths
    from pharmafly_assistant.licensing import guard

    app = tmp_path / "appdata2"
    app.mkdir()
    monkeypatch.setattr(app_paths, "app_dir", lambda *a, **k: app)
    monkeypatch.setattr(app_paths, "bundle_dir", lambda *a, **k: ROOT)
    monkeypatch.setattr(guard, "check",
                        lambda *a, **k: guard.Decision(state=guard.OK, message_ar=""))

    code = launcher.main(["--import-catalog", str(tmp_path / "nope.csv")])
    assert code == 1
