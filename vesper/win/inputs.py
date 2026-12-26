"""Mouse and keyboard through SendInput, with user takeover and a kill switch.

Every injected event carries VESPER_TAG in dwExtraInfo. All points are physical
pixels on the virtual desktop (the process is per-monitor DPI aware).
"""

from __future__ import annotations

import ctypes
import math
import threading
import time
from contextlib import contextmanager
from ctypes import wintypes
from typing import Callable

user32 = ctypes.WinDLL("user32", use_last_error=True)

VESPER_TAG = 0x56535052  # "VSPR"
ULONG_PTR = ctypes.c_size_t
TYPE_GAP_S = 0.015
WHOLE_CLICKS = 3  # a double or triple click is one thing; a longer row of clicks can end after any of them
_MODIFIERS = {"shift": {0x10, 0xA0, 0xA1}, "ctrl": {0x11, 0xA2, 0xA3}, "alt": {0x12, 0xA4, 0xA5}, "win": {0x5B, 0x5C}}
MODIFIER_VKS = (0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C)
_WM_KEYDOWN, _WM_KEYUP, _WM_CHAR = 0x0100, 0x0101, 0x0102
_WM_MOUSE_BTNS = {
    "left": (0x0201, 0x0202, 0x0001),
    "right": (0x0204, 0x0205, 0x0002),
    "middle": (0x0207, 0x0208, 0x0010),
}
_WM_MOUSEWHEEL, _WM_MOUSEHWHEEL = 0x020A, 0x020E
_GWL_STYLE, _ES_PASSWORD = -16, 0x0020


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
user32.VkKeyScanExW.argtypes = (wintypes.WCHAR, wintypes.HKL)
user32.VkKeyScanExW.restype = ctypes.c_short
user32.GetKeyboardLayout.argtypes = (wintypes.DWORD,)
user32.GetKeyboardLayout.restype = wintypes.HKL
user32.GetForegroundWindow.argtypes = ()
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.PostMessageW.restype = wintypes.BOOL
user32.ScreenToClient.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
user32.ScreenToClient.restype = wintypes.BOOL
user32.WindowFromPoint.argtypes = (wintypes.POINT,)
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int)
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t

MOVE, ABS, VDESK = 0x0001, 0x8000, 0x4000
BUTTONS = {
    "left": (0x0002, 0x0004),
    "right": (0x0008, 0x0010),
    "middle": (0x0020, 0x0040),
}
WHEEL, HWHEEL = 0x0800, 0x1000
KEYUP, UNICODE, EXTENDED, SCANCODE = 0x0002, 0x0004, 0x0001, 0x0008

VK = {
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "option": 0xA4, "win": 0x5B, "cmd": 0x5B, "super": 0x5B,
    "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09, "space": 0x20,
    "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "forwarddelete": 0x2E, "insert": 0x2D, "help": 0x2F,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pgup": 0x21, "pagedown": 0x22, "pgdn": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "capslock": 0x14, "printscreen": 0x2C, "prtsc": 0x2C, "menu": 0x5D, "apps": 0x5D,
    "volumeup": 0xAF, "volumedown": 0xAE, "volumemute": 0xAD, "mute": 0xAD,
    "playpause": 0xB3, "nexttrack": 0xB0, "prevtrack": 0xB1, "stopmedia": 0xB2,
    "plus": 0xBB, "minus": 0xBD, "comma": 0xBC, "period": 0xBE,
    "rctrl": 0xA3, "rightctrl": 0xA3, "rightcontrol": 0xA3, "lctrl": 0xA2, "leftctrl": 0xA2, "leftcontrol": 0xA2,
    "rshift": 0xA1, "rightshift": 0xA1, "lshift": 0xA0, "leftshift": 0xA0,
    "ralt": 0xA5, "rightalt": 0xA5, "rightoption": 0xA5, "lalt": 0xA4, "leftalt": 0xA4,
    "rwin": 0x5C, "rightwin": 0x5C, "rightcmd": 0x5C,
    "pause": 0x13, "scrolllock": 0x91, "numlock": 0x90,
    **{f"f{i}": 0x6F + i for i in range(1, 25)},
    **{f"num{i}": 0x60 + i for i in range(10)},
}
_EXTENDED_VK = {
    0x2E, 0x2D, 0x24, 0x23, 0x21, 0x22, 0x25, 0x26, 0x27, 0x28,
    0x5B, 0x5C, 0x5D, 0xA3, 0xA5, 0x2C, 0x90, 0xAD, 0xAE, 0xAF,
}
_MODS = {0x11, 0x10, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}


class Stopped(Exception):
    """The user asked Vesper to stop."""


class Takeover(Exception):
    """The user grabbed the mouse while Vesper was acting."""


class InputBlocked(Exception):
    """Windows refused the input (usually an administrator window)."""


def normalize_absolute(x: float, y: float, left: int, top: int, width: int, height: int) -> tuple[int, int]:
    """Map virtual-desktop pixels to SendInput 0..65535 using Freefall's pixel-center formula."""

    def axis(value: float, origin: int, span: int) -> int:
        if span <= 1:
            return 0
        pixel = math.floor(value) - origin
        scaled = math.ceil(((pixel + 0.5) * 65536.0 / span) - 0.5)
        return max(0, min(65535, int(scaled)))

    return axis(x, left, width), axis(y, top, height)


def _foreground_layout() -> int:
    try:
        hwnd = user32.GetForegroundWindow()
        tid = user32.GetWindowThreadProcessId(hwnd, None) if hwnd else 0
        return int(user32.GetKeyboardLayout(tid) or 0)
    except Exception:  # noqa: BLE001
        return 0


def parse_combo(combo: str) -> list[int]:
    """'ctrl+shift+s' -> virtual keys. Raises ValueError for an unknown key."""
    text = combo.strip()
    if not text:
        raise ValueError("empty key")
    # A literal plus: "ctrl++" or "+"
    parts = ["plus" if p == "" else p for p in text.replace("++", "+plus").split("+")] if text != "+" else ["plus"]
    out: list[int] = []
    hkl = None
    for raw in parts:
        name = raw.strip().lower().replace(" ", "").replace("_", "").replace("arrow", "")
        if name in VK:
            out.append(VK[name])
            continue
        if len(name) == 1:
            if hkl is None:
                hkl = _foreground_layout()
            code = user32.VkKeyScanExW(name, hkl) if hkl else user32.VkKeyScanW(name)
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
    i.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, VESPER_TAG)
    return i


def _key(vk: int, up: bool = False) -> INPUT:
    i = INPUT(type=1)
    flags = (KEYUP if up else 0) | (EXTENDED if vk in _EXTENDED_VK else 0)
    i.ki = KEYBDINPUT(vk, user32.MapVirtualKeyW(vk, 0), flags, 0, VESPER_TAG)
    return i


def quietly(vks) -> list[INPUT]:
    """To be sent before these keys are let go of without the rest of their combination. Win that comes up alone opens Start, Alt the
    menu bar, and Ctrl+Shift switches the input language. After another key they do nothing, and this one does nothing itself."""
    vks = set(vks)
    kinds = {k for k, sides in _MODIFIERS.items() if sides & vks}
    alone = vks <= set().union(*_MODIFIERS.values()) and (kinds & {"win", "alt"} or kinds == {"ctrl", "shift"})
    return [_key(0xE8), _key(0xE8, True)] if alone else []


def _unicode(unit: int, up: bool) -> INPUT:
    i = INPUT(type=1)
    i.ki = KEYBDINPUT(0, unit, UNICODE | (KEYUP if up else 0), 0, VESPER_TAG)
    return i


class Hands:
    """Vesper's hands. One command at a time; stop() works from any thread."""

    TAKEOVER_PX = 24

    def __init__(self, coexist: Callable[[], bool] = lambda: False,
                 on_cursor: Callable[[int, int, str], None] = lambda x, y, s: None,
                 user_event_count: Callable[[], int] | None = None) -> None:
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._held_keys: list[int] = []
        self._held_buttons: list[str] = []
        self._expected: tuple[int, int] | None = None
        self._coexist = coexist
        self._on_cursor = on_cursor
        self._user_event_count = user_event_count
        self._vpos: tuple[int, int] | None = None
        self.last_injected_esc = 0.0
        self.last_start_key_at = 0.0

    # -- control ---------------------------------------------------------
    def stop(self) -> None:
        self._stop.set()
        self.release_all()  # here and not in the thread that works: it may be waiting for the rest of a reply
        self._on_cursor(0, 0, "hide")

    def begin(self) -> None:
        """Start a new batch: forget an old stop and the old pointer position."""
        self._stop.clear()
        self._expected = None

    def _unless_stopped(self) -> None:
        """For right before something goes down, with the lock held: a stop may have come since the last check, and let go of the rest of it."""
        if self._stop.is_set():
            self.release_all()
            raise Stopped()

    def check(self) -> None:
        self._unless_stopped()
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
        """Buttons first: a drag with Ctrl has to end while Ctrl is still down."""
        with self._lock:
            for b in self._held_buttons:
                try:
                    _send(_mouse(BUTTONS[b][1]))
                except InputBlocked:
                    pass
            for key in (*quietly(self._held_keys), *(_key(vk, True) for vk in reversed(self._held_keys))):
                try:
                    _send(key)
                except InputBlocked:
                    pass
            self._held_keys.clear()
            self._held_buttons.clear()

    def _put_down(self, keys: list[int], button: str = "") -> None:
        for vk in keys:
            _send(_key(vk))
            self._held_keys.append(vk)
        if button:
            _send(_mouse(BUTTONS[button][0]))
            self._held_buttons.append(button)

    def _let_go(self, keys: list[int], button: str = "") -> None:
        """The other way round, as far as a stop has not done it yet. What Windows refuses does not keep the rest down."""
        refused = None
        with self._lock:
            if button in self._held_buttons:
                try:
                    _send(_mouse(BUTTONS[button][1]))
                    self._held_buttons.remove(button)
                except InputBlocked as e:
                    refused = e
            for vk in reversed(keys):
                if vk in self._held_keys:
                    try:
                        _send(_key(vk, True))
                        self._held_keys.remove(vk)
                    except InputBlocked as e:
                        refused = e
        if refused:
            raise refused

    @contextmanager
    def _holding(self, keys: list[int], button: str = ""):
        """Keys, and then a mouse button, are down for a while. They go down together or not at all: a stop lets go under the same
        lock, so it comes before all of them or after. It does not wait for the end, unless the caller keeps the lock until then."""
        try:
            with self._lock:
                self._unless_stopped()
                self._put_down(keys, button)
            yield
        finally:
            self._let_go(keys, button)

    # -- mouse -----------------------------------------------------------
    def _jump_raw(self, x: float, y: float) -> None:
        vx, vy, vw, vh = virtual_screen()
        nx, ny = normalize_absolute(x, y, vx, vy, vw, vh)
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
                time.sleep(0.015)  # hover settle before mouse down so target highlights register
                self._clicks(button, count, keys)

            self._vpos = (tx, ty)
            self._on_cursor(tx, ty, "click")
            self._atomic_at(tx, ty, do_click)
            return

        if x is not None and y is not None:
            self.move(x, y)
            time.sleep(0.015)
        self.check()
        tx, ty = (x, y) if x is not None and y is not None else cursor()
        self._on_cursor(tx, ty, "click")
        self._clicks(button, count, parse_combo(mods) if mods else [])

    def _clicks(self, button: str, count: int, keys: list[int]) -> None:
        with self._lock, self._holding(keys):  # a stop waits for the end, which is near
            for i in range(count):
                if i:
                    time.sleep(0.04)
                    if count > WHOLE_CLICKS:
                        self.check()
                self._put_down([], button)
                time.sleep(0.012)
                self._let_go([], button)

    def tap(self, x: int, y: int, hold: float = 0.008) -> None:
        """A click without the glide, for games."""
        self.check()
        self._vpos = (x, y)
        self._on_cursor(x, y, "click")

        def do_tap() -> None:
            with self._holding([], "left"):
                time.sleep(hold)
        if self._coexist():
            self._atomic_at(x, y, do_tap)
            return
        self._jump(x, y)
        do_tap()

    def drag(self, points: list[tuple[int, int]], button: str = "left", duration: float = 0.35, mods: str = "") -> None:
        if len(points) < 2:
            raise ValueError("a drag needs at least two points")
        keys = parse_combo(mods) if mods else []
        coexist = self._coexist()
        ux, uy = cursor() if coexist else (0, 0)
        self.move(*points[0], _state="drag" if coexist else "move")
        try:
            if coexist:
                self._jump_raw(*points[0])
            with self._holding(keys, button):  # without the lock meanwhile: a drag is long, and a stop does not wait for it
                time.sleep(0.05)
                per = max(0.06, duration / (len(points) - 1))
                for p in points[1:]:
                    self.move(*p, duration=per, _state="drag", _physical=True)
                time.sleep(0.05)
        finally:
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

        def do_scroll() -> None:
            with self._lock, self._holding(keys):  # a stop waits for one notch: the next check ends it
                for i in range(max(1, int(round(abs(notches))))):
                    if i:
                        self.check()
                    delta = 120 * sign if horizontal else -120 * sign
                    _send(_mouse(HWHEEL if horizontal else WHEEL, data=delta))
                    time.sleep(0.006)
        if x is not None and y is not None:
            self.move(x, y, 0.03)
            if self._coexist():
                self._atomic_at(x, y, do_scroll)
                return
        self.check()
        do_scroll()

    # -- keyboard --------------------------------------------------------
    def wait_modifiers_clear(self, timeout: float = 0.35) -> None:
        """Wait briefly until the user is not physically holding a modifier key."""
        end = time.monotonic() + timeout
        held_set = set(self._held_keys)
        while time.monotonic() < end:
            self.check()
            if not any(vk not in held_set and key_down(vk) for vk in MODIFIER_VKS):
                return
            time.sleep(0.01)

    def hold_key(self, combo: str) -> None:
        self.check()
        keys = parse_combo(combo)
        with self._lock:
            self._unless_stopped()
            keys = [vk for vk in keys if vk not in self._held_keys]
            try:
                self._put_down(keys)
            except InputBlocked:
                self._let_go(keys)
                raise

    def release_key(self, combo: str) -> None:
        if combo.strip().lower() == "all":
            self.release_all()
            return
        keys = parse_combo(combo)
        with self._lock:
            for vk in reversed(keys):
                _send(_key(vk, True))
                if vk in self._held_keys:
                    self._held_keys.remove(vk)

    def hold_mouse(self, button: str = "left", x: int | None = None, y: int | None = None) -> None:
        self.check()
        down, _ = BUTTONS[button]
        if x is not None and y is not None:
            self.move(x, y, _physical=not self._coexist())
            if self._coexist():
                self._jump_raw(x, y)
        with self._lock:
            self._unless_stopped()
            _send(_mouse(down))
            if button not in self._held_buttons:
                self._held_buttons.append(button)

    def release_mouse(self, button: str = "left") -> None:
        _, up = BUTTONS[button]
        with self._lock:
            _send(_mouse(up))
            if button in self._held_buttons:
                self._held_buttons.remove(button)

    def press(self, combo: str, times: int = 1) -> None:
        keys = parse_combo(combo)
        for i in range(max(1, times)):
            self.check()
            if 0x1B in keys:
                self.last_injected_esc = time.monotonic()
            if keys == [0x5B] or keys == [0x5C]:
                self.last_start_key_at = time.monotonic()
            with self._holding(keys):
                time.sleep(0.012)
            if i + 1 < times:
                time.sleep(0.02)

    def type(self, text: str, pace: float = TYPE_GAP_S) -> None:
        """Type Unicode text independent of layout/IME, sending surrogate pairs together."""
        before = self._user_event_count() if self._user_event_count else None
        for ch in text.replace("\r\n", "\n"):
            self.check()
            if self._user_event_count and before is not None and self._user_event_count() != before:
                raise Takeover()
            if ch == "\n":
                self.press("enter")
            elif ch == "\t":
                self.press("tab")
            else:
                raw = ch.encode("utf-16-le")
                items = []
                for i in range(0, len(raw), 2):
                    unit = int.from_bytes(raw[i:i + 2], "little")
                    items.extend((_unicode(unit, False), _unicode(unit, True)))
                with self._lock:
                    self._unless_stopped()
                    _send(*items)
            if self._user_event_count:
                before = self._user_event_count()
            time.sleep(pace)

    # -- background PostMessage helpers (cursor never moves) -------------
    @staticmethod
    def _target_pid(hwnd: int) -> int:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        return int(pid.value)

    @staticmethod
    def _same_process(target_hwnd: int, point_hwnd: int) -> bool:
        return bool(point_hwnd) and Hands._target_pid(target_hwnd) == Hands._target_pid(point_hwnd)

    def bg_click(self, hwnd: int, x: int, y: int, button: str = "left", count: int = 1) -> bool:
        """Post click messages directly to the child window under (x, y) without moving the cursor."""
        self.check()
        down_msg, up_msg, mk = _WM_MOUSE_BTNS[button]
        pt_hwnd = int(user32.WindowFromPoint(wintypes.POINT(int(x), int(y))) or 0)
        if not pt_hwnd or not self._same_process(hwnd, pt_hwnd):
            return False
        pt = wintypes.POINT(int(x), int(y))
        if not user32.ScreenToClient(wintypes.HWND(pt_hwnd), ctypes.byref(pt)):
            return False
        lparam = ((pt.y & 0xFFFF) << 16) | (pt.x & 0xFFFF)
        self._vpos = (int(x), int(y))
        self._on_cursor(int(x), int(y), "click")
        with self._lock:  # as in _clicks
            for i in range(max(1, count)):
                if i:
                    time.sleep(0.04)
                if i == 0 or count > WHOLE_CLICKS:
                    self._unless_stopped()
                user32.PostMessageW(wintypes.HWND(pt_hwnd), down_msg, mk, lparam)
                time.sleep(0.012)
                user32.PostMessageW(wintypes.HWND(pt_hwnd), up_msg, 0, lparam)
        return True

    def bg_scroll(self, hwnd: int, notches: float, x: int, y: int, horizontal: bool = False) -> bool:
        self.check()
        pt_hwnd = int(user32.WindowFromPoint(wintypes.POINT(int(x), int(y))) or 0)
        if not pt_hwnd or not self._same_process(hwnd, pt_hwnd):
            return False
        sign = 1 if notches > 0 else -1
        msg = _WM_MOUSEHWHEEL if horizontal else _WM_MOUSEWHEEL
        lparam = ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)
        for _ in range(max(1, int(round(abs(notches))))):
            self.check()
            delta = 120 * sign if horizontal else -120 * sign
            wparam = (delta & 0xFFFF) << 16
            user32.PostMessageW(wintypes.HWND(pt_hwnd), msg, wparam, lparam)
            time.sleep(0.006)
        return True

    def bg_press(self, hwnd: int, combo: str, times: int = 1) -> bool:
        keys = parse_combo(combo)
        if any(k in _MODS for k in keys) or len(keys) > 1:
            raise ValueError("shortcut chords with modifiers require coexist or drive mode")
        vk = keys[0]
        for i in range(max(1, times)):
            self.check()
            with self._lock:
                self._unless_stopped()
                user32.PostMessageW(wintypes.HWND(hwnd), _WM_KEYDOWN, vk, 0)
            time.sleep(0.012)
            user32.PostMessageW(wintypes.HWND(hwnd), _WM_KEYUP, vk, 1 << 31)
            if i + 1 < times:
                time.sleep(0.02)
        return True

    def bg_type(self, hwnd: int, text: str, pace: float = TYPE_GAP_S) -> bool:
        cls = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(wintypes.HWND(hwnd), cls, 128)
        if any(tok in cls.value.lower() for tok in ("edit", "richedit")):
            style = int(user32.GetWindowLongPtrW(wintypes.HWND(hwnd), _GWL_STYLE))
            if style & _ES_PASSWORD:
                raise ValueError("refused background typing into a password edit control")
        for ch in text.replace("\r\n", "\n"):
            self.check()
            with self._lock:
                self._unless_stopped()
                if ch == "\n":
                    user32.PostMessageW(wintypes.HWND(hwnd), _WM_KEYDOWN, 0x0D, 0)
                    user32.PostMessageW(wintypes.HWND(hwnd), _WM_KEYUP, 0x0D, 1 << 31)
                elif ch == "\t":
                    user32.PostMessageW(wintypes.HWND(hwnd), _WM_KEYDOWN, 0x09, 0)
                    user32.PostMessageW(wintypes.HWND(hwnd), _WM_KEYUP, 0x09, 1 << 31)
                else:
                    raw = ch.encode("utf-16-le")
                    for i in range(0, len(raw), 2):
                        unit = int.from_bytes(raw[i:i + 2], "little")
                        user32.PostMessageW(wintypes.HWND(hwnd), _WM_CHAR, unit, 0)
            time.sleep(pace)
        return True


def key_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)
