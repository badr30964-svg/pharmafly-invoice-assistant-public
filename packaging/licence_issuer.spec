# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the issuer he runs himself.

One file, console, no Qt, no Tesseract:

    dist/PharmaFlyLicenceIssue.exe

It is a minting tool: it reads the private key file he points it at, signs a
licence and writes it. It carries no key of its own, so a copy on a stick beside
the key adds nothing beyond the key, and it must never be copied to a pharmacy
PC. It ships as its own artifact, outside the application package and out of the
release assets.

The .py stays in the repo beside it (tools/licence_issue.py), so the code he is
trusting is readable.
"""
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT / "src"))

block_cipher = None

a = Analysis(
    [str(ROOT / "tools" / "licence_issue.py")],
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
    name="PharmaFlyLicenceIssue",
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
