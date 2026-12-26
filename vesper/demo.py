"""Watch the user do something, then do it again: the same moves, clicks and keys, with the same timing.

A recording lives in memory; the last one and the named ones are also kept in data/demos, on this computer only.
Keys typed into a password field are never kept.
"""

from __future__ import annotations

import bisect
import json
import logging
import os
import re
import threading
import time
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from . import safety
from .win import windows
from .win.inputs import (ABS, BUTTONS, VESPER_TAG, EXTENDED, HWHEEL, INPUT, KEYBDINPUT, KEYUP, MOVE, SCANCODE, VDESK, WHEEL, Hands,
                         InputBlocked, Stopped, Takeover, _mouse, _send, cursor, quietly, user32, virtual_screen)
from .win.rawinput import Listener, cursor_hidden
from .win.windows import fold

log = logging.getLogger("vesper.demo")
MAX_S, MAX_EVENTS = 15 * 60, 150_000
STEP = 0.008  # pointer moves closer together than this are one move
XBUTTONS = {"x1": (0x0080, 0x0100, 1), "x2": (0x0080, 0x0100, 2)}
KEYS = {0x08: "backspace", 0x09: "tab", 0x0D: "enter", 0x1B: "esc", 0x20: "space", 0x21: "pageup", 0x22: "pagedown", 0x23: "end",
        0x24: "home", 0x25: "left", 0x26: "up", 0x27: "right", 0x28: "down", 0x2E: "delete", 0x5B: "win", 0x5C: "win",
        0x10: "shift", 0x11: "ctrl", 0x12: "alt", 0xA0: "shift", 0xA1: "shift", 0xA2: "ctrl", 0xA3: "ctrl", 0xA4: "alt", 0xA5: "alt",
        **{0x6F + i: f"f{i}" for i in range(1, 25)}}
MODIFIERS = {"shift", "ctrl", "alt", "win"}
SPEED = (0.25, 4.0)


class DemoError(RuntimeError):
    """In plain words, for the user."""


def key_name(vk: int) -> str:
    c = user32.MapVirtualKeyW(vk, 2) & 0xFFFF
    return KEYS.get(vk) or (chr(c).lower() if c > 32 else f"key{vk}")


@dataclass
class Demo:
    # [seconds, kind, a, b, x, y, window]: see rawinput.Listener. A "move" with a hidden pointer is a "look".
    events: list[list] = field(default_factory=list)
    windows: list[dict] = field(default_factory=list)  # exe, title, rect of the windows that were clicked or in front
    names: dict[str, str] = field(default_factory=dict)  # event number -> what was clicked
    name: str = ""
    made: float = 0.0
    secrets: bool = False  # something was typed into a password field and left out
    pictures: list = field(default_factory=list, repr=False)  # (seconds, picture); only in memory

    @property
    def seconds(self) -> float:
        return self.events[-1][0] if self.events else 0.0

    @property
    def steps(self) -> int:
        return sum(1 for e in self.events if e[1] == "down" or e[1] == "key" and not e[3] >> 16 & 1)

    def summary(self) -> str:
        apps = ", ".join(dict.fromkeys(w["exe"] for w in self.windows if w["exe"])) or "the desktop"
        return f"{self.seconds:.0f} seconds, {self.steps} clicks and keys, in {apps}"

    def lines(self, limit: int = 160) -> list[str]:
        """What was done, for the mind to read."""
        out: list[str] = []
        held: dict[int, float] = {}
        text, text_at, look, wheel = "", 0.0, 0.0, 0
        press: list | None = None

        def flush() -> None:
            nonlocal text, look, wheel
            if text:
                out.append(f"{text_at:.1f}s typed the keys {text!r}")
            if look > 60:
                out.append(f"{t:.1f}s looked around (mouse steering)")
            if wheel:
                out.append(f"{t:.1f}s scrolled {'up' if wheel > 0 else 'down'} {abs(wheel) / 120:.0f}")
            text, look, wheel = "", 0.0, 0

        for n, (t, kind, a, b, x, y, w) in enumerate(self.events):
            if kind == "look":
                look += abs(a) + abs(b)
            elif kind == "wheel":
                wheel += a
            elif kind == "down":
                flush()
                press = [t, a, x, y, self.names.get(str(n), ""), self.windows[w]["exe"] if 0 <= w < len(self.windows) else ""]
            elif kind == "up" and press and press[1] == a:
                far = abs(x - press[2]) + abs(y - press[3]) > 12
                what = f"dragged from {press[2]},{press[3]} to {x},{y}" if far else \
                    f"{'clicked' if a == 'left' else a + '-clicked'} at {x},{y}" + (f" on {press[4]!r}" if press[4] else "")
                out.append(f"{press[0]:.1f}s {what} in {press[5]}" + (f", held {t - press[0]:.1f}s" if t - press[0] > 0.6 else ""))
                press = None
            elif kind == "key":
                name, up = key_name(a), b >> 16 & 1
                if up:
                    since = held.pop(a, None)
                    if since is not None and t - since > 0.6 and name not in MODIFIERS:
                        flush()
                        out.append(f"{since:.1f}s held {name} for {t - since:.1f}s")
                    continue
                if a in held:
                    continue  # the keyboard repeating a held key
                held[a] = t
                mods = [m for m in dict.fromkeys(key_name(k) for k in held) if m in MODIFIERS and m != name]
                if name in MODIFIERS:
                    continue
                if [m for m in mods if m != "shift"] or len(name) > 1 and name != "space":
                    flush()
                    out.append(f"{t:.1f}s pressed {'+'.join(mods + [name])}")
                else:
                    text_at = text_at if text else t
                    text += " " if name == "space" else name.upper() if mods else name
        if self.events:
            t = self.seconds
            flush()
        return out[:limit] + ([f"... {len(out) - limit} more"] if len(out) > limit else [])

    def risks(self, times: int) -> list[str]:
        """What the user must agree to before this is repeated by itself."""
        found = []
        for name in dict.fromkeys(self.names.values()):
            always, sent = safety.click_risk(name, "delete send"), safety.click_risk(name, "")
            if always or times != 1 and sent:
                found.append(always or sent)
        return found


class Recorder:
    def __init__(self, eyes, mic_key: Callable[[], int], on_full: Callable[[], None] = lambda: None) -> None:
        self.eyes, self.mic_key, self.on_full = eyes, mic_key, on_full
        self.on = self.full = False
        self.t0 = 0.0

    def start(self) -> None:
        self.raw: list[list] = []
        self.wins: list[dict] = []
        self._ids: dict[int, int] = {}  # window handle -> index in wins
        self.fronts: list[tuple[float, int]] = []
        self.passwords: list[tuple[float, bool]] = []
        self.hover: tuple[int, int, str] = (0, 0, "")
        self.names: dict[int, str] = {}
        self.pictures: list = []
        self._clicks: list[tuple[int, int, int]] = []
        self._last_move = 0.0
        self.t0 = time.perf_counter()
        self.on, self.full = True, False
        self.listener = Listener(self._event)
        try:
            self.listener.start()
        except OSError as e:
            self.on = False
            raise DemoError(str(e)) from None
        threading.Thread(target=self._notice, daemon=True, name="demo-notice").start()

    def _window(self, hwnd: int) -> int:
        """Its index in `wins`; -1 for Vesper's own windows."""
        if not hwnd:
            return -1
        if hwnd not in self._ids:
            w = windows.describe(hwnd)
            if w.pid == os.getpid():
                self._ids[hwnd] = -1
            else:
                self._ids[hwnd] = len(self.wins)
                self.wins.append({"hwnd": w.hwnd, "exe": w.exe, "title": w.title[:120], "rect": list(w.rect)})
        n = self._ids[hwnd]
        if n >= 0:  # it may have moved since; a click needs where it is now
            rect = list(windows.describe(hwnd).rect)
            if rect != self.wins[n]["rect"]:
                self._ids[hwnd] = len(self.wins)
                self.wins.append({**self.wins[n], "rect": rect})
        return self._ids[hwnd]

    def _event(self, now: float, kind: str, a, b: int, x: int, y: int) -> None:
        if not self.on or self.full:
            return
        t = now - self.t0
        win = -2  # filled in later with the window that was in front
        if kind == "move":
            if cursor_hidden():
                kind = "look"
                if self.raw and self.raw[-1][1] == "look" and t - self._last_move < STEP:
                    self.raw[-1][2] += a
                    self.raw[-1][3] += b
                    return
            else:
                a = b = 0
                if self.raw and self.raw[-1][1] == "move" and t - self._last_move < STEP:
                    self.raw[-1][4:6] = [x, y]
                    return
            self._last_move = t
        elif kind == "down":
            win = self._window(windows.at(x, y))
            self._clicks.append((len(self.raw), x, y))
        self.raw.append([round(t, 4), kind, a, b, x, y, win])
        if t > MAX_S or len(self.raw) > MAX_EVENTS:
            self.full = True  # what is there is kept
            threading.Thread(target=self.on_full, daemon=True).start()

    def _password(self) -> None:
        t = time.perf_counter() - self.t0
        secret = self.eyes.uia.focused_password(0.15)
        self.passwords.append((t, self.passwords[-1][1] if secret is None and self.passwords else bool(secret)))

    def _notice(self) -> None:
        """Beside the events: which window is in front, whether a password is being typed, what gets clicked."""
        shot = -9.0
        while self.on:
            t = time.perf_counter() - self.t0
            self.fronts.append((t, self._window(user32.GetForegroundWindow() or 0)))
            self._password()
            clicks, self._clicks = self._clicks, []
            hidden = cursor_hidden()
            for n, x, y in clicks:
                near = abs(x - self.hover[0]) + abs(y - self.hover[1]) < 8
                name = self.hover[2] if near and self.hover[2] else "" if hidden else self.eyes.uia.name_at(x, y)
                if name:
                    self.names[n] = name
            if (clicks and t - shot > 1.0 or shot < 0) and len(self.pictures) < 10:
                shot = t
                self._password()  # a picture takes a moment, and typing may start meanwhile
                try:
                    img = self.eyes.look(False).image
                    img.thumbnail((1000, 1000))
                    self.pictures.append((t, img))
                except Exception as e:  # noqa: BLE001 - a picture is only a help
                    log.info("no picture: %s", e)
                self._password()
            if not hidden:
                x, y = cursor()
                if (x, y) != self.hover[:2]:
                    self.hover = (x, y, self.eyes.uia.name_at(x, y))
            time.sleep(0.08)

    def stop(self) -> Demo:
        self.on = False
        self.listener.stop()
        d = clean(self.raw, self.fronts, self.passwords, self.names, self.mic_key())
        d.windows, d.pictures, d.made = self.wins, self.pictures, time.time()
        return d


def clean(raw: list[list], fronts=(), passwords=(), names=None, mic_key: int = 0xA3) -> Demo:
    """Leave out what was meant for Vesper or is nobody's business, and the waiting before and after."""
    drop: set[int] = set()
    front_t, secret_t = [t for t, _ in fronts], [t for t, _ in passwords]
    ctrl = {0xA3: (0x11, 2), 0xA5: (0x12, 2), 0xA1: (0x10, 0)}.get(mic_key)  # raw input reports Right Ctrl as Ctrl with a flag

    def is_mic(e: list) -> bool:
        return e[2] == mic_key or ctrl is not None and e[2] == ctrl[0] and (
            bool(e[3] >> 16 & 2) if ctrl[1] else e[3] & 0xFFFF == 0x36)

    secrets = False
    down: dict[object, int] = {}
    escapes: list[int] = []
    for n, e in enumerate(raw):
        t, kind = e[0], e[1]
        if e[6] == -2:
            i = bisect.bisect_right(front_t, t) - 1
            e[6] = fronts[max(0, i)][1] if fronts else -1
        elif e[6] == -1 and kind == "down":
            drop.add(n)  # a click on Vesper herself
        if kind == "key":
            up = e[3] >> 16 & 1
            if not up:
                i = bisect.bisect_right(secret_t, t)
                if any(on for _, on in passwords[max(0, i - 1):i + 1]):
                    drop.add(n)
                    secrets = True
                    continue
                if e[2] == 0x1B and ("key", 0x1B, _place(e[3])) not in down:
                    escapes.append(n)
                down.setdefault(("key", e[2], _place(e[3])), n)
            else:
                first = down.pop(("key", e[2], _place(e[3])), None)
                if first is None:
                    drop.add(n)
                elif is_mic(e) and all(raw[k][1] != "key" or raw[k][2] == e[2] for k in range(first, n)):
                    drop.update(k for k in range(first, n + 1) if raw[k][1] == "key")
        elif kind == "down":
            down[("button", e[2])] = n
        elif kind == "up":
            first = down.pop(("button", e[2]), None)
            if first is None or first in drop:
                drop.add(n)
    if len(escapes) > 1 and raw[escapes[-1]][0] - raw[escapes[-2]][0] < 0.65 and raw[-1][0] - raw[escapes[-1]][0] < 1.5:
        drop.update(k for k in range(escapes[-2], len(raw)) if raw[k][1] == "key" and raw[k][2] == 0x1B)  # that meant "done"
    drop.update(n for (what, *_), n in down.items() if what == "key" and is_mic(raw[n]))
    keep = [n for n in range(len(raw)) if n not in drop]
    while keep and raw[keep[-1]][1] == "move":
        keep.pop()  # on the way to nowhere, after the last thing done
    first = next((i for i, n in enumerate(keep) if raw[n][1] not in ("move", "look")), 0)
    while first and raw[keep[first]][0] - raw[keep[first - 1]][0] < 1.2:
        first -= 1  # keep the movement that leads to the first click
    keep = keep[first:]
    start = raw[keep[0]][0] - 0.05 if keep else 0
    return Demo([[round(raw[n][0] - start, 4), *raw[n][1:]] for n in keep], secrets=secrets,
                names={str(i): names[n] for i, n in enumerate(keep) if n in (names or {})})


# -- doing it again ------------------------------------------------------
def _place(code: int) -> int:
    """Where the key is, whether it goes down or up. Both Shifts have the same number, and so have both Ctrl and both Alt."""
    return code & ~(1 << 16)


def _key(vk: int, code: int, up: bool) -> INPUT:
    scan, flags = code & 0xFFFF, code >> 16
    i = INPUT(type=1)
    if scan:  # games read the key's position, not its letter
        i.ki = KEYBDINPUT(0, scan, SCANCODE | (EXTENDED if flags & 2 else 0) | (KEYUP if up else 0), 0, VESPER_TAG)
    else:
        i.ki = KEYBDINPUT(vk, 0, KEYUP if up else 0, 0, VESPER_TAG)
    return i


def _button(name: str, up: bool) -> INPUT:
    if name in XBUTTONS:
        return _mouse(XBUTTONS[name][up], data=XBUTTONS[name][2])
    return _mouse(BUTTONS[name][up])


class Guard:
    """For work that runs by itself: the user's own hand on the mouse or keyboard ends it (unless coexisting)."""

    def __init__(self, hands: Hands, front: Callable[[], object], mic_key: Callable[[], int],
                 coexist: Callable[[], bool] = lambda: False, stopped: Callable[[], bool] = lambda: False) -> None:
        self.hands, self.front, self.mic_key, self.coexist = hands, front, mic_key, coexist
        self.stopped = stopped  # the user said stop while this was being prepared
        self.moved: list[tuple[float, int]] = []
        self.taken = False

    def _user(self, now: float, kind: str, a, b: int, _x: int, _y: int) -> None:
        if kind in ("move", "wheel", "hwheel") and self.coexist():
            return
        if kind == "move":
            self.moved = [m for m in self.moved if now - m[0] < 0.4] + [(now, abs(a) + abs(b))]
            if sum(m[1] for m in self.moved) > 60:
                self.taken = True
        elif kind != "key" or not b >> 16 & 1 and a not in (0x1B, 0x11, self.mic_key()):
            self.taken = True

    def _check(self) -> None:
        self.hands.check()
        if self.taken:
            raise Takeover()

    def _until(self, when: float) -> None:
        while True:
            self._check()
            left = when - time.perf_counter()
            if left <= 0:
                return
            time.sleep(min(left, 0.02) if left > 0.0015 else 0)

    @contextmanager
    def watching(self):
        self.hands.begin()
        if self.stopped():  # begin() has just made the hands forget it
            raise Stopped
        self.taken, self.moved = False, []
        listener = Listener(self._user)
        listener.start()
        try:
            yield
        finally:
            listener.stop()


class Player(Guard):
    """Repeats a recording. Blocking."""

    speed = 1.0  # may change while it plays

    def _find(self, w: dict) -> windows.Win | None:
        """The same window as in the recording, or one just like it."""
        if w.get("hwnd") and user32.IsWindow(w["hwnd"]):
            now = windows.describe(w["hwnd"])
            if now.exe == w["exe"]:
                return now
        same = [x for x in windows.list_windows() if x.exe == w["exe"]]
        return next((x for x in same if x.title == w["title"]), same[0] if same else None)

    def _shift(self, w: dict, x: int, y: int) -> tuple[int, int]:
        """How far the window has moved since the recording. Waits for it when it is not there yet."""
        end = time.perf_counter() + 4
        while True:
            hwnd = windows.at(x, y)
            under = windows.describe(hwnd) if hwnd else None
            if under and under.exe == w["exe"] and _size(under.rect) == _size(w["rect"]):
                dx, dy = under.rect[0] - w["rect"][0], under.rect[1] - w["rect"][1]
                if not (dx or dy) or windows.at(x + dx, y + dy) == hwnd:
                    return dx, dy
            now = self._find(w)
            if now and not now.minimized and _size(now.rect) == _size(w["rect"]):
                dx, dy = now.rect[0] - w["rect"][0], now.rect[1] - w["rect"][1]
                if windows.at(x + dx, y + dy) == now.hwnd or windows.focus(now.hwnd):
                    return dx, dy
            if under and under.exe == w["exe"] and not w["exe"].lower() in ("explorer.exe",):
                return 0, 0  # a menu or dialog of the same app
            if time.perf_counter() > end:
                raise DemoError(f"{w['title'] or w['exe']} is not where it was" + (
                    f"; {under.title or under.exe} is there now" if under else ""))
            self._until(time.perf_counter() + 0.1)

    def play(self, demo: Demo, times: int = 1, speed: float = 1.0, on_round: Callable[[int], None] = lambda n: None,
             more: Callable[[], bool] = lambda: True) -> int:
        """Returns how many rounds were finished. times=0 goes on until stopped, or until more() says no."""
        if not demo.events:
            raise DemoError("there is nothing in that recording")
        self.set_speed(speed or 1.0)
        done = 0
        with self.watching(), closing(self):
            first = next((demo.windows[e[6]] for e in demo.events if 0 <= e[6] < len(demo.windows)), None)
            if first and first["exe"].lower() != "explorer.exe" and (w := self._find(first)):
                windows.focus(w.hwnd)
            while True:
                on_round(done + 1)
                self._round(demo)
                done += 1
                if times and done >= times or not times and not more():
                    return done
                self._until(time.perf_counter() + 0.35 / self.speed)

    def set_speed(self, speed: float) -> None:
        self.speed = min(SPEED[1], max(SPEED[0], speed))

    def faster(self, by: int) -> bool:
        """by > 0: faster. Returns whether there was room for it."""
        before = self.speed
        self.set_speed(self.speed * 1.6 ** by)
        return self.speed != before

    def close(self) -> None:
        self.release()

    def release(self) -> None:
        """Mouse buttons first, then keys, the last one down first: a drag with Ctrl has to end while Ctrl is still down."""
        held, self.held = getattr(self, "held", {}), {}
        ups = list(reversed(held.values()))
        for up in (*(i for i in ups if i.type == 0), *quietly(k[0] for k in held if isinstance(k, tuple)), *(i for i in ups if i.type == 1)):
            try:
                _send(up)
            except InputBlocked:
                pass

    def _down(self, what: object, down: INPUT, up: INPUT) -> None:
        self._check()  # the window was looked at since the last time
        self.held[what] = up
        _send(down)

    def _round(self, demo: Demo) -> None:
        self.held: dict[object, INPUT] = {}
        shift, checked = (0, 0), 0.0
        vx, vy, vw, vh = virtual_screen()
        start, speed, passed = time.perf_counter(), self.speed, 0.0
        for t, kind, a, b, x, y, w in demo.events:
            if speed != self.speed:  # changed on the way: what has been done stays done
                start += passed / speed - passed / self.speed
                speed = self.speed
            when, passed = start + t / speed, t
            self._until(when)
            if time.perf_counter() - checked > 0.5:
                self.front()  # never into a game with anti-cheat or an administrator window
                checked = time.perf_counter()
            if kind == "look":
                _send(_mouse(MOVE, a, b))
                continue
            if kind == "key":
                key = a, _place(b)
                if b >> 16 & 1:
                    if key in self.held:
                        _send(self.held.pop(key))
                else:
                    if a == 0x1B:
                        self.hands.last_injected_esc = time.monotonic()
                    self._down(key, _key(a, b, False), _key(a, b, True))
                continue
            if kind == "down" and 0 <= w < len(demo.windows):
                before = time.perf_counter()
                shift = self._shift(demo.windows[w], x, y)
                self.front()
                start += max(0.0, time.perf_counter() - before - 0.03)  # it had to wait: the rest waits too
            nx, ny = x + shift[0], y + shift[1]
            if not (vx <= nx < vx + vw and vy <= ny < vy + vh):
                raise DemoError("that spot is off the screen now")
            if kind != "up" or not cursor_hidden():
                _send(_mouse(MOVE | ABS | VDESK, round((nx - vx) * 65535 / max(1, vw - 1)), round((ny - vy) * 65535 / max(1, vh - 1))))
            if kind == "down":
                self._down("b" + a, _button(a, False), _button(a, True))
            elif kind == "up" and "b" + a in self.held:
                _send(self.held.pop("b" + a))
            elif kind in ("wheel", "hwheel"):
                _send(_mouse(WHEEL if kind == "wheel" else HWHEEL, data=a))
        self.release()


def _size(r) -> tuple[int, int]:
    return round((r[2] - r[0]) / 8), round((r[3] - r[1]) / 8)


# -- keeping -------------------------------------------------------------
class Shelf:
    """The last recording and the named ones."""

    LAST = "_last"

    def __init__(self, folder: Path) -> None:
        self.folder = folder / "demos"
        self.last: Demo | None = None
        try:
            self.last = self._read(self.folder / f"{self.LAST}.json")
        except (OSError, ValueError, TypeError):
            pass

    def _read(self, path: Path) -> Demo:
        return Demo(**json.loads(path.read_text(encoding="utf-8")))

    def _write(self, demo: Demo, stem: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        got = {k: v for k, v in asdict(Demo(**{**demo.__dict__, "pictures": []})).items() if k != "pictures"}
        (self.folder / f"{stem}.json").write_text(json.dumps(got, ensure_ascii=False), encoding="utf-8")

    @staticmethod
    def _stem(name: str) -> str:
        return re.sub(r"[^a-z0-9]+", "-", fold(name)).strip("-")[:60]

    def keep(self, demo: Demo) -> None:
        self.last = demo
        self._write(demo, self.LAST)

    def save(self, name: str) -> str:
        if not self.last:
            raise DemoError("there is no recording to save yet")
        stem = self._stem(name)
        if not stem:
            raise DemoError("that name has no letters in it")
        self.last.name = name.strip()
        self._write(self.last, stem)
        return self.last.name

    def names(self) -> list[str]:
        out = []
        for p in sorted(self.folder.glob("*.json")) if self.folder.exists() else []:
            if p.stem != self.LAST:
                try:
                    out.append(json.loads(p.read_text(encoding="utf-8"))["name"])
                except (OSError, ValueError, KeyError):
                    log.warning("unreadable recording %s", p.name)
        return out

    def _path(self, name: str) -> Path | None:
        import difflib

        stems = {p.stem: p for p in self.folder.glob("*.json") if p.stem != self.LAST} if self.folder.exists() else {}
        near = difflib.get_close_matches(self._stem(name), list(stems), 1, 0.6)
        return stems[near[0]] if near else None

    def get(self, name: str = "") -> Demo:
        if not name or self.last and self._stem(name) == self._stem(self.last.name or "?"):
            if not self.last:
                raise DemoError("nothing has been recorded yet")
            return self.last
        path = self._path(name)
        if not path:
            raise DemoError(f"there is no recording called {name!r}; saved: {', '.join(self.names()) or 'none'}")
        return self._read(path)

    def delete(self, name: str) -> str:
        path = self._path(name)
        if not path:
            raise DemoError(f"there is no recording called {name!r}")
        kept = self._read(path).name
        path.unlink()
        return kept
