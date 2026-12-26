"""Low-level Windows input monitor (WH_KEYBOARD_LL + WH_MOUSE_LL).

Purely observational: CallNextHookEx is always called immediately so user input
never stalls. Vesper's own clicks pass through here as well, while the hands keep
their lock, so what Escx2 asks for is done by another thread. Events tagged with
VESPER_TAG in dwExtraInfo are ignored so Vesper never confuses its own injected
input with physical user takeover or Escx2.
"""

from __future__ import annotations

import ctypes
import logging
import queue
import threading
import time
from ctypes import wintypes
from typing import Callable

from .inputs import VESPER_TAG

log = logging.getLogger("vesper.hook")
WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
WM_QUIT = 0x0012
VK_ESCAPE = 0x1B

MOUSE_KINDS = {
    0x0200: "mouse_move",
    0x0201: "mouse_down",
    0x0204: "mouse_down",
    0x0207: "mouse_down",
    0x020A: "scroll",
    0x020E: "scroll",
}

ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


def key_event(wparam: int, info: KBDLLHOOKSTRUCT) -> tuple[str, int, bool] | None:
    """Return (kind, virtual_key, tagged) for key-down events, else None."""
    if wparam not in (WM_KEYDOWN, WM_SYSKEYDOWN):
        return None
    return "key_down", int(info.vkCode), int(info.dwExtraInfo) == VESPER_TAG


def mouse_event(wparam: int, info: MSLLHOOKSTRUCT) -> tuple[str, bool] | None:
    """Return (kind, tagged) for tracked mouse events, else None."""
    kind = MOUSE_KINDS.get(int(wparam))
    if kind is None:
        return None
    return kind, int(info.dwExtraInfo) == VESPER_TAG


class InputMonitor:
    """Tracks physical user key/mouse events apart from Vesper's EMMA_TAG input."""

    DOUBLE_ESC_S = 0.6

    def __init__(self, on_double_esc: Callable[[], None] | None = None,
                 on_user_input: Callable[[str, int | None, float], None] | None = None) -> None:
        self.on_double_esc = on_double_esc
        self.on_user_input = on_user_input
        self.user_key_count = 0
        self.user_mouse_count = 0
        self.last_user_input: float | None = None
        self.error: str = ""
        self._last_esc = 0.0
        self._thread: threading.Thread | None = None
        self._hook_thread_id: int | None = None
        self._ready = threading.Event()
        self._stopping = False
        self._asked: queue.SimpleQueue[bool] = queue.SimpleQueue()  # True: Esc twice. False: the end
        self._worker: threading.Thread | None = None

    def _start_worker(self) -> None:
        """Start the thread that does what Esc twice asks for, unless it is there."""
        if self._worker is None or not self._worker.is_alive():
            self._asked = queue.SimpleQueue()
            self._worker = threading.Thread(target=self._work, args=(self._asked,), name="vesper-double-esc", daemon=True)
            self._worker.start()

    def _work(self, asked: queue.SimpleQueue[bool]) -> None:
        while asked.get():  # one after another, and none is lost while the one before is still being done
            try:
                self.on_double_esc()
            except Exception:  # noqa: BLE001 - the next one has to work all the same
                log.exception("Esc twice")

    def handle(self, kind: str, keycode: int | None, tagged: bool, now: float | None = None) -> None:
        """Process a parsed hook event. Exposed for unit testing. Windows waits for it, so it only gives a signal."""
        if tagged:
            return
        t = time.monotonic() if now is None else now
        self.last_user_input = t
        if kind == "key_down":
            self.user_key_count += 1
            if keycode == VK_ESCAPE:
                if t - self._last_esc <= self.DOUBLE_ESC_S:
                    self._last_esc = 0.0
                    if self.on_double_esc:
                        self._start_worker()  # there since start(), except in tests that do without it
                        self._asked.put(True)
                else:
                    self._last_esc = t
        else:
            self.user_mouse_count += 1
        if self.on_user_input:
            self.on_user_input(kind, keycode, t)

    def _run(self) -> None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD)
        user32.SetWindowsHookExW.restype = wintypes.HANDLE
        user32.UnhookWindowsHookEx.argtypes = (wintypes.HANDLE,)
        user32.UnhookWindowsHookEx.restype = wintypes.BOOL
        user32.CallNextHookEx.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.CallNextHookEx.restype = LRESULT
        user32.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
        user32.GetMessageW.restype = ctypes.c_int
        user32.PeekMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT)
        user32.PeekMessageW.restype = wintypes.BOOL
        kernel32.GetCurrentThreadId.argtypes = ()
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        kernel32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
        kernel32.GetModuleHandleW.restype = wintypes.HANDLE

        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)

        def keyboard_proc(n_code, wparam, lparam):
            if n_code >= 0:
                try:
                    parsed = key_event(int(wparam), KBDLLHOOKSTRUCT.from_address(int(lparam)))
                    if parsed:
                        self.handle(parsed[0], parsed[1], parsed[2])
                except Exception:  # noqa: BLE001
                    pass
            return user32.CallNextHookEx(None, n_code, wparam, lparam)

        def mouse_proc(n_code, wparam, lparam):
            if n_code >= 0:
                try:
                    parsed = mouse_event(int(wparam), MSLLHOOKSTRUCT.from_address(int(lparam)))
                    if parsed:
                        self.handle(parsed[0], None, parsed[1])
                except Exception:  # noqa: BLE001
                    pass
            return user32.CallNextHookEx(None, n_code, wparam, lparam)

        kb_cb = HOOKPROC(keyboard_proc)
        ms_cb = HOOKPROC(mouse_proc)
        hmod = kernel32.GetModuleHandleW(None)
        hk_kb = user32.SetWindowsHookExW(WH_KEYBOARD_LL, kb_cb, hmod, 0)
        if not hk_kb:
            self.error = f"could not install keyboard hook (Windows error {ctypes.get_last_error()})"
            self._ready.set()
            return
        hk_ms = user32.SetWindowsHookExW(WH_MOUSE_LL, ms_cb, hmod, 0)
        if not hk_ms:
            err = ctypes.get_last_error()
            user32.UnhookWindowsHookEx(hk_kb)
            self.error = f"could not install mouse hook (Windows error {err})"
            self._ready.set()
            return
        self._hook_thread_id = int(kernel32.GetCurrentThreadId())
        self._ready.set()
        try:
            while not self._stopping and not self.error:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
        finally:
            user32.UnhookWindowsHookEx(hk_kb)
            user32.UnhookWindowsHookEx(hk_ms)
            self._hook_thread_id = None

    def start(self) -> "InputMonitor":
        if self._thread is not None and self._thread.is_alive():
            return self
        self._stopping = False
        self._ready.clear()
        self._start_worker()
        self._thread = threading.Thread(target=self._run, name="vesper-input-hook", daemon=True)
        self._thread.start()
        self._ready.wait(2.0)
        return self

    def stop(self) -> None:
        self._stopping = True
        tid = self._hook_thread_id
        if tid:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.PostThreadMessageW.argtypes = (wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
            user32.PostThreadMessageW.restype = wintypes.BOOL
            user32.PostThreadMessageW(int(tid), WM_QUIT, 0, 0)
        if self._thread and self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout=2.0)
        self._hook_thread_id = None
        if self._worker:
            self._asked.put(False)
            if self._worker is not threading.current_thread():
                self._worker.join(timeout=2.0)
            self._worker = None
