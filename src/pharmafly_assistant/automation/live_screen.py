"""The real screen, behind the protocol the line sequence was tested against.

`live_sequence` needs six things from a screen. This is the Windows half of them,
kept as thin as possible so that everything above it stays testable on a machine
with no Pharma Fly:

* the window in front, and whether it belongs to the program;
* the rectangle of the open cell editor;
* the text inside that editor;
* sending digits and Enter;
* where the caret sits in the visible window;
* the row number printed in the first column, cropped from the screen and matched
  against templates taken from his own screenshots.

Two deliberate choices. Every value the sequence types is digits, so a keystroke
here is only ever a digit or Enter: there is no path that can type a letter, a
shortcut or a function key. And the editor's text is read with WM_GETTEXT rather
than through the automation interface, because it is one call with no COM, and the
live check script tests both so we learn which one his program answers.

The win32 calls live behind `_Win32` and are injected, so this module imports and
is tested anywhere. `grab` is injected too: the default is Pillow's ImageGrab,
which reads the desktop through GDI.
"""
from __future__ import annotations

import ctypes
from dataclasses import dataclass
from typing import Optional, Protocol, Sequence

from .grid_geometry import Rect
from .row_number import (ROW_COLUMN_WIDTH, Templates, cell_box, read_number)

WM_GETTEXT = 0x000D
VK_RETURN = 0x0D
VK_DIGIT = {str(d): 0x30 + d for d in range(10)}


class ScreenUnavailable(RuntimeError):
    """The screen cannot be read, so nothing may be typed into it."""


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    process: str
    class_name: str


class Platform(Protocol):
    def foreground(self) -> Optional[WindowInfo]:
        ...

    def children(self, hwnd: int) -> Sequence[WindowInfo]:
        ...

    def rect(self, hwnd: int) -> Rect:
        ...

    def text(self, hwnd: int, limit: int = 256) -> str:
        ...

    def key(self, vk: int) -> None:
        ...

    def grab(self, box) -> list:
        ...


class _Win32:
    """The only part that touches Windows."""

    def __init__(self) -> None:
        self.u = ctypes.windll.user32
        self.k = ctypes.windll.kernel32

    def _info(self, hwnd: int) -> WindowInfo:
        buf = ctypes.create_unicode_buffer(256)
        self.u.GetClassNameW(hwnd, buf, 256)
        pid = ctypes.c_ulong()
        self.u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return WindowInfo(int(hwnd), _process_name(int(pid.value)), buf.value)

    def foreground(self) -> Optional[WindowInfo]:
        hwnd = self.u.GetForegroundWindow()
        return self._info(hwnd) if hwnd else None

    def children(self, hwnd: int) -> Sequence[WindowInfo]:
        found = []
        proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def visit(child, _param):
            found.append(self._info(int(child)))
            return True

        self.u.EnumChildWindows(ctypes.c_void_p(hwnd), proc(visit), None)
        return found

    def rect(self, hwnd: int) -> Rect:
        class R(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        r = R()
        if not self.u.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r)):
            raise ScreenUnavailable("the window rectangle could not be read")
        return Rect(r.left, r.top, r.right - r.left, r.bottom - r.top)

    def text(self, hwnd: int, limit: int = 256) -> str:
        buf = ctypes.create_unicode_buffer(limit)
        self.u.SendMessageW(ctypes.c_void_p(hwnd), WM_GETTEXT, limit,
                            ctypes.byref(buf))
        return buf.value

    def key(self, vk: int) -> None:
        self.u.keybd_event(vk, 0, 0, 0)
        self.u.keybd_event(vk, 0, 2, 0)

    def grab(self, box) -> list:
        from PIL import ImageGrab  # local: only this path needs a desktop

        image = ImageGrab.grab(bbox=box).convert("L")
        width, height = image.size
        pixels = list(image.tobytes())
        return [pixels[y * width:(y + 1) * width] for y in range(height)]


def _process_name(pid: int) -> str:
    """The executable name for a pid, without needing pywin32."""
    try:
        return _name_via_toolhelp(pid)
    except Exception:
        return ""


def _name_via_toolhelp(pid: int) -> str:
    """Toolhelp32 snapshot: the cheapest way to a process name with ctypes."""
    TH32CS_SNAPPROCESS = 0x2

    class PROCESSENTRY32(ctypes.Structure):
        _fields_ = [("dwSize", ctypes.c_ulong), ("cntUsage", ctypes.c_ulong),
                    ("th32ProcessID", ctypes.c_ulong),
                    ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
                    ("th32ModuleID", ctypes.c_ulong), ("cntThreads", ctypes.c_ulong),
                    ("th32ParentProcessID", ctypes.c_ulong),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", ctypes.c_ulong),
                    ("szExeFile", ctypes.c_char * 260)]

    k = ctypes.windll.kernel32
    snap = k.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    entry = PROCESSENTRY32()
    entry.dwSize = ctypes.sizeof(PROCESSENTRY32)
    if k.Process32First(snap, ctypes.byref(entry)):
        while True:
            if entry.th32ProcessID == pid:
                k.CloseHandle(snap)
                return entry.szExeFile.decode("mbcs", "replace")
            if not k.Process32Next(snap, ctypes.byref(entry)):
                break
    k.CloseHandle(snap)
    return ""


class WindowsLiveScreen:
    """The six things the line sequence needs, from a real Windows screen."""

    def __init__(self, geometry, grid_hwnd: int, process_name: str = "PharmaFly",
                 platform: Optional[Platform] = None,
                 templates: Optional[Templates] = None):
        self.geometry = geometry
        self.grid_hwnd = int(grid_hwnd)
        self.process_name = process_name
        self.platform = platform or _Win32()
        self.templates = templates
        self.visible_index = 0

    # -- proof ---------------------------------------------------------
    def foreground_is_invoice(self) -> bool:
        info = self.platform.foreground()
        if info is None:
            return False
        return self.process_name.lower() in (info.process or "").lower()

    def _editor(self) -> Optional[WindowInfo]:
        grid = self.geometry.grid
        best = None
        for child in self.platform.children(self.grid_hwnd):
            if child.class_name != "ThunderRT6TextBox":
                continue
            r = self.platform.rect(child.hwnd)
            inside = (grid.left - 2 <= r.left and r.left <= grid.right
                      and grid.top <= r.top <= grid.bottom)
            if inside and r.width and r.height:
                best = child
        return best

    def editor_rect(self) -> Optional[Rect]:
        editor = self._editor()
        return self.platform.rect(editor.hwnd) if editor else None

    # -- value ---------------------------------------------------------
    def editor_text(self) -> Optional[str]:
        editor = self._editor()
        if editor is None:
            return None
        return self.platform.text(editor.hwnd).strip()

    # -- keys ----------------------------------------------------------
    def type_text(self, text: str) -> None:
        # the whole value is checked before a single key is sent, so a refusal
        # never leaves half a value sitting in a cell
        keys = []
        for ch in str(text):
            vk = VK_DIGIT.get(ch)
            if vk is None:
                raise ScreenUnavailable(f"refusing to type {ch!r}: digits only")
            keys.append(vk)
        for vk in keys:
            self.platform.key(vk)

    def press_enter(self) -> None:
        self.platform.key(VK_RETURN)

    # -- the row -------------------------------------------------------
    def visible_row_index(self) -> int:
        return self.visible_index

    def printed_row_number(self, visible_index: int) -> Optional[int]:
        if self.templates is None:
            return None
        grid = self.geometry.grid
        box = cell_box(grid.left, grid.top, self.geometry.header_height,
                       self.geometry.row_height, visible_index,
                       column_width=ROW_COLUMN_WIDTH)
        cell = self.platform.grab(box)
        try:
            return read_number(cell, self.templates)
        except Exception:
            return None
