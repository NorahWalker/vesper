"""What the user's own mouse and keyboard do, reported by Windows after the fact (Raw Input).

Nothing here sits between the user and their apps, so it cannot slow a game down. It only runs
while the user has asked Vesper to watch, and while Vesper repeats something, to notice the user taking over.
"""

from __future__ import annotations

import ctypes
import logging
import threading
import time
from ctypes import wintypes
from typing import Callable

from .inputs import VESPER_TAG

log = logging.getLogger("vesper.rawinput")
user32 = ctypes.WinDLL("user32", use_last_error=True)

_INPUT, _QUIT = 0x00FF, 0x0012
_SINK, _REMOVE = 0x100, 0x1
BUTTONS = ((0x0001, "left", True), (0x0002, "left", False), (0x0004, "right", True), (0x0008, "right", False),
           (0x0010, "middle", True), (0x0020, "middle", False), (0x0040, "x1", True), (0x0080, "x1", False),
           (0x0100, "x2", True), (0x0200, "x2", False))


class _Device(ctypes.Structure):
    _fields_ = [("page", wintypes.USHORT), ("usage", wintypes.USHORT), ("flags", wintypes.DWORD), ("target", wintypes.HWND)]


class _Header(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("size", wintypes.DWORD), ("device", wintypes.HANDLE), ("wparam", wintypes.WPARAM)]


class _Mouse(ctypes.Structure):
    _fields_ = [("flags", wintypes.USHORT), ("_pad", wintypes.USHORT), ("buttons", wintypes.USHORT), ("data", ctypes.c_short),
                ("raw", wintypes.ULONG), ("dx", wintypes.LONG), ("dy", wintypes.LONG), ("extra", wintypes.ULONG)]


class _Keyboard(ctypes.Structure):
    _fields_ = [("scan", wintypes.USHORT), ("flags", wintypes.USHORT), ("_reserved", wintypes.USHORT), ("vk", wintypes.USHORT),
                ("message", wintypes.UINT), ("extra", wintypes.ULONG)]


class _Data(ctypes.Union):
    _fields_ = [("mouse", _Mouse), ("key", _Keyboard)]


class _Raw(ctypes.Structure):
    _fields_ = [("header", _Header), ("data", _Data)]


class _CursorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("flags", wintypes.DWORD), ("cursor", wintypes.HANDLE), ("pt", wintypes.POINT)]


user32.GetRawInputData.argtypes = (wintypes.HANDLE, wintypes.UINT, ctypes.c_void_p, ctypes.POINTER(wintypes.UINT), wintypes.UINT)
user32.GetRawInputData.restype = wintypes.UINT
user32.RegisterRawInputDevices.argtypes = (ctypes.POINTER(_Device), wintypes.UINT, wintypes.UINT)
user32.CreateWindowExW.argtypes = (wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID)
user32.CreateWindowExW.restype = wintypes.HWND
user32.DefWindowProcW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.DefWindowProcW.restype = ctypes.c_ssize_t


def cursor_hidden() -> bool:
    """True while a game has taken the pointer away to steer the view."""
    c = _CursorInfo(size=ctypes.sizeof(_CursorInfo))
    return bool(user32.GetCursorInfo(ctypes.byref(c))) and c.flags == 0


class Listener:
    """Calls `on(time, kind, a, b, x, y)` for each real input event, on its own thread:

    ("move", dx, dy)   ("down" / "up", button, 0)   ("wheel" / "hwheel", delta, 0)   ("key", vk, scan | flags << 16)
    x, y is where the pointer was. Vesper's own input is left out."""

    def __init__(self, on: Callable[[float, str, object, int, int, int], None]) -> None:
        self.on = on
        self._thread = threading.Thread(target=self._run, daemon=True, name="raw-input")
        self._id = 0
        self._up = threading.Event()
        self.error = ""

    def start(self) -> None:
        self._thread.start()
        self._up.wait(3)
        if self.error:
            raise OSError(self.error)

    def stop(self) -> None:
        if self._id:
            user32.PostThreadMessageW(self._id, _QUIT, 0, 0)
            self._thread.join(2)

    def _register(self, flags: int, target) -> bool:
        both = (_Device * 2)(_Device(1, 2, flags, target), _Device(1, 6, flags, target))
        return bool(user32.RegisterRawInputDevices(both, 2, ctypes.sizeof(_Device)))

    def _run(self) -> None:
        from .windows import dpi_aware_thread

        dpi_aware_thread()
        self._id = ctypes.windll.kernel32.GetCurrentThreadId()
        hwnd = user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, wintypes.HWND(-3), None, None, None)
        if not hwnd or not self._register(_SINK, hwnd):
            self.error = f"Windows did not let Vesper watch the mouse and keyboard (error {ctypes.get_last_error()})"
            self._up.set()
            return
        self._up.set()
        msg, raw = wintypes.MSG(), _Raw()
        head = ctypes.sizeof(_Header)
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == _INPUT:
                    size = wintypes.UINT(ctypes.sizeof(raw))
                    if user32.GetRawInputData(msg.lParam, 0x10000003, ctypes.byref(raw), ctypes.byref(size), head) != 0xFFFFFFFF:
                        try:
                            self._event(raw, msg.pt.x, msg.pt.y)
                        except Exception:  # noqa: BLE001 - one odd event must not end the recording
                            log.exception("input event")
                user32.DefWindowProcW(msg.hWnd, msg.message, msg.wParam, msg.lParam)
        finally:
            self._register(_REMOVE, None)
            user32.DestroyWindow(hwnd)

    def _event(self, raw: _Raw, x: int, y: int) -> None:
        now = time.perf_counter()
        if raw.header.type == 0:
            m = raw.data.mouse
            if m.extra == VESPER_TAG:
                return
            if m.dx or m.dy:
                self.on(now, "move", 0 if m.flags & 1 else m.dx, 0 if m.flags & 1 else m.dy, x, y)
            for bit, name, down in BUTTONS:
                if m.buttons & bit:
                    self.on(now, "down" if down else "up", name, 0, x, y)
            if m.buttons & 0x0C00:
                self.on(now, "wheel" if m.buttons & 0x0400 else "hwheel", m.data, 0, x, y)
        elif raw.header.type == 1:
            k = raw.data.key
            # No device: typed by a program, such as UniKey turning keys into Vietnamese letters. Replaying the
            # user's own keys makes that happen again by itself.
            if raw.header.device and k.extra != VESPER_TAG and 0 < k.vk < 0xE7:
                self.on(now, "key", k.vk, k.scan | (k.flags & 7) << 16, x, y)
