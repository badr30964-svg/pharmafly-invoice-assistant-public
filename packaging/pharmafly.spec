# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the packaged Pharma Fly assistant.

Built on a Windows runner with Python 3.8 and Tesseract 4.1, because that is
the newest pair that still runs on Windows 7. Two shapes come out of here:

  PF_ONEFILE=1  ->  dist/PharmaFlyAssistant.exe        (one file, double-click)
  PF_ONEFILE=0  ->  dist/PharmaFlyAssistant/           (folder, starts faster)

The Tesseract program and its language data are copied in by the workflow
before this spec runs, so nothing has to be installed on the pharmacy PC.

The build stops here if the licence public key is still the placeholder: such a
build refuses every licence, including the pharmacy's, so it must never exist.
The private key never comes near this spec or anything it produces; the separate
fingerprint reader is built by fingerprint_reader.spec, not from here.
"""
import os
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from pharmafly_assistant.licensing.public_key import assert_injected

assert_injected()
ONEFILE = os.environ.get("PF_ONEFILE", "0") == "1"
block_cipher = None

datas = []
# Distribution must not include a real catalogue or export (licensing.md §9).
for _name in ("column_vocabulary.json", "catalog_sample.csv"):
    _p = ROOT / "data" / _name
    if _p.exists():
        datas.append((str(_p), "data"))
datas.append((str(ROOT / "config" / "config.example.json"), "config"))
# The supplier layout profiles are part of the program, not of his data: without
# them a page whose supplier we know cannot be read at all. They carry column
# ranges and identifying words only - no product names, no values, no row counts.
_profiles = ROOT / "data" / "profiles"
if _profiles.is_dir():
    datas.append((str(_profiles), "data/profiles"))
for extra in ("tesseract", "tessdata"):
    folder = ROOT / extra
    if folder.is_dir():
        datas.append((str(folder), extra))

hiddenimports = [
    "pywinauto",
    "pywinauto.application",
    "pywinauto.controls.win32_controls",
    "comtypes",
    "comtypes.client",
    "cv2",
    "pytesseract",
    "PIL.Image",
    "dateutil",
]

excludes = [
    "paddleocr", "paddle", "paddlepaddle",
    "PySide6", "PySide2",
    "tkinter", "matplotlib", "scipy", "pandas", "IPython", "pytest",
]

a = Analysis(
    [str(ROOT / "launcher.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

if ONEFILE:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.zipfiles,
        a.datas,
        [],
        name="PharmaFlyAssistant",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=False,
        disable_windowed_traceback=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="PharmaFlyAssistant",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.zipfiles,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name="PharmaFlyAssistant",
    )
