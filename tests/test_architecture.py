"""Imports point inward only. The layer map is the one in docs/architecture.md."""
import ast
import pathlib

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "pharmafly_assistant"

LAYERS = {
    "config": 0,
    "models": 1, "entry_paths": 1, "messages_ar": 1, "barcode": 1, "matching": 1,
    "product_class": 1,
    "validation": 1, "parsing": 1, "ports": 1, "licensing": 1,
    "pipeline": 2, "imaging": 2,
    "ocr": 3, "catalog": 3, "intake": 3, "automation": 3, "logging_setup": 3,
    "app_paths": 3, "pharmafly_db": 3,
    "review": 4, "cli": 4, "bootstrap": 4,
}

# Known breaks of the library rule, kept visible so they cannot spread. Each one
# calls pytesseract directly for a digit read or an orientation probe; moving
# them behind the OcrEngine port changes which Tesseract call runs, and with it
# the measured read. See "Still broken" in docs/architecture.md.
KNOWN_LIBRARY_BREAKS = {
    "parsing/column_reread.py": {"pytesseract"},
    "imaging/preprocess.py": {"pytesseract"},
}

# libraries the inner layers must not touch
DOMAIN_FORBIDDEN = {"PyQt5", "PySide6", "pytesseract", "paddleocr", "sqlite3",
                    "pywinauto", "comtypes"}


def _top(path):
    rel = path.relative_to(SRC).with_suffix("")
    return rel.parts[0]


def _program_imports(path):
    """Top-level program packages this file imports, with the line."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    base = list(path.relative_to(SRC).with_suffix("").parts)
    if path.name != "__init__.py":
        base = base[:-1]
    else:
        base = base[:-1] if base[-1] == "__init__" else base
    found = []
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            if n.level:
                up = base[:len(base) - (n.level - 1)]
                parts = up + (n.module.split(".") if n.module else [])
                if not parts and n.names:           # from . import x
                    parts = [n.names[0].name]
                if parts:
                    found.append((parts[0], n.lineno))
            elif n.module and n.module.split(".")[0] == "pharmafly_assistant":
                rest = n.module.split(".")[1:]
                if rest:
                    found.append((rest[0], n.lineno))
        elif isinstance(n, ast.Import):
            for a in n.names:
                parts = a.name.split(".")
                if parts[0] == "pharmafly_assistant" and len(parts) > 1:
                    found.append((parts[1], n.lineno))
    return found


def _library_imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out.update(a.name.split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom) and not n.level and n.module:
            out.add(n.module.split(".")[0])
    return out


def _files():
    return sorted(p for p in SRC.rglob("*.py") if p != SRC / "__init__.py")


def test_every_module_has_a_layer():
    missing = {_top(p) for p in _files()} - set(LAYERS)
    assert not missing, f"add these to LAYERS and docs/architecture.md: {sorted(missing)}"


def test_imports_point_inward_only():
    bad = []
    for p in _files():
        mine = LAYERS[_top(p)]
        for target, line in _program_imports(p):
            if target not in LAYERS or target == _top(p):
                continue
            if LAYERS[target] > mine:
                bad.append(f"{p.relative_to(SRC)}:{line} imports {target} "
                           f"(layer {LAYERS[target]}) from layer {mine}")
    assert not bad, "inner layer imports an outer one:\n" + "\n".join(bad)


def test_kernel_imports_nothing_from_the_program():
    assert _program_imports(SRC / "config.py") == []


def test_inner_layers_use_no_gui_ocr_database_or_windows_libraries():
    bad = []
    for p in _files():
        if LAYERS[_top(p)] <= 2:
            hit = (_library_imports(p) & DOMAIN_FORBIDDEN
                   - KNOWN_LIBRARY_BREAKS.get(p.relative_to(SRC).as_posix(), set()))
            if hit:
                bad.append(f"{p.relative_to(SRC)}: {sorted(hit)}")
    assert not bad, "\n".join(bad)


def test_the_checker_sees_a_violation(tmp_path):
    """Guard the guard: a domain file importing an adapter must be reported."""
    f = SRC / "matching" / "_probe_tmp.py"
    f.write_text("from ..catalog.store import CatalogStore\n", encoding="utf-8")
    try:
        found = _program_imports(f)
    finally:
        f.unlink()
    assert found == [("catalog", 1)] and LAYERS["catalog"] > LAYERS["matching"]
