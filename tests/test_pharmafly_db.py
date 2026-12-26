"""Reading Pharma Fly's own item list: the guard, the ranking, the record.

No SQL Server runs here, and none is needed: what these tests hold is the part
that must be right before any query leaves the program - that only a SELECT can
be sent, that the item table is recognised by its columns, and that the local
catalogue remembers where it came from.
"""
from __future__ import annotations

import pytest

from pharmafly_assistant import pharmafly_db as db
from pharmafly_assistant.catalog import state as cat_state


def test_only_a_select_is_ever_sent():
    assert db.check_read_only("SELECT code FROM items").startswith("SELECT")
    assert db.check_read_only("  with x as (select 1 as a) select a from x")
    for bad in ("INSERT INTO items VALUES (1)", "UPDATE items SET code='1'",
                "DELETE FROM items", "DROP TABLE items", "EXEC sp_who",
                "SELECT * INTO copy FROM items"):
        with pytest.raises(db.DbError):
            db.check_read_only(bad)
    # a write hidden in a comment is stripped before the statement is sent, so
    # the server never sees it
    assert db.check_read_only("select 1 -- then DELETE FROM items") == "select 1"


def test_a_refusal_speaks_arabic():
    with pytest.raises(db.DbError) as exc:
        db.check_read_only("UPDATE items SET code = 1")
    assert "مش بيكتب" in exc.value.message_ar


def test_the_item_table_is_ranked_by_its_own_columns():
    rows = [("dbo", "Items", "ItemCode"), ("dbo", "Items", "ItemName"),
            ("dbo", "Items", "SellPrice"), ("dbo", "Items", "Barcode"),
            ("dbo", "Suppliers", "Name"), ("dbo", "Suppliers", "Phone"),
            ("dbo", "Prices", "SellPrice")]
    ranked = db.score_tables(rows)
    assert ranked and ranked[0]["table"] == "Items"
    assert ranked[0]["columns"]["code"] == "ItemCode"
    # a name with no code cannot be typed on an invoice line
    assert all(r["table"] != "Suppliers" for r in ranked)


def test_the_select_names_only_the_columns_the_database_reported():
    from pharmafly_assistant.catalog.refresh import item_select
    sql = item_select({"schema": "dbo", "table": "Items",
                       "columns": {"code": "ItemCode", "name": "ItemName"}})
    assert "ItemCode" in sql and "ItemName" in sql
    assert "Barcode" not in sql
    assert db.check_read_only(sql)


def test_the_catalogue_remembers_its_source_and_when_it_changed(tmp_path):
    source = tmp_path / "Book1.xlsx"
    source.write_bytes(b"x" * 10)
    state = cat_state.remember_file(tmp_path, source, {"items": 3, "barcodes": 2})
    assert state.items == 3 and state.origin == cat_state.ORIGIN_FILE
    assert not cat_state.source_changed(state)
    source.write_bytes(b"x" * 20)              # his export rewritten
    assert cat_state.source_changed(state)
    # the record survives a restart
    assert cat_state.load(tmp_path).items == 3


def test_a_database_source_needs_no_file_and_no_reimport(tmp_path):
    state = cat_state.remember_db(tmp_path, r".\SQLEXPRESS",
                                  {"database": "FlyData", "schema": "dbo",
                                   "table": "Items",
                                   "columns": {"code": "ItemCode",
                                               "name": "ItemName"}},
                                  {"items": 36772, "barcodes": 36000})
    assert state.has_db and state.origin == cat_state.ORIGIN_PHARMAFLY
    assert not cat_state.source_changed(state)
    assert "36،772" in state.summary_ar


def test_the_review_shows_expiry_the_way_he_types_it():
    from pharmafly_assistant.review.entry_window import expiry_label
    assert expiry_label("2029-08-01") == "082029"      # the reader's ISO date
    assert expiry_label("20290801") == "082029"        # the paper's own shape
    assert expiry_label("082029") == "082029"          # what Pharma Fly wants
    assert expiry_label("") == ""
    assert expiry_label(None) == ""


def test_a_login_failure_message_does_not_carry_the_windows_user_name():
    from pharmafly_assistant.pharmafly_db import redact
    message = ("[28000] [Microsoft][ODBC SQL Server Driver][SQL Server]"
               "Login failed for user 'PHARMACY-PC\\ahmed'.")
    cleaned = redact(message)
    assert "ahmed" not in cleaned
    assert "Login failed for user '***'" in cleaned


def test_a_connection_string_fragment_is_masked():
    from pharmafly_assistant.pharmafly_db import redact
    cleaned = redact("connect failed: UID=sa;PWD=hunter2;SERVER=.")
    assert "hunter2" not in cleaned
    assert "SERVER=." in cleaned
    assert "UID=***" in cleaned
