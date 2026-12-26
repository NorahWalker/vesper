"""Vesper's eyes: every screen, plus the controls and the words in the window in front."""

from __future__ import annotations

import concurrent.futures
import io
import logging
import threading
import time
from dataclasses import dataclass, field

import mss
import numpy as np
from PIL import Image, ImageChops, ImageDraw
from rapidfuzz import fuzz

from . import windows
from .reading import Reader

MAX_EDGE = 1568  # the longest screenshot edge sent to the model. A picture costs it 0.6 s, large or small
OTHER_EDGE = 1280  # the same for a screen that is not the one in use
log = logging.getLogger("vesper.screen")
PRIVATE_APPS = {
    "1password.exe", "bitwarden.exe", "keepassxc.exe", "keepass.exe", "dashlane.exe", "lastpass.exe",
    "protonpass.exe", "credentialuibroker.exe",
}

# UI Automation control types worth offering as targets.
CONTROL_TYPES = {
    50000: "button", 50002: "checkbox", 50003: "combobox", 50004: "field", 50005: "link", 50007: "listitem",
    50011: "menuitem", 50013: "radio", 50015: "slider", 50016: "spinner", 50019: "tab", 50024: "treeitem",
    50029: "dataitem", 50030: "document", 50031: "splitbutton", 50035: "headeritem",
}
_NAME, _RECT, _TYPE, _OFFSCREEN, _ENABLED, _PASSWORD, _FOCUS = 30005, 30001, 30003, 30022, 30010, 30019, 30008


@dataclass
class Element:
    id: int
    kind: str
    name: str
    rect: tuple[int, int, int, int]  # physical left, top, right, bottom
    enabled: bool = True
    password: bool = False
    focused: bool = False

    @property
    def center(self) -> tuple[int, int]:
        x0, y0, x1, y1 = self.rect
        return (x0 + x1) // 2, (y0 + y1) // 2


@dataclass
class View:
    """One look at a screen. Model coordinates are pixels of `image`."""

    image: Image.Image
    origin: tuple[int, int]
    scale: float  # physical pixels per image pixel
    window: windows.Win | None
    elements: list[Element] = field(default_factory=list)
    at: float = field(default_factory=time.monotonic)
    screen: int = 1
    full: Image.Image | None = None  # every pixel of it, to cut pieces from
    others: list["View"] = field(default_factory=list)  # the other screens
    words: concurrent.futures.Future | None = None  # what is written on it, still being read

    def on(self, screen: int | None) -> "View":
        """The look at another screen."""
        for v in (self, *self.others):
            if screen is None or v.screen == screen:
                return v
        raise ValueError(f"there is no screen {screen}")

    def holding(self, x: int, y: int) -> "View | None":
        """The screen that a physical point is on."""
        for v in (self, *self.others):
            w, h = v.image.width * v.scale, v.image.height * v.scale
            if v.origin[0] <= x < v.origin[0] + w and v.origin[1] <= y < v.origin[1] + h:
                return v
        return None

    def add_words(self, timeout: float) -> None:
        """Add what is written on the screen, where no control already says it."""
        job, self.words = self.words, None
        if job is None:
            return
        try:
            found = job.result(timeout)
        except concurrent.futures.TimeoutError:
            self.words = job  # perhaps next time
            return
        except Exception as e:  # noqa: BLE001 - a help, not a need
            log.warning("reading the screen: %s", e)
            return
        named = [e for e in self.elements if e.name and e.kind != "document"]
        n = 500 * (self.screen - 1) + len(self.elements)
        for text, (x0, y0, x1, y1) in found:
            r = (self.origin[0] + x0, self.origin[1] + y0, self.origin[0] + x1, self.origin[1] + y1)
            cx, cy = (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
            if not any(e.rect[0] <= cx < e.rect[2] and e.rect[1] <= cy < e.rect[3] and _says(e.name, text) for e in named):
                n += 1
                self.elements.append(Element(n, "text", text, r))

    def to_screen(self, x: float, y: float) -> tuple[int, int]:
        w, h = self.image.size
        if not (0 <= x <= w and 0 <= y <= h):
            raise ValueError(f"({x:.0f},{y:.0f}) is outside the {w}x{h} screenshot")
        return int(self.origin[0] + x * self.scale), int(self.origin[1] + y * self.scale)

    def from_screen(self, x: int, y: int) -> tuple[int, int]:
        return int((x - self.origin[0]) / self.scale), int((y - self.origin[1]) / self.scale)

    def jpeg(self, quality: int = 72) -> bytes:
        return to_jpeg(self.image, quality)

    def named(self, name: str) -> Element | None:
        """The one thing in the front window that this name can only mean."""
        from ..places import best

        r = self.window.rect if self.window else None
        can = [e for e in self.elements if e.name and e.enabled and e.kind != "document" and
               (e.kind != "text" or r and r[0] <= e.center[0] < r[2] and r[1] <= e.center[1] < r[3])]
        can = [e for e in can if len(name) >= (0.75 if e.kind == "text" else 0.5) * len(e.name)]
        i, _ = best(name, [e.name for e in can], 91)
        return can[i] if i is not None else None

    def table(self, limit: int = 90, texts: int = 70) -> str:
        controls = [e for e in self.elements if e.kind != "text"]
        rows = []
        for e in controls[:limit] + [e for e in self.elements if e.kind == "text"][:texts]:
            x, y = self.from_screen(*e.center)
            flags = "".join(f" {n}" for n, on in (("disabled", not e.enabled), ("PASSWORD", e.password),
                                                  ("focused", e.focused)) if on)
            rows.append(f"#{e.id} {e.kind} {e.name[:60]!r} {x},{y}{flags}")
        if len(controls) > limit:
            rows.append(f"... {len(controls) - limit} more not listed")
        return "\n".join(rows)


def _says(name: str, text: str) -> bool:
    a, b = windows.fold(name), windows.fold(text)
    return b in a or fuzz.partial_ratio(a, b) >= 75


def to_jpeg(img: Image.Image, quality: int = 72) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


class _Uia:
    """UI Automation on its own COM thread, with a time limit per read."""

    def __init__(self) -> None:
        self._pool = concurrent.futures.ThreadPoolExecutor(1, "uia", initializer=self._init)
        self._busy: concurrent.futures.Future | None = None

    def _init(self) -> None:
        import sys

        sys.coinit_flags = 0  # importing comtypes joins this thread to COM; it must be multithreaded
        import comtypes
        import comtypes.client

        comtypes.CoInitializeEx(0)
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U

        self.U = U
        self.uia = comtypes.client.CreateObject("{ff48dba4-60ef-4201-aa87-54103eef594e}", interface=U.IUIAutomation)
        req = self.uia.CreateCacheRequest()
        for p in (_NAME, _RECT, _TYPE, _OFFSCREEN, _ENABLED, _PASSWORD, _FOCUS):
            req.AddProperty(p)
        req.AutomationElementMode = U.AutomationElementMode_None
        self.req = req
        cond = None
        for t in CONTROL_TYPES:
            c = self.uia.CreatePropertyCondition(_TYPE, t)
            cond = c if cond is None else self.uia.CreateOrCondition(cond, c)
        self.cond = self.uia.CreateAndCondition(cond, self.uia.CreatePropertyCondition(_OFFSCREEN, False))

    def _read(self, hwnd: int, bounds: tuple[int, int, int, int]) -> list[Element]:
        root = self.uia.ElementFromHandle(hwnd)
        found = root.FindAllBuildCache(self.U.TreeScope_Descendants, self.cond, self.req)
        out: list[Element] = []
        seen: set[tuple] = set()
        x0, y0, x1, y1 = bounds
        for i in range(min(found.Length, 1500)):
            e = found.GetElement(i)
            r = e.CachedBoundingRectangle
            rect = (max(r.left, x0), max(r.top, y0), min(r.right, x1), min(r.bottom, y1))
            if rect[2] - rect[0] < 4 or rect[3] - rect[1] < 4:
                continue
            name = " ".join((e.CachedName or "").split())
            kind = CONTROL_TYPES.get(e.CachedControlType, "item")
            password = bool(e.CachedIsPassword)
            if not name and kind not in ("field", "combobox"):
                continue
            key = (kind, name, rect)
            if key in seen:
                continue
            seen.add(key)
            out.append(Element(len(out) + 1, kind, "(password field)" if password else name, rect,
                               bool(e.CachedIsEnabled), password, bool(e.CachedHasKeyboardFocus)))
        return out

    def _focused_password(self) -> bool:
        e = self.uia.GetFocusedElement()
        return bool(e and e.CurrentIsPassword)

    def _at(self, x: int, y: int) -> Element | None:
        from ctypes import wintypes

        e = self.uia.ElementFromPoint(wintypes.POINT(x, y))
        if not e or e.CurrentIsPassword:
            return None
        r = e.CurrentBoundingRectangle
        return Element(0, CONTROL_TYPES.get(e.CurrentControlType, "item"), " ".join((e.CurrentName or "").split())[:80],
                       (r.left, r.top, r.right, r.bottom))

    def _text(self, hwnd: int) -> str:
        """The text of the largest document or editor in a window, when the app offers it."""
        U = self.U
        root = self.uia.ElementFromHandle(hwnd)
        kinds = self.uia.CreateOrCondition(self.uia.CreatePropertyCondition(_TYPE, 50030),
                                           self.uia.CreatePropertyCondition(_TYPE, 50004))
        found = root.FindAll(U.TreeScope_Descendants, kinds)
        best, size = None, 0
        for e in [root] + [found.GetElement(i) for i in range(min(found.Length, 60))]:
            r = e.CurrentBoundingRectangle
            area = max(0, r.right - r.left) * max(0, r.bottom - r.top)
            if area > size and not e.CurrentIsPassword and not e.CurrentIsOffscreen:
                p = e.GetCurrentPattern(10014)  # TextPattern
                text = p.QueryInterface(U.IUIAutomationTextPattern).DocumentRange.GetText(400_000) if p else ""
                if text:
                    best, size = text, area if e is not root else 0  # a part inside says more than the frame
        return best or ""

    def _run(self, fn, timeout: float, default):
        try:
            if self._busy and not self._busy.done():
                concurrent.futures.wait([self._busy], 0.25)
                if not self._busy.done():
                    return default  # the previous read is still stuck in a slow app
            self._busy = self._pool.submit(fn)
            return self._busy.result(timeout)
        except Exception:  # noqa: BLE001 - any COM failure means "no elements", never a crash
            return default

    def elements(self, hwnd: int, bounds, timeout: float) -> list[Element]:
        return self._run(lambda: self._read(hwnd, bounds), timeout, [])

    def text(self, hwnd: int, timeout: float = 5.0) -> str:
        return self._run(lambda: self._text(hwnd), timeout, "") or ""

    def at(self, x: int, y: int, timeout: float = 0.25) -> Element | None:
        """The control at a point, or None."""
        return self._run(lambda: self._at(x, y), timeout, None)

    def name_at(self, x: int, y: int, timeout: float = 0.25) -> str:
        e = self.at(x, y, timeout)
        return e.name if e else ""

    def focused_password(self, timeout: float = 0.4) -> bool | None:
        """True, False, or None when the app did not answer."""
        return self._run(self._focused_password, timeout, None)

    def invoke_at(self, hwnd: int, x: int, y: int, expected_name: str = "", timeout: float = 0.4) -> tuple[bool, str]:
        from . import uia_act

        return self._run(lambda: uia_act.invoke_at(self.uia, self.U, hwnd, x, y, expected_name), timeout, (False, ""))

    def focus_at(self, hwnd: int, x: int, y: int, timeout: float = 0.4) -> bool:
        from . import uia_act

        return bool(self._run(lambda: uia_act.focus_at(self.uia, hwnd, x, y), timeout, False))

    def set_value_at(self, hwnd: int, x: int, y: int, text: str, timeout: float = 0.5) -> bool:
        from . import uia_act

        return bool(self._run(lambda: uia_act.set_value_at(self.uia, self.U, hwnd, x, y, text), timeout, False))


class Eyes:
    def __init__(self, uia_timeout: float = 0.5) -> None:
        self.uia = _Uia()
        self.uia_timeout = uia_timeout
        self.reader = Reader()
        self._local = threading.local()
        self.last: View | None = None
        self.ring = None
        self._uia_cache: tuple[int, int, float, list[Element]] | None = None

    def attach_ring(self, ring) -> None:
        self.ring = ring

    def _grab(self, box: dict) -> Image.Image:
        if not hasattr(self._local, "sct"):
            self._local.sct = mss.mss()
        s = self._local.sct.grab(box)
        return Image.frombytes("RGB", s.size, s.bgra, "raw", "BGRX")

    def _monitor(self, win: windows.Win | None) -> dict:
        if not hasattr(self._local, "sct"):
            self._local.sct = mss.mss()
        mons = self._local.sct.monitors[1:]
        if win and not win.minimized:
            cx, cy = (win.rect[0] + win.rect[2]) // 2, (win.rect[1] + win.rect[3]) // 2
            for m in mons:
                if m["left"] <= cx < m["left"] + m["width"] and m["top"] <= cy < m["top"] + m["height"]:
                    return m
        return mons[0]

    def _mask(self, img: Image.Image, mon: dict) -> None:
        """Black out password managers before a picture leaves this computer."""
        for w in windows.list_windows():
            if w.exe.lower() in PRIVATE_APPS and not w.minimized:
                r = [w.rect[0] - mon["left"], w.rect[1] - mon["top"], w.rect[2] - mon["left"], w.rect[3] - mon["top"]]
                ImageDraw.Draw(img).rectangle(r, fill=(0, 0, 0))

    def _shoot(self, mon: dict, edge: int, win: windows.Win | None, read: bool) -> View:
        full = self._grab(mon)
        self._mask(full, mon)
        scale = max(1.0, max(full.size) / edge)
        img = full.resize((round(full.width / scale), round(full.height / scale)), Image.Resampling.BICUBIC, reducing_gap=2.0) \
            if scale > 1 else full
        view = View(img, (mon["left"], mon["top"]), scale, win, full=full, screen=self._local.sct.monitors[1:].index(mon) + 1)
        if read:
            view.words = self.reader.start(full)
        return view

    def look(self, with_elements: bool = True) -> View:
        """The screen with the window in front, and in `others` the rest of them."""
        win = windows.foreground()
        ring = getattr(self, "ring", None)
        rf = ring.latest(0.30, win.hwnd if win else 0) if ring is not None else None
        if rf is not None:
            mon = rf.mon
            view = View(rf.image, rf.origin, rf.scale, win, full=rf.full, screen=rf.screen)
            if with_elements:
                view.words = self.reader.start(rf.full)
        else:
            mon = self._monitor(win)
            view = self._shoot(mon, MAX_EDGE, win, with_elements)
        if with_elements:
            if not hasattr(self._local, "sct"):
                self._local.sct = mss.mss()
            view.others = [self._shoot(m, OTHER_EDGE, None, True) for m in self._local.sct.monitors[1:] if m is not mon and m != mon]
        if with_elements and win and win.exe.lower() not in PRIVATE_APPS:
            gen = ring.change_gen if ring is not None else -1
            cache = getattr(self, "_uia_cache", None)
            if cache and cache[0] == win.hwnd and cache[1] == gen and gen >= 0 and time.monotonic() - cache[2] < 1.5:
                view.elements = list(cache[3])
            else:
                m = (mon["left"], mon["top"], mon["left"] + mon["width"], mon["top"] + mon["height"])
                r = win.rect
                bounds = (max(m[0], r[0]), max(m[1], r[1]), min(m[2], r[2]), min(m[3], r[3]))
                view.elements = self.uia.elements(win.hwnd, bounds, self.uia_timeout)
                if gen >= 0:
                    self._uia_cache = (win.hwnd, gen, time.monotonic(), list(view.elements))
        view.add_words(0.45)
        self.last = view
        return view

    def piece(self, x: int, y: int, w: int, h: int) -> tuple[Image.Image, tuple[int, int]] | None:
        """What is around a physical point right now, and where in it the point is."""
        if not hasattr(self._local, "sct"):
            self._local.sct = mss.mss()
        for m in self._local.sct.monitors[1:]:
            if m["left"] <= x < m["left"] + m["width"] and m["top"] <= y < m["top"] + m["height"]:
                x0 = min(max(x - w // 2, m["left"]), m["left"] + m["width"] - w)
                y0 = min(max(y - h // 2, m["top"]), m["top"] + m["height"] - h)
                box = {"left": x0, "top": y0, "width": w, "height": h}
                img = self._grab(box)
                self._mask(img, box)
                return img, (x - x0, y - y0)
        return None

    def zoom(self, view: View, x: float, y: float, w: float, h: float) -> Image.Image:
        """A region of the latest view at full physical resolution, enlarged when small."""
        x0, y0 = view.to_screen(max(0, x), max(0, y))
        x1, y1 = view.to_screen(min(view.image.width, x + w), min(view.image.height, y + h))
        box = {"left": x0, "top": y0, "width": max(8, x1 - x0), "height": max(8, y1 - y0)}
        img = self._grab(box)
        self._mask(img, box)
        grow = min(4.0, 1100 / max(img.size))
        if grow > 1.2:
            img = img.resize((int(img.width * grow), int(img.height * grow)), Image.Resampling.LANCZOS)
        return img

    def text(self) -> str:
        """All the text of the document in front, scrolled out of view or not. Empty when the app does not offer it."""
        w = windows.foreground()
        return self.uia.text(w.hwnd) if w and w.exe.lower() not in PRIVATE_APPS else ""

    def window_picture(self, width: int = 1150) -> Image.Image:
        """The front window alone, for reading."""
        w = windows.foreground()
        mon = self._monitor(w)
        box = {k: mon[k] for k in ("left", "top", "width", "height")}
        if w:
            x0, y0 = max(w.rect[0], mon["left"]), max(w.rect[1], mon["top"])
            x1, y1 = min(w.rect[2], mon["left"] + mon["width"]), min(w.rect[3], mon["top"] + mon["height"])
            if x1 - x0 > 80 and y1 - y0 > 80:
                box = {"left": x0, "top": y0, "width": x1 - x0, "height": y1 - y0}
        img = self._grab(box)
        self._mask(img, box)
        if img.width > width:
            img = img.resize((width, round(img.height * width / img.width)), Image.Resampling.LANCZOS)
        return img

    def thumb(self, size: tuple[int, int] = (160, 90)) -> Image.Image:
        mon = self._monitor(windows.foreground())
        return self._grab(mon).convert("L").resize(size, Image.Resampling.BILINEAR)

    def still_there(self, view: View, rect: tuple[int, int, int, int]) -> bool:
        """The place still looks as it did in an earlier look, apart from its colours (a row that got selected)."""
        if view.full is None:
            return True
        cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
        x0, y0 = max(rect[0], cx - 110, view.origin[0]), max(rect[1], cy - 30, view.origin[1])
        x1, y1 = min(rect[2], cx + 110, view.origin[0] + view.full.width), min(rect[3], cy + 30, view.origin[1] + view.full.height)
        if x1 - x0 < 6 or y1 - y0 < 6:
            return True
        old = view.full.crop((x0 - view.origin[0], y0 - view.origin[1], x1 - view.origin[0], y1 - view.origin[1]))
        return same_shapes(old, self._grab({"left": x0, "top": y0, "width": x1 - x0, "height": y1 - y0}))

    def settle(self, check=lambda: None, timeout: float = 1.2, quiet: float = 0.12) -> None:
        """Wait until the screen stops changing, ignoring carets and pre-busy regions."""
        from .settle import adaptive_settle

        ring = getattr(self, "ring", None)
        busy = ring.busy_rects() if ring is not None else ()
        adaptive_settle(self.thumb, check=check, timeout=timeout, quiet=quiet, pre_busy_rects=busy)


def same_shapes(a: Image.Image, b: Image.Image) -> bool:
    x, y = (np.asarray(i.convert("L"), np.float32) for i in (a, b))
    x, y = x - x.mean(), y - y.mean()
    if x.std() < 3:
        return True  # nothing there to compare
    return abs(float((x * y).mean())) > 0.95 * float(x.std() * max(y.std(), 1.0))


def changed(a: Image.Image, b: Image.Image) -> float:
    """Fraction of pixels that clearly changed between two grey thumbnails."""
    hist = ImageChops.difference(a, b).histogram()
    return sum(hist[16:]) / (a.width * a.height)
