"""Reading the five machine identifiers on Windows, and nothing else.

`read_identifiers()` returns a dict of raw values; it never prints, never logs a
value and never writes a file. Turning them into a fingerprint is
`licensing.fingerprint`'s job, and only `tools/fingerprint_read.py` ever prints
the result.

WMI is queried through `wmic`, which is present on Windows 7 SP1 and only
deprecated from Windows 10 21H1. If `wmic` is missing or blocked, the three
firmware identifiers come back empty, the fingerprint is weak, and the program
refuses instead of opening on a loose binding. The registry and a `kernel32`
call cover the two disk identifiers.

Off Windows every value is empty: a development machine cannot prove it is the
pharmacy PC, and it must not be able to.
"""
from __future__ import annotations

import subprocess
import sys
from typing import Dict, Optional

WMIC_TIMEOUT_SECONDS = 15

_WMIC_QUERIES = {
    "smbios_uuid": ("path", "Win32_ComputerSystemProduct", "get", "UUID"),
    "baseboard_serial": ("path", "Win32_BaseBoard", "get", "SerialNumber"),
    "processor_id": ("path", "Win32_Processor", "get", "ProcessorId"),
    "volume_serial_c": ("path", "Win32_LogicalDisk", "where", "DeviceID='C:'",
                        "get", "VolumeSerialNumber"),
}


def _wmic_value(query) -> Optional[str]:
    """Run one wmic query with /value and return the first non-empty value."""
    if not sys.platform.startswith("win"):
        return None
    try:
        done = subprocess.run(
            ["wmic"] + list(query) + ["/value"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=WMIC_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    text = (done.stdout or b"").decode("utf-8", "replace")
    for line in text.splitlines():
        _, sep, value = line.partition("=")
        if sep and value.strip():
            return value.strip()
    return None


def _machine_guid() -> Optional[str]:
    """HKLM\\SOFTWARE\\Microsoft\\Cryptography\\MachineGuid, 64-bit view."""
    if not sys.platform.startswith("win"):
        return None
    try:
        import winreg
    except ImportError:                       # pragma: no cover - Windows only
        return None
    path = r"SOFTWARE\Microsoft\Cryptography"
    flags = winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0)
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, path, 0, flags) as key:
                value, _kind = winreg.QueryValueEx(key, "MachineGuid")
                if value:
                    return str(value)
        except OSError:
            continue
    return None


def _volume_serial_ctypes() -> Optional[str]:
    """Fallback for the C: serial when wmic is unavailable."""
    if not sys.platform.startswith("win"):
        return None
    try:
        import ctypes
        from ctypes import wintypes

        serial = wintypes.DWORD(0)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p("C:\\"), None, 0,
            ctypes.byref(serial), None, None, None, 0)
        if ok:
            return f"{serial.value:08X}"
    except Exception:                          # pragma: no cover - Windows only
        return None
    return None


def read_identifiers() -> Dict[str, str]:
    """The five identifiers this machine will answer for. Empty values dropped."""
    found: Dict[str, str] = {}
    for key, query in _WMIC_QUERIES.items():
        value = _wmic_value(query)
        if value:
            found[key] = value
    found.setdefault("machine_guid", _machine_guid() or "")
    if not found.get("volume_serial_c"):
        serial = _volume_serial_ctypes()
        if serial:
            found["volume_serial_c"] = serial
    return {k: v for k, v in found.items() if v}
