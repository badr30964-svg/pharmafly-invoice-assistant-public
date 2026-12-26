"""Read Pharma Fly's own item list out of the SQL Server it runs on.

Nothing here writes. Three separate guards keep that true:

  1. only a statement that starts with SELECT (or WITH ... SELECT) is sent, and
     any statement carrying a writing verb is refused before it leaves Python;
  2. the connection is opened with autocommit OFF and is only ever rolled back,
     never committed, so even a statement that slipped past (1) cannot persist;
  3. no DDL, no temporary table, no `SELECT ... INTO`, and the login used is
     whatever Windows already gives this user - the program stores no database
     password.

The driver is the one Windows itself ships (``SQL Server``, sqlsrv32.dll), used
through ctypes. That matters on the pharmacy PC: Windows 7 SP1 has no ODBC
Driver 17, no pyodbc wheel and no pip, so a third-party driver would have to be
installed by hand before the assistant could read anything.

Discovery is deliberately loud: every step that fails is recorded with the
instance it tried and the driver's own message, so one run on his machine says
exactly what is missing instead of "could not connect".
"""
from __future__ import annotations

import ctypes
import ctypes.util
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

# --- statement guard -------------------------------------------------------

_WRITE_WORDS = re.compile(
    r"\b(?:INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|CREATE|TRUNCATE|EXEC|EXECUTE|"
    r"GRANT|REVOKE|DENY|BACKUP|RESTORE|DBCC|SHUTDOWN|KILL|BULK|WRITETEXT|"
    r"UPDATETEXT|RECONFIGURE|INTO)\b", re.I)
_READ_START = re.compile(r"^\s*(?:SELECT|WITH)\b", re.I)


class DbError(Exception):
    """A database problem, said in one Arabic sentence for the shop owner."""

    def __init__(self, message_ar: str, detail: str = ""):
        super().__init__(detail or message_ar)
        self.message_ar = message_ar
        self.detail = detail


def check_read_only(sql: str) -> str:
    """Return the statement unchanged, or refuse it.

    A comment can hide a verb from a human reader but not from the server, so
    comments are stripped before the check as well as before sending.
    """
    text = re.sub(r"--[^\n]*", " ", sql or "")
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S).strip()
    if not text:
        raise DbError("استعلام فاضي", "empty statement")
    if not _READ_START.match(text):
        raise DbError("البرنامج بيقرا بس من قاعدة البيانات، مش بيكتب فيها",
                      f"statement does not start with SELECT: {text[:40]}")
    hit = _WRITE_WORDS.search(text)
    if hit:
        raise DbError("البرنامج بيقرا بس من قاعدة البيانات، مش بيكتب فيها",
                      f"writing word {hit.group(0)!r} in: {text[:60]}")
    return text


# --- ODBC through ctypes ---------------------------------------------------

SQL_HANDLE_ENV, SQL_HANDLE_DBC, SQL_HANDLE_STMT = 1, 2, 3
SQL_ATTR_ODBC_VERSION, SQL_OV_ODBC3 = 200, 3
SQL_ATTR_AUTOCOMMIT, SQL_AUTOCOMMIT_OFF = 102, 0
SQL_NTS = -3
SQL_SUCCESS, SQL_SUCCESS_WITH_INFO, SQL_NO_DATA = 0, 1, 100
SQL_DRIVER_NOPROMPT = 0
SQL_C_WCHAR = -8
SQL_ROLLBACK = 1
SQL_NULL_DATA = -1
SQL_NO_TOTAL = -4
SQL_FETCH_FIRST, SQL_FETCH_NEXT = 2, 1

_SQLLEN = ctypes.c_ssize_t
_SQLULEN = ctypes.c_size_t
_SQLSMALLINT = ctypes.c_short
_SQLINTEGER = ctypes.c_int


def _load_odbc():
    """odbc32.dll on Windows; a hard error anywhere else."""
    for name in ("odbc32.dll", "libodbc.so.2", "libodbc.so"):
        try:
            return ctypes.WinDLL(name) if hasattr(ctypes, "WinDLL") else ctypes.CDLL(name)
        except OSError:
            continue
    raise DbError("مش لاقي مشغّل ODBC على الجهاز", "odbc32.dll not found")


# a driver message can name the Windows login ("Login failed for user 'PC\ahmed'").
# The log he sends back must say what failed without saying who he is, so the
# account name and any credential fragment are masked before the line is kept.
_LOGIN_NAME = re.compile(r"(for\s+user\s+)(['\"])([^'\"]*)\2", re.I)
_CREDENTIAL = re.compile(r"\b(?:UID|PWD|USER|PASSWORD)\s*=\s*[^;\s]*", re.I)


def redact(text: str) -> str:
    """A driver message with the login name and any credential masked."""
    if not text:
        return text
    text = _LOGIN_NAME.sub(lambda m: m.group(1) + m.group(2) + "***" + m.group(2), text)
    return _CREDENTIAL.sub(lambda m: m.group(0).split("=")[0] + "=***", text)


def _diag(lib, handle_type: int, handle) -> str:
    """The driver's own words for the last failure, as one line."""
    parts: List[str] = []
    state = ctypes.create_unicode_buffer(6)
    native = _SQLINTEGER(0)
    message = ctypes.create_unicode_buffer(1024)
    length = _SQLSMALLINT(0)
    for i in range(1, 6):
        rc = lib.SQLGetDiagRecW(_SQLSMALLINT(handle_type), handle, _SQLSMALLINT(i),
                                state, ctypes.byref(native), message,
                                _SQLSMALLINT(len(message)), ctypes.byref(length))
        if rc not in (SQL_SUCCESS, SQL_SUCCESS_WITH_INFO):
            break
        parts.append(f"[{state.value}] {message.value.strip()}")
    return redact(" / ".join(parts))


class OdbcConnection:
    """One connection, read-only by construction, closed by ``close()``."""

    def __init__(self, lib, env, dbc):
        self._lib, self._env, self._dbc = lib, env, dbc
        self.closed = False

    # -- queries ----------------------------------------------------------
    def query(self, sql: str) -> List[Tuple[Any, ...]]:
        sql = check_read_only(sql)
        lib = self._lib
        stmt = ctypes.c_void_p()
        if lib.SQLAllocHandle(SQL_HANDLE_STMT, self._dbc, ctypes.byref(stmt)) not in (
                SQL_SUCCESS, SQL_SUCCESS_WITH_INFO):
            raise DbError("مقدرتش أفتح استعلام على قاعدة البيانات",
                          _diag(lib, SQL_HANDLE_DBC, self._dbc))
        try:
            rc = lib.SQLExecDirectW(stmt, ctypes.c_wchar_p(sql), _SQLLEN(SQL_NTS))
            if rc not in (SQL_SUCCESS, SQL_SUCCESS_WITH_INFO):
                if rc == SQL_NO_DATA:
                    return []
                raise DbError("مقدرتش أقرا من قاعدة بيانات Pharma Fly",
                              _diag(lib, SQL_HANDLE_STMT, stmt))
            return self._fetch(stmt)
        finally:
            lib.SQLFreeHandle(SQL_HANDLE_STMT, stmt)

    def _fetch(self, stmt) -> List[Tuple[Any, ...]]:
        lib = self._lib
        count = _SQLSMALLINT(0)
        lib.SQLNumResultCols(stmt, ctypes.byref(count))
        rows: List[Tuple[Any, ...]] = []
        buf = ctypes.create_unicode_buffer(8192)
        while True:
            rc = lib.SQLFetch(stmt)
            if rc == SQL_NO_DATA:
                break
            if rc not in (SQL_SUCCESS, SQL_SUCCESS_WITH_INFO):
                raise DbError("قاعدة البيانات قطعت القراءة في النص",
                              _diag(lib, SQL_HANDLE_STMT, stmt))
            values: List[Any] = []
            for col in range(1, count.value + 1):
                ind = _SQLLEN(0)
                rc2 = lib.SQLGetData(stmt, _SQLSMALLINT(col), _SQLSMALLINT(SQL_C_WCHAR),
                                     buf, _SQLLEN(ctypes.sizeof(buf)),
                                     ctypes.byref(ind))
                if rc2 == SQL_NULL_DATA or ind.value == SQL_NULL_DATA:
                    values.append(None)
                elif rc2 in (SQL_SUCCESS, SQL_SUCCESS_WITH_INFO):
                    values.append(buf.value)
                else:
                    values.append(None)
            rows.append(tuple(values))
        return rows

    # -- lifecycle --------------------------------------------------------
    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            # never commit: whatever the session did is discarded
            self._lib.SQLEndTran(SQL_HANDLE_DBC, self._dbc, _SQLSMALLINT(SQL_ROLLBACK))
            self._lib.SQLDisconnect(self._dbc)
        except Exception:
            pass
        try:
            self._lib.SQLFreeHandle(SQL_HANDLE_DBC, self._dbc)
            self._lib.SQLFreeHandle(SQL_HANDLE_ENV, self._env)
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def connect(instance: str, database: Optional[str] = None,
            trusted: bool = True, user: str = "", password: str = "",
            driver: Optional[str] = None, timeout: int = 5) -> OdbcConnection:
    """Open one connection. Trusted (Windows) auth is the default and the aim."""
    lib = _load_odbc()
    driver = driver or default_driver()
    parts = [f"DRIVER={{{driver}}}", f"SERVER={instance}"]
    if database:
        parts.append(f"DATABASE={database}")
    parts.append("Trusted_Connection=Yes" if trusted else f"UID={user};PWD={password}")
    parts.append("APP=PharmaFlyAssistant")
    conn_str = ";".join(parts) + ";"

    env = ctypes.c_void_p()
    dbc = ctypes.c_void_p()
    lib.SQLAllocHandle.restype = ctypes.c_short
    if lib.SQLAllocHandle(SQL_HANDLE_ENV, None, ctypes.byref(env)) not in (
            SQL_SUCCESS, SQL_SUCCESS_WITH_INFO):
        raise DbError("مش لاقي مشغّل ODBC على الجهاز", "SQLAllocHandle(ENV) failed")
    lib.SQLSetEnvAttr(env, SQL_ATTR_ODBC_VERSION, ctypes.c_void_p(SQL_OV_ODBC3), 0)
    if lib.SQLAllocHandle(SQL_HANDLE_DBC, env, ctypes.byref(dbc)) not in (
            SQL_SUCCESS, SQL_SUCCESS_WITH_INFO):
        lib.SQLFreeHandle(SQL_HANDLE_ENV, env)
        raise DbError("مش لاقي مشغّل ODBC على الجهاز", "SQLAllocHandle(DBC) failed")
    out = ctypes.create_unicode_buffer(2048)
    out_len = _SQLSMALLINT(0)
    rc = lib.SQLDriverConnectW(dbc, None, ctypes.c_wchar_p(conn_str),
                               _SQLSMALLINT(SQL_NTS), out, _SQLSMALLINT(len(out)),
                               ctypes.byref(out_len), _SQLSMALLINT(SQL_DRIVER_NOPROMPT))
    if rc not in (SQL_SUCCESS, SQL_SUCCESS_WITH_INFO):
        detail = _diag(lib, SQL_HANDLE_DBC, dbc) or "no driver message"
        lib.SQLFreeHandle(SQL_HANDLE_DBC, dbc)
        lib.SQLFreeHandle(SQL_HANDLE_ENV, env)
        raise DbError(
            "مقدرتش أوصل لقاعدة بيانات Pharma Fly. "
            "اتأكد إن سيرفر SQL شغال، وإن الحساب ده مسموح له يقرا.",
            f"{instance}: {detail}")
    # read-only from here on: no commit will ever be issued on this connection
    lib.SQLSetConnectAttr(dbc, SQL_ATTR_AUTOCOMMIT, ctypes.c_void_p(SQL_AUTOCOMMIT_OFF), 0)
    if timeout:
        SQL_ATTR_LOGIN_TIMEOUT = 103
        lib.SQLSetConnectAttr(dbc, SQL_ATTR_LOGIN_TIMEOUT, ctypes.c_void_p(timeout * 1000), 0)
    return OdbcConnection(lib, env, dbc)


def default_driver() -> str:
    """The driver Windows itself carries: nothing has to be installed."""
    return "SQL Server"


def installed_drivers() -> List[str]:
    """Drivers as the registry lists them; used only to report what is there."""
    try:
        import winreg
    except ImportError:
        return []
    found: List[str] = []
    for root in (winreg.HKEY_LOCAL_MACHINE,):
        for sub in (r"SOFTWARE\ODBC\ODBCINST.INI\ODBC Drivers",
                    r"SOFTWARE\WOW6432Node\ODBC\ODBCINST.INI\ODBC Drivers"):
            try:
                with winreg.OpenKey(root, sub) as key:
                    i = 0
                    while True:
                        try:
                            name, _val, _type = winreg.EnumValue(key, i)
                        except OSError:
                            break
                        found.append(name)
                        i += 1
            except OSError:
                continue
    return sorted(set(found))


def local_instances() -> List[str]:
    """Instance names SQL Server registered on this machine, most likely first."""
    names: List[str] = []
    try:
        import winreg
        for sub in (r"SOFTWARE\Microsoft\Microsoft SQL Server\Instance Names\SQL",
                    r"SOFTWARE\WOW6432Node\Microsoft\Microsoft SQL Server\Instance Names\SQL"):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, sub) as key:
                    i = 0
                    while True:
                        try:
                            name, _val, _type = winreg.EnumValue(key, i)
                        except OSError:
                            break
                        names.append(name)
                        i += 1
            except OSError:
                continue
    except ImportError:
        pass
    out: List[str] = []
    for name in names:
        out.append("." if name.upper() == "MSSQLSERVER" else f".\\{name}")
    for fallback in (".", r".\SQLEXPRESS", r"(localdb)\MSSQLLocalDB"):
        if fallback not in out:
            out.append(fallback)
    return out


# --- finding the item table ------------------------------------------------

# the words Pharma Fly's own item list uses, Arabic and English. Column names
# are matched on whole words so ITEM_CODE is a code column and ITEM_SUPPLIER is
# not a name column.
_COLUMN_ROLES: Dict[str, Tuple[str, ...]] = {
    "code": ("code", "itemcode", "item_code", "kod", "id_code", "كود", "الكود"),
    "name": ("name", "itemname", "item_name", "descr", "description", "ename",
             "aname", "اسم", "الاسم", "الصنف"),
    "sell_price": ("price", "sellprice", "sell_price", "sprice", "سعر", "السعر"),
    "cost_price": ("cost", "costprice", "cost_price", "avgcost", "تكلفة", "التكلفة"),
    "barcode": ("barcode", "bar_code", "barcodes", "باركود", "الباركود"),
    "supplier": ("supplier", "supp", "manufacturer", "مورد", "المورد"),
}
_TABLE_WORDS = ("item", "items", "صنف", "asnaf", "stock", "goods", "product")


def _norm_col(name: str) -> str:
    return re.sub(r"[^0-9a-z\u0600-\u06FF]+", "", (name or "").lower())


def score_columns(columns: Iterable[str]) -> Tuple[int, Dict[str, str]]:
    """How much a table's columns look like an item list, and which is which."""
    mapping: Dict[str, str] = {}
    hits = 0
    for col in columns:
        nc = _norm_col(col)
        if not nc:
            continue
        for role, words in _COLUMN_ROLES.items():
            if role in mapping:
                continue
            if any(nc == _norm_col(w) for w in words):
                mapping[role] = col
                hits += 1
                break
    return hits, mapping


def score_tables(rows: Sequence[Tuple[str, str, str]]) -> List[Dict[str, Any]]:
    """Rank (schema, table, column) rows by how much they look like items.

    A code column and a name column are the minimum: a table with a price and
    no name is a price list, and a name with no code cannot be typed into the
    invoice line.
    """
    grouped: Dict[Tuple[str, str], List[str]] = {}
    for schema, table, column in rows:
        grouped.setdefault((schema, table), []).append(column)
    scored: List[Dict[str, Any]] = []
    for (schema, table), columns in grouped.items():
        hits, mapping = score_columns(columns)
        if "code" not in mapping or "name" not in mapping:
            continue
        score = hits
        low = table.lower()
        if any(w in low for w in _TABLE_WORDS):
            score += 3
        if "sell_price" in mapping:
            score += 2
        if "barcode" in mapping:
            score += 1
        scored.append({"schema": schema, "table": table, "score": score,
                       "columns": mapping, "all_columns": columns})
    scored.sort(key=lambda d: (-d["score"], d["table"]))
    return scored


def _quote(identifier: str) -> str:
    return "[" + (identifier or "").replace("]", "]]") + "]"


def item_table_query(schema: str, table: str) -> str:
    return ("SELECT TABLE_SCHEMA, TABLE_NAME, COLUMN_NAME "
            "FROM INFORMATION_SCHEMA.COLUMNS "
            f"WHERE TABLE_SCHEMA = N'{schema}' AND TABLE_NAME = N'{table}'")


def discover(max_databases: int = 8, log=None) -> Dict[str, Any]:
    """Everything one run can learn without asking him a question.

    Returns a dict with ``instances`` (each attempt and why it failed),
    ``databases`` and ``candidates``: the tables that look like the item list,
    best first. Nothing is imported here.
    """
    said = log or (lambda *_: None)
    report: Dict[str, Any] = {"drivers": installed_drivers(),
                              "instances": [], "databases": [], "candidates": []}
    for instance in local_instances():
        attempt = {"instance": instance, "ok": False, "databases": [], "error": ""}
        try:
            with connect(instance, "master") as conn:
                attempt["ok"] = True
                rows = conn.query(
                    "SELECT name FROM sys.databases WHERE database_id > 4 "
                    "AND state_desc = 'ONLINE' ORDER BY database_id")
                attempt["databases"] = [r[0] for r in rows if r and r[0]]
        except DbError as exc:
            attempt["error"] = exc.detail or exc.message_ar
        report["instances"].append(attempt)
        said(f"db instance {instance}: {'ok' if attempt['ok'] else 'FAILED'} "
             f"{attempt['databases'] or attempt['error']}")
        if not attempt["ok"]:
            continue
        for database in attempt["databases"][:max_databases]:
            entry = {"instance": instance, "database": database,
                     "candidates": [], "error": ""}
            try:
                with connect(instance, database) as conn:
                    rows = conn.query(
                        "SELECT TABLE_SCHEMA, TABLE_NAME, COLUMN_NAME "
                        "FROM INFORMATION_SCHEMA.COLUMNS")
                    found = score_tables([tuple(r) for r in rows])
                    entry["candidates"] = found[:5]
                    report["candidates"].extend(
                        dict(c, instance=instance, database=database) for c in found[:5])
            except DbError as exc:
                entry["error"] = exc.detail or exc.message_ar
            report["databases"].append(entry)
            said(f"db {instance}/{database}: "
                 f"{[c['table'] for c in entry['candidates']] or entry['error']}")
    report["candidates"].sort(key=lambda d: -d["score"])
    return report
