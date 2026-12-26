"""Mouse and keyboard through SendInput, with user takeover and a kill switch.

Every injected event carries EMMA_TAG in dwExtraInfo. All points are physical
pixels on the virtual desktop (the process is per-monitor DPI aware).
"""

from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes
from typing import Callable

user32 = ctypes.WinDLL("user32", use_last_error=True)

EMMA_TAG = 0x454D4D41  # "EMMA"
ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT
user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.VkKeyScanW.argtypes = (wintypes.WCHAR,)
user32.VkKeyScanW.restype = ctypes.c_short
user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
user32.MapVirtualKeyW.restype = wintypes.UINT

MOVE, ABS, VDESK = 0x0001, 0x8000, 0x4000
BUTTONS = {
    "left": (0x0002, 0x0004),
    "right": (0x0008, 0x0010),
    "middle": (0x0020, 0x0040),
}
WHEEL, HWHEEL = 0x0800, 0x1000
KEYUP, UNICODE, EXTENDED, SCANCODE = 0x0002, 0x0004, 0x0001, 0x0008

VK = {
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "cmd": 0x5B, "super": 0x5B,
    "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09, "space": 0x20,
    "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pgup": 0x21, "pagedown": 0x22, "pgdn": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "capslock": 0x14, "printscreen": 0x2C, "prtsc": 0x2C, "menu": 0x5D, "apps": 0x5D,
    "volumeup": 0xAF, "volumedown": 0xAE, "volumemute": 0xAD, "mute": 0xAD,
    "playpause": 0xB3, "nexttrack": 0xB0, "prevtrack": 0xB1, "stopmedia": 0xB2,
    "plus": 0xBB, "minus": 0xBD, "comma": 0xBC, "period": 0xBE,
    "rctrl": 0xA3, "lctrl": 0xA2, "rshift": 0xA1, "lshift": 0xA0, "ralt": 0xA5, "lalt": 0xA4,
    "pause": 0x13, "scrolllock": 0x91, "numlock": 0x90,
    **{f"f{i}": 0x6F + i for i in range(1, 25)},
    **{f"num{i}": 0x60 + i for i in range(10)},
}
_EXTENDED_VK = {0x2E, 0x2D, 0x24, 0x23, 0x21, 0x22, 0x25, 0x26, 0x27, 0x28, 0x5B, 0x5D, 0xA3, 0xA5, 0x2C, 0x90}
_MODS = {0x11, 0x10, 0x12, 0x5B}


class Stopped(Exception):
    """The user asked Emma to stop."""


class Takeover(Exception):
    """The user grabbed the mouse while Emma was acting."""


class InputBlocked(Exception):
    """Windows refused the input (usually an administrator window)."""


def parse_combo(combo: str) -> list[int]:
    """'ctrl+shift+s' -> virtual keys. Raises ValueError for an unknown key."""
    text = combo.strip()
    if not text:
        raise ValueError("empty key")
    # A literal plus: "ctrl++" or "+"
    parts = ["plus" if p == "" else p for p in text.replace("++", "+plus").split("+")] if text != "+" else ["plus"]
    out: list[int] = []
    for raw in parts:
        name = raw.strip().lower().replace(" ", "").replace("_", "").replace("arrow", "")
        if name in VK:
            out.append(VK[name])
            continue
        if len(name) == 1:
            code = user32.VkKeyScanW(name)
            if code != -1:
                if (code >> 8) & 1 and 0x10 not in out:
                    out.append(0x10)
                out.append(code & 0xFF)
                continue
        raise ValueError(f"unknown key: {raw!r}")
    return out


def cursor() -> tuple[int, int]:
    p = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def virtual_screen() -> tuple[int, int, int, int]:
    g = user32.GetSystemMetrics
    return g(76), g(77), g(78), g(79)


def _send(*items: INPUT) -> None:
    arr = (INPUT * len(items))(*items)
    sent = user32.SendInput(len(items), arr, ctypes.sizeof(INPUT))
    if sent != len(items):
        raise InputBlocked("Windows refused the input; the window in front probably runs as administrator")


def _mouse(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
    i = INPUT(type=0)
    i.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, EMMA_TAG)
    return i


def _key(vk: int, up: bool = False) -> INPUT:
    i = INPUT(type=1)
    flags = (KEYUP if up else 0) | (EXTENDED if vk in _EXTENDED_VK else 0)
    i.ki = KEYBDINPUT(vk, user32.MapVirtualKeyW(vk, 0), flags, 0, EMMA_TAG)
    return i


def _unicode(unit: int, up: bool) -> INPUT:
    i = INPUT(type=1)
    i.ki = KEYBDINPUT(0, unit, UNICODE | (KEYUP if up else 0), 0, EMMA_TAG)
    return i


class Hands:
    """Emma's hands. One command at a time; stop() works from any thread."""

    TAKEOVER_PX = 24

    def __init__(self, coexist: Callable[[], bool] = lambda: False,
                 on_cursor: Callable[[int, int, str], None] = lambda x, y, s: None) -> None:
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._held_keys: list[int] = []
        self._held_buttons: list[str] = []
        self._expected: tuple[int, int] | None = None
        self._coexist = coexist
        self._on_cursor = on_cursor
        self._vpos: tuple[int, int] | None = None
        self.last_injected_esc = 0.0

    # -- control ---------------------------------------------------------
    def stop(self) -> None:
        self._stop.set()
        self._on_cursor(0, 0, "hide")

    def begin(self) -> None:
        """Start a new batch: forget an old stop and the old pointer position."""
        self._stop.clear()
        self._expected = None

    def check(self) -> None:
        if self._stop.is_set():
            self.release_all()
            raise Stopped()
        if not self._coexist() and self._expected is not None:
            x, y = cursor()
            ex, ey = self._expected
            if abs(x - ex) > self.TAKEOVER_PX or abs(y - ey) > self.TAKEOVER_PX:
                self.release_all()
                self._expected = None
                raise Takeover()

    def pause(self, seconds: float) -> None:
        end = time.perf_counter() + seconds
        while True:
            self.check()
            left = end - time.perf_counter()
            if left <= 0:
                return
            time.sleep(min(0.02, left))

    def release_all(self) -> None:
        with self._lock:
            for vk in reversed(self._held_keys):
                try:
                    _send(_key(vk, True))
                except InputBlocked:
                    pass
            for b in self._held_buttons:
                try:
                    _send(_mouse(BUTTONS[b][1]))
                except InputBlocked:
                    pass
            self._held_keys.clear()
            self._held_buttons.clear()

    # -- mouse -----------------------------------------------------------
    def _jump_raw(self, x: float, y: float) -> None:
        vx, vy, vw, vh = virtual_screen()
        nx = int(round((x - vx) * 65535 / max(1, vw - 1)))
        ny = int(round((y - vy) * 65535 / max(1, vh - 1)))
        _send(_mouse(MOVE | ABS | VDESK, nx, ny))

    def _jump(self, x: float, y: float) -> None:
        self._jump_raw(x, y)
        self._expected = (int(x), int(y))

    def _atomic_at(self, x: int, y: int, fn: Callable[[], None]) -> None:
        """Jump OS cursor to (x, y), run fn(), and restore user's OS cursor immediately when coexisting."""
        with self._lock:
            ux, uy = cursor()
            self._jump_raw(x, y)
            time.sleep(0.004)
            try:
                fn()
            finally:
                time.sleep(0.002)
                try:
                    self._jump_raw(ux, uy)
                except InputBlocked:
                    pass

    def move(self, x: int, y: int, duration: float = 0.07, _state: str = "move", _physical: bool = False) -> None:
        self.check()
        vx, vy, vw, vh = virtual_screen()
        if not (vx <= x < vx + vw and vy <= y < vy + vh):
            raise ValueError(f"point {x},{y} is outside the screen")
        coexist = self._coexist() and not _physical
        sx, sy = (self._vpos or cursor()) if coexist else cursor()
        steps = max(1, int(duration / 0.008))
        for i in range(1, steps + 1):
            t = i / steps
            e = t * t * (3 - 2 * t)
            cx, cy = sx + (x - sx) * e, sy + (y - sy) * e
            if not coexist:
                self._jump(cx, cy)
            self._vpos = (round(cx), round(cy))
            self._on_cursor(round(cx), round(cy), _state)
            if i < steps:
                time.sleep(0.008)
                self.check()

    def click(self, x: int | None = None, y: int | None = None, button: str = "left", count: int = 1,
              mods: str = "") -> None:
        down, up = BUTTONS[button]
        if self._coexist():
            if x is not None and y is not None:
                self.move(x, y)
                tx, ty = x, y
            elif self._vpos is not None:
                tx, ty = self._vpos
            else:
                tx, ty = cursor()
            self.check()
            keys = parse_combo(mods) if mods else []

            def do_click() -> None:
                with self._holding(keys):
                    for i in range(count):
                        _send(_mouse(down))
                        time.sleep(0.012)
                        _send(_mouse(up))
                        if i + 1 < count:
                            time.sleep(0.04)

            self._vpos = (tx, ty)
            self._on_cursor(tx, ty, "click")
            self._atomic_at(tx, ty, do_click)
            return

        if x is not None and y is not None:
            self.move(x, y)
            time.sleep(0.012)
        self.check()
        tx, ty = (x, y) if x is not None and y is not None else cursor()
        self._on_cursor(tx, ty, "click")
        keys = parse_combo(mods) if mods else []
        with self._holding(keys):
            for i in range(count):
                _send(_mouse(down))
                time.sleep(0.012)
                _send(_mouse(up))
                if i + 1 < count:
                    time.sleep(0.04)

    def tap(self, x: int, y: int, hold: float = 0.008) -> None:
        """A click without the glide, for games."""
        self.check()
        down, up = BUTTONS["left"]
        self._vpos = (x, y)
        self._on_cursor(x, y, "click")
        if self._coexist():
            def do_tap() -> None:
                _send(_mouse(down))
                time.sleep(hold)
                _send(_mouse(up))
            self._atomic_at(x, y, do_tap)
            return
        self._jump(x, y)
        _send(_mouse(down))
        time.sleep(hold)
        _send(_mouse(up))

    def drag(self, points: list[tuple[int, int]], button: str = "left", duration: float = 0.35, mods: str = "") -> None:
        if len(points) < 2:
            raise ValueError("a drag needs at least two points")
        down, up = BUTTONS[button]
        coexist = self._coexist()
        ux, uy = cursor() if coexist else (0, 0)
        if coexist:
            self.move(*points[0], _state="drag")
            self._jump_raw(*points[0])
        else:
            self.move(*points[0])
        keys = parse_combo(mods) if mods else []
        with self._holding(keys):
            _send(_mouse(down))
            self._held_buttons.append(button)
            try:
                time.sleep(0.05)
                per = max(0.06, duration / (len(points) - 1))
                for p in points[1:]:
                    self.move(*p, duration=per, _state="drag", _physical=True)
                time.sleep(0.05)
            finally:
                if button in self._held_buttons:
                    _send(_mouse(up))
                    self._held_buttons.remove(button)
                if coexist:
                    try:
                        self._jump_raw(ux, uy)
                    except InputBlocked:
                        pass

    def scroll(self, notches: float, x: int | None = None, y: int | None = None, horizontal: bool = False,
               mods: str = "") -> None:
        """notches > 0 scrolls down (or right)."""
        keys = parse_combo(mods) if mods else []
        sign = 1 if notches > 0 else -1
        if self._coexist() and x is not None and y is not None:
            self.move(x, y, 0.03)
            def do_scroll() -> None:
                with self._holding(keys):
                    for _ in range(max(1, int(round(abs(notches))))):
                        self.check()
                        delta = 120 * sign if horizontal else -120 * sign
                        _send(_mouse(HWHEEL if horizontal else WHEEL, data=delta))
                        time.sleep(0.006)
            self._atomic_at(x, y, do_scroll)
            return
        if x is not None and y is not None:
            self.move(x, y, 0.03)
        with self._holding(keys):
            for _ in range(max(1, int(round(abs(notches))))):
                self.check()
                delta = 120 * sign if horizontal else -120 * sign
                _send(_mouse(HWHEEL if horizontal else WHEEL, data=delta))
                time.sleep(0.006)

    # -- keyboard --------------------------------------------------------
    def _holding(self, keys: list[int]):
        hands = self

        class Hold:
            def __enter__(self):
                for vk in keys:
                    _send(_key(vk))
                    hands._held_keys.append(vk)

            def __exit__(self, *exc):
                for vk in reversed(keys):
                    if vk in hands._held_keys:
                        _send(_key(vk, True))
                        hands._held_keys.remove(vk)

        return Hold()

    def press(self, combo: str, times: int = 1) -> None:
        keys = parse_combo(combo)
        for i in range(max(1, times)):
            self.check()
            if 0x1B in keys:
                self.last_injected_esc = time.monotonic()
            with self._holding(keys):
                time.sleep(0.012)
            if i + 1 < times:
                time.sleep(0.02)

    def type(self, text: str, pace: float = 0.0035) -> None:
        """Type Unicode text, independent of the keyboard layout or an IME such as UniKey."""
        for ch in text.replace("\r\n", "\n"):
            self.check()
            if ch == "\n":
                self.press("enter")
            elif ch == "\t":
                self.press("tab")
            else:
                raw = ch.encode("utf-16-le")
                for i in range(0, len(raw), 2):
                    unit = int.from_bytes(raw[i:i + 2], "little")
                    _send(_unicode(unit, False), _unicode(unit, True))
            time.sleep(pace)


def key_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)
