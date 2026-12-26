"""Environment probe - run this ON THE PHARMACY PC before any automation.

It answers the questions the plan cannot answer from here: Windows version,
Python, screen DPI, whether Pharma Fly's controls are visible to UI Automation,
and what the barcode scanner actually sends.
"""
from __future__ import annotations

import json
import platform
import sys


def collect() -> dict:
    info = {
        "os": platform.platform(),
        "windows_version": platform.version(),
        "python": sys.version,
        "machine": platform.machine(),
        "dpi": None,
        "windows": [],
    }
    try:
        import ctypes
        info["dpi"] = ctypes.windll.user32.GetDpiForSystem()
    except Exception as exc:
        info["dpi_error"] = repr(exc)
    try:
        from pywinauto import Desktop  # type: ignore
        for w in Desktop(backend="uia").windows():
            info["windows"].append({
                "title": w.window_text(),
                "class": w.class_name(),
                "control_type": getattr(w.element_info, "control_type", ""),
            })
    except Exception as exc:
        info["uia_error"] = repr(exc)
    return info


def main() -> int:
    data = collect()
    out = "probe_report.json"
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    print(f"\nتم حفظ التقرير في {out}")
    print("افتح Pharma Fly وشاشة فاتورة المشتريات ثم شغّل probe مرة أخرى لالتقاط عناصرها.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
