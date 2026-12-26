"""Windows, processes and app launching."""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import threading
import time
import unicodedata
from ctypes import wintypes
from dataclasses import dataclass

import psutil
from rapidfuzz import fuzz, process as rf_process

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")

for fn, args, res in (
    (user32.GetForegroundWindow, (), wintypes.HWND),
    (user32.GetWindowTextW, (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int), ctypes.c_int),
    (user32.GetClassNameW, (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int), ctypes.c_int),
    (user32.GetWindowThreadProcessId, (wintypes.HWND, ctypes.POINTER(wintypes.DWORD)), wintypes.DWORD),
    (user32.IsWindowVisible, (wintypes.HWND,), wintypes.BOOL),
    (user32.IsIconic, (wintypes.HWND,), wintypes.BOOL),
    (user32.ShowWindow, (wintypes.HWND, ctypes.c_int), wintypes.BOOL),
    (user32.SetForegroundWindow, (wintypes.HWND,), wintypes.BOOL),
    (user32.PostMessageW, (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM), wintypes.BOOL),
    (user32.WindowFromPoint, (wintypes.POINT,), wintypes.HWND),
    (user32.GetAncestor, (wintypes.HWND, wintypes.UINT), wintypes.HWND),
    (kernel32.OpenProcess, (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD), wintypes.HANDLE),
    (kernel32.CloseHandle, (wintypes.HANDLE,), wintypes.BOOL),
    (advapi32.OpenProcessToken, (wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)), wintypes.BOOL),
    (
        advapi32.GetTokenInformation,
        (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)),
        wintypes.BOOL,
    ),
    (dwmapi.DwmGetWindowAttribute, (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD), ctypes.c_long),
):
    fn.argtypes, fn.restype = args, res

_NO_WINDOW = 0x08000000


def dpi_aware() -> None:
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        user32.SetProcessDPIAware()


def dpi_aware_thread() -> None:
    """Positions in physical pixels on this thread, whatever the program as a whole is set to."""
    try:
        user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        pass


def at(x: int, y: int) -> int:
    """The top-level window under a point, or 0."""
    hwnd = user32.WindowFromPoint(wintypes.POINT(x, y))
    return user32.GetAncestor(hwnd, 2) or 0 if hwnd else 0


@dataclass(frozen=True)
class Win:
    hwnd: int
    title: str
    exe: str
    pid: int
    rect: tuple[int, int, int, int]
    minimized: bool


def _text(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def _exe(pid: int) -> str:
    try:
        return psutil.Process(pid).name()
    except (psutil.Error, OSError):
        return ""


def describe(hwnd: int) -> Win:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    r = wintypes.RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:
        user32.GetWindowRect(hwnd, ctypes.byref(r))
    return Win(int(hwnd), _text(hwnd), _exe(pid.value), pid.value, (r.left, r.top, r.right, r.bottom),
               bool(user32.IsIconic(hwnd)))


def foreground() -> Win | None:
    hwnd = user32.GetForegroundWindow()
    return describe(hwnd) if hwnd else None


def fullscreen_in_front() -> bool:
    """A game or film covers a whole screen, taskbar included."""
    hwnd = user32.GetForegroundWindow()
    name = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, name, 64)
    if not hwnd or name.value in ("Progman", "WorkerW", "Shell_TrayWnd", "XamlExplorerHostIslandWindow"):
        return False
    r = ctypes.wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    if user32.IsZoomed(hwnd):
        return False
    w, h = r.right - r.left, r.bottom - r.top
    import win32api

    try:
        m = win32api.GetMonitorInfo(win32api.MonitorFromWindow(hwnd, 2))["Monitor"]
    except Exception:  # noqa: BLE001 - pywintypes.error: the window has just closed
        return False
    return w >= m[2] - m[0] and h >= m[3] - m[1]


def list_windows() -> list[Win]:
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or not _text(hwnd):
            return True
        cloaked = wintypes.DWORD()
        dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)
        if cloaked.value or user32.GetWindowLongW(hwnd, -20) & 0x80:  # cloaked, or a tool window
            return True
        found.append(int(hwnd))
        return True

    user32.EnumWindows(each, 0)
    own = os.getpid()
    return [w for w in map(describe, found) if w.pid != own and w.title != "Program Manager"]


def is_elevated(pid: int) -> bool:
    """True when the process runs as administrator (or refuses to say)."""
    h = kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return False
    try:
        tok = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(h, 0x0008, ctypes.byref(tok)):
            return True
        try:
            val, n = wintypes.DWORD(), wintypes.DWORD()
            ok = advapi32.GetTokenInformation(tok, 20, ctypes.byref(val), 4, ctypes.byref(n))
            return bool(ok and val.value)
        finally:
            kernel32.CloseHandle(tok)
    finally:
        kernel32.CloseHandle(h)


def focus(hwnd: int) -> bool:
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    if user32.GetForegroundWindow() == hwnd:
        return True
    # Windows only lets the process with the last input change the foreground:
    # an ignored key (0xE8 is unassigned) makes that us.
    user32.keybd_event(0xE8, 0, 0, 0)
    user32.keybd_event(0xE8, 0, 2, 0)
    user32.SetForegroundWindow(hwnd)
    for _ in range(25):
        if user32.GetForegroundWindow() == hwnd:
            return True
        time.sleep(0.01)
    fg = user32.GetForegroundWindow()
    a, b = kernel32.GetCurrentThreadId(), user32.GetWindowThreadProcessId(fg, None)
    user32.AttachThreadInput(a, b, True)
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        user32.AttachThreadInput(a, b, False)
    time.sleep(0.05)
    return user32.GetForegroundWindow() == hwnd


def fold(s: str) -> str:
    """Lowercase without accents: 'Cốc Cốc' -> 'coc coc'."""
    s = s.replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c)).lower().strip()


# What people say -> what Windows calls it.
ALIASES = {
    "premiere": "Adobe Premiere Pro", "premier": "Adobe Premiere Pro", "pr": "Adobe Premiere Pro",
    "premiere pro": "Adobe Premiere Pro", "after effect": "Adobe After Effects", "after effects": "Adobe After Effects",
    "ae": "Adobe After Effects", "photoshop": "Adobe Photoshop", "ps": "Adobe Photoshop",
    "chrome": "Google Chrome", "edge": "Microsoft Edge", "vscode": "Visual Studio Code", "vs code": "Visual Studio Code",
    "code": "Visual Studio Code", "telegram": "Telegram Desktop", "obs": "OBS Studio",
    "cap cut": "CapCut", "chat gpt": "ChatGPT", "codex": "ChatGPT", "topaz": "Topaz Video AI",
    "may tinh": "Calculator", "calculator": "Calculator", "cai dat": "Settings", "settings": "Settings",
    "file": "File Explorer", "explorer": "File Explorer", "file explorer": "File Explorer",
    "thu muc": "File Explorer", "so tay": "Notepad", "notepad": "Notepad", "trinh duyet": "Google Chrome",
}


class AppIndex:
    """Start-menu apps, loaded once in the background."""

    def __init__(self) -> None:
        self.apps: dict[str, str] = {}
        self._ready = threading.Event()

    def load(self) -> None:
        cmd = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
               "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress")
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, timeout=30,
                                 creationflags=_NO_WINDOW).stdout.decode("utf-8", "replace")
            for a in json.loads(out or "[]"):
                if "uninstall" not in a["Name"].lower():
                    self.apps.setdefault(a["Name"], a["AppID"])
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        finally:
            self._ready.set()

    def start(self) -> None:
        threading.Thread(target=self.load, daemon=True, name="app-index").start()

    def match(self, spoken: str, cutoff: int = 80) -> str | None:
        """The installed app the user most likely means, or None."""
        self._ready.wait(8)
        want = fold(spoken)
        want = fold(ALIASES.get(want, want))
        if not want:
            return None
        names = {fold(n): n for n in self.apps}
        if want in names:
            return names[want]
        starts = sorted((k for k in names if k.startswith(want + " ")), key=len)
        if starts:
            return names[starts[0]]
        if len(want) < 4:
            return None
        hit = rf_process.extractOne(want, names.keys(), scorer=fuzz.WRatio, score_cutoff=max(cutoff, 88))
        if hit and fuzz.ratio(want, hit[0]) >= 60:
            return names[hit[0]]
        return None

    def launch(self, name: str) -> None:
        os.startfile(f"shell:AppsFolder\\{self.apps[name]}")


def find_window(spoken: str, app_name: str | None = None) -> Win | None:
    want = fold(spoken)
    want = fold(ALIASES.get(want, want))
    names = [n for n in {want, fold(app_name or "")} if n]
    for w in list_windows():
        exe = fold(w.exe).removesuffix(".exe")
        title = fold(w.title)
        for n in names:
            if n in (exe, title) or title.endswith(f"- {n}") or title.startswith(n) or (len(n) > 3 and n in title) \
                    or (len(n) > 3 and n.replace(" ", "") in exe):
                return w
    return None


def open_app(spoken: str, index: AppIndex, wait: float = 6.0) -> tuple[bool, str]:
    """Switch to the app when it is open, else start it. Returns (ok, message)."""
    name = index.match(spoken)
    win = find_window(spoken, name)
    if win:
        ok = focus(win.hwnd)
        return ok, f"switched to {win.title!r}" if ok else f"could not bring {win.title!r} to the front"
    if not name:
        return False, f"no installed app or open window matches {spoken!r}"
    before = {w.hwnd for w in list_windows()}
    index.launch(name)
    end = time.monotonic() + wait
    while time.monotonic() < end:
        time.sleep(0.1)
        fresh = [w for w in list_windows() if w.hwnd not in before]
        if fresh:
            focus(fresh[0].hwnd)
            return True, f"opened {name}: window {fresh[0].title!r}"
    return True, f"started {name}; its window has not appeared yet"


class FocusLog:
    """Remembers which windows were in front, so Vesper knows what just happened."""

    def __init__(self, size: int = 12) -> None:
        self.size = size
        self.items: list[tuple[float, str, str]] = []

    def poll(self) -> None:
        w = foreground()
        if not w or w.pid == os.getpid() or not w.title:
            return
        if not self.items or self.items[-1][1:] != (w.exe, w.title):
            self.items.append((time.time(), w.exe, w.title))
            del self.items[:-self.size]

    def text(self) -> str:
        now = time.time()
        return "; ".join(f"{int(now - t)}s ago {e}: {ti[:60]}" for t, e, ti in self.items[-6:])
