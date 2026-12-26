# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the separate fingerprint reader.

One file, console, no Qt, no Tesseract, nothing from the application package
beyond the two pure modules that read and hash the identifiers:

    dist/PharmaFlyFingerprint.exe

It prints 64 hex characters and nothing else, creates no state file, reads no
licence file, and cannot activate anything. It ships outside the application
package and is deleted from a machine once the owner has the line.
"""
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT / "src"))

block_cipher = None

a = Analysis(
    [str(ROOT / "tools" / "fingerprint_read.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "PyQt5", "PySide6", "PySide2", "pytesseract", "paddleocr", "paddle",
        "cv2", "pywinauto", "comtypes", "PIL", "numpy",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="PharmaFlyFingerprint",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
