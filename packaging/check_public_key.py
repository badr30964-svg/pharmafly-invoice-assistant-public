#!/usr/bin/env python3
"""Build gate: refuse to package while the licence public key is a placeholder.

Run by the Windows workflow before PyInstaller, and by hand before any local
build. `packaging/pharmafly.spec` calls the same check, so a build that skips
this step still cannot produce an exe with the placeholder in it.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from pharmafly_assistant.licensing.public_key import assert_injected  # noqa: E402


def main() -> int:
    assert_injected()
    print("licence public key: injected, RSA-2048")
    return 0


if __name__ == "__main__":
    sys.exit(main())
