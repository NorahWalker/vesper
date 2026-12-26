"""The action language: one short line per step, parsed strictly, run fast.

    click #12 | click P1 | click 640 360 [s2] [right|middle] [x2] [ctrl+shift]
    move 640 360
    drag 100 200 500 200 [700 220 ...] [right] [alt] | drag #4 P2
    scroll down 5 [at 640 360 | at P1] [ctrl]
    type "text"          paste "long text"
    press ctrl+s [x3]
    open Premiere        open https://example.com      open D:\\folder
    focus part of a window title | focus #12
    press #12            type #12 "text"
    hold ctrl            release ctrl | release all
    wait 500             settle         done
    every 1 x30 press right          the same step again and again, one second apart
    ink t1 text 600 200 "Hello" red  words and drawings on the glass over the screen, see ink.py

#12 is a control or a text from the latest look, P1 a place the user pointed at, s2 the second screen.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import safety
from .ink import BadInk, Ink
from .win import windows
from .win.inputs import Hands, InputBlocked, Stopped, Takeover, parse_combo
from .win.pointer import Mark
from .win.screen import Element, Eyes, View, changed

MAX_STEPS = 40


class BadStep(ValueError):
    pass


class Declined(BadStep):
    """The user was asked and said no."""


@dataclass
class Step:
    verb: str
    line: str
    element: int | None = None
    points: list = field(default_factory=list)  # each (x, y), (x, y, screen), "#12" or "P1"
    text: str = ""
    count: int = 1
    button: str = "left"
    mods: str = ""
    amount: float = 0


_MOD = re.compile(r"(?:ctrl|shift|alt|win)(?:\+(?:ctrl|shift|alt|win))*", re.I)
_INT = re.compile(r"-?\d+(?:\.\d+)?")


def _quoted(rest: str, line: str) -> str:
    rest = rest.strip().replace("＠", "@")  # see prompt.no_mentions
    if rest.startswith('"'):
        try:
            text, end = json.JSONDecoder(strict=False).raw_decode(rest)
        except ValueError:
            # A Windows path such as "D:\new" is not valid JSON: take it literally.
            if len(rest) < 2 or not rest.endswith('"'):
                raise BadStep(f"unfinished quote: {line}") from None
            return rest[1:-1]
        if rest[end:].strip():
            raise BadStep(f"unexpected text after the quote: {line}")
        return text
    if not rest:
        raise BadStep(f"missing text: {line}")
    return rest


def _pointer_words(words: list[str], step: Step) -> list[str]:
    """Take button, xN and modifiers off the end."""
    left = []
    for w in words:
        lw = w.lower()
        if lw in ("left", "right", "middle"):
            step.button = lw
        elif re.fullmatch(r"x[1-9]\d?", lw):
            step.count = int(lw[1:])
        elif _MOD.fullmatch(lw):
            step.mods = lw
        else:
            left.append(w)
    return left


_SCREEN = re.compile(r"s([1-9])", re.I)
_REF = re.compile(r"#\d+|P\d+", re.I)
_EL_TEXT = re.compile(r"#(\d+)\s+(.+)")
SAME_LINE_LIMIT = 8
SAME_LINE_QUIET_S = 1.0
SAME_LINE_VERBS = frozenset({"click", "drag", "scroll", "open", "press_el"})
START_HOLD_S = 1.2
START_HOLD_POLL_S = 0.02


def _places(words: list[str], line: str) -> list:
    """X Y, X Y s2, #12 and P1, any number of them."""
    out, i = [], 0
    while i < len(words):
        w = words[i].strip(",")
        if _REF.fullmatch(w):
            out.append(w.upper())
            i += 1
        elif i + 1 < len(words) and _INT.fullmatch(w) and _INT.fullmatch(words[i + 1].strip(",")):
            p = (float(w), float(words[i + 1].strip(",")))
            i += 2
            if i < len(words) and (m := _SCREEN.fullmatch(words[i])):
                p, i = (*p, int(m[1])), i + 1
            out.append(p)
        else:
            raise BadStep(f"expected #id, P1 or X Y: {line}")
    return out


def parse(script: str) -> list[Step]:
    steps: list[Step] = []
    for raw in script.splitlines():
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        verb, _, rest = line.partition(" ")
        verb = verb.lower()
        s = Step(verb, line)
        words = rest.split()
        if verb in ("click", "double", "move"):
            if verb == "double":
                s.verb, s.count = "click", 2
            at = _places(_pointer_words(words, s), line)
            if len(at) > 1:
                raise BadStep(f"one place at a time: {line}")
            if at and isinstance(at[0], str) and at[0][0] == "#":
                s.element = int(at[0][1:])
            elif at:
                s.points = at
            elif s.verb == "move":
                raise BadStep(f"move needs a point: {line}")
        elif verb == "drag":
            s.points = _places(_pointer_words(words, s), line)
            if len(s.points) < 2:
                raise BadStep(f"drag needs X1 Y1 X2 Y2: {line}")
        elif verb == "scroll":
            m = re.fullmatch(r"(up|down|left|right)(?:\s+(\d+))?(?:\s+at\s+(.+?))?(?:\s+(" + _MOD.pattern + r"))?",
                             rest.strip(), re.I)
            if not m:
                raise BadStep(f"scroll up|down|left|right [N] [at X Y]: {line}")
            s.text, s.amount, s.mods = m[1].lower(), min(int(m[2] or 5), 60), m[4] or ""
            if m[3]:
                s.points = _places(m[3].split(), line)[:1]
        elif verb in ("type", "paste"):
            if verb == "type" and (em := _EL_TEXT.fullmatch(rest.strip())):
                s.verb, s.element, s.text = "type_el", int(em[1]), _quoted(em[2], line)
            else:
                s.text = _quoted(rest, line)
        elif verb == "press":
            if re.fullmatch(r"#\d+", rest.strip()):
                s.verb, s.element = "press_el", int(rest.strip()[1:])
            else:
                m = re.fullmatch(r"(.+?)(?:\s+x(\d{1,2}))?", rest.strip())
                if not m:
                    raise BadStep(f"press which key? {line}")
                s.text, s.count = m[1], int(m[2] or 1)
                try:
                    parse_combo(s.text)
                except ValueError as e:
                    raise BadStep(f"{e}: {line}") from None
        elif verb == "hold":
            w = rest.strip().lower()
            if not w:
                raise BadStep(f"hold what? {line}")
            if w == "mouse" or w.startswith("mouse "):
                btn = w.split()[1] if " " in w else "left"
                if btn not in ("left", "right", "middle"):
                    raise BadStep(f"unknown mouse button {btn!r}: {line}")
                s.button, s.text = btn, "mouse"
            else:
                try:
                    parse_combo(w)
                except ValueError as e:
                    raise BadStep(f"{e}: {line}") from None
                s.text = w
        elif verb == "release":
            w = rest.strip().lower()
            if not w:
                raise BadStep(f"release what? {line}")
            if w == "mouse" or w.startswith("mouse "):
                btn = w.split()[1] if " " in w else "left"
                if btn not in ("left", "right", "middle"):
                    raise BadStep(f"unknown mouse button {btn!r}: {line}")
                s.button, s.text = btn, "mouse"
            elif w == "all":
                s.text = "all"
            else:
                try:
                    parse_combo(w)
                except ValueError as e:
                    raise BadStep(f"{e}: {line}") from None
                s.text = w
        elif verb == "open":
            s.text = _quoted(rest, line)
        elif verb == "focus":
            if re.fullmatch(r"#\d+", rest.strip()):
                s.verb, s.element = "focus_el", int(rest.strip()[1:])
            else:
                s.text = _quoted(rest, line)
        elif verb == "wait":
            if not re.fullmatch(r"\d{1,5}", rest.strip()):
                raise BadStep(f"wait needs milliseconds: {line}")
            s.amount = min(int(rest), 10000)
        elif verb in ("settle", "done"):
            pass
        elif verb == "ink":
            if not rest.strip():
                raise BadStep(f"ink what? {line}")
            s.text = rest.strip()
        elif verb == "every":
            m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*s?\s+x(\d{1,4})\s*:?\s+(.+)", rest.strip())
            if not m:
                raise BadStep(f"every SECONDS xTIMES step: {line}")
            s.amount, s.count, s.text = max(0.05, float(m[1])), int(m[2]), m[3]
            inner = parse(m[3])[0]
            if inner.verb not in ("press", "click", "type", "scroll", "ink", "move"):
                raise BadStep(f"only press, click, move, type, scroll or ink can be repeated: {line}")
            if s.amount * s.count > 3600:
                raise BadStep(f"at most an hour: {line}")
            s.points = [inner]
        else:
            raise BadStep(f"unknown step {verb!r}: {line}")
        steps.append(s)
    if not steps:
        raise BadStep("no steps")
    if len(steps) > MAX_STEPS:
        raise BadStep(f"at most {MAX_STEPS} steps at once")
    return steps


@dataclass
class Report:
    done: list[str] = field(default_factory=list)
    problem: str = ""
    stopped: bool = False
    declined: bool = False

    def text(self) -> str:
        out = [f"{len(self.done)} step(s) done."]
        out += [d for d in self.done if "->" in d]
        if self.problem:
            out.append("STOPPED: " + self.problem)
        return "\n".join(out)


class Run:
    """Steps done one after another on the real desktop, as they come. After the first problem nothing more is done."""

    def __init__(self, actor: "Actor", said: str = "", view: View | None = None, stopped: Callable[[], bool] = lambda: False,
                 coord_space: str = "pixels") -> None:
        """`view`: the look that the ids and coordinates in the steps belong to."""
        self.a, self.said, self.view, self.stopped, self.report = actor, said, view, stopped, Report()
        self.coord_space = coord_space
        self.hit = ""  # the kind of control the last click went to
        self.moved_on = False  # the window changed on purpose, so old coordinates are stale
        self.guide = actor.settings().mode == "guide"
        self.last: Step | None = None
        self.begun = False
        self._same_line = ""
        self._same_count = 0
        self._same_since = 0.0
        self._start_fg: int | None = None

    @property
    def over(self) -> bool:
        return bool(self.report.problem)

    def _wait_start_menu(self, a: "Actor") -> None:
        """Wait briefly for Windows Start menu to open after a lone Win key before typing."""
        deadline = getattr(a.hands, "last_start_key_at", 0.0) + START_HOLD_S
        fg0 = self._start_fg
        while time.monotonic() < deadline:
            a.hands.check()
            if self.stopped():
                raise Stopped
            cur = windows.foreground()
            if fg0 and cur and cur.hwnd != fg0:
                return
            time.sleep(START_HOLD_POLL_S)

    def do(self, s: Step) -> bool:
        a, rep = self.a, self.report
        if self.over:
            return False
        try:
            if s.verb == "done":
                return True
            if self.guide and s.verb not in ("ink", "wait"):
                if s.verb in ("click", "press_el") and (s.element or s.points):
                    a.show_target(*(a._element(self.view, s.element).center if s.element else a._screen(self.view, s.points[0], self.coord_space)))
                    rep.problem = "guide mode is on: nothing was clicked, only the first target was pointed at. Explain the steps."
                return not self.over
            if not self.begun:
                self.begun = True
                a.hands.begin()
            elif self.last and self.last.verb == "press" and self.last.text.strip().lower() in ("win", "cmd", "super", "rwin") and s.verb in ("type", "paste", "press"):
                self._wait_start_menu(a)
            elif self.last and self.last.verb in ("click", "open", "focus", "press_el", "focus_el"):
                a.hands.pause(0.07)
            elif self.last and self.last.verb == "press":
                a.hands.pause(0.04)
            a.hands.check()
            if self.stopped():
                raise Stopped
            if s.verb in SAME_LINE_VERBS:
                norm = " ".join(s.line.lower().split())
                if norm == self._same_line:
                    self._same_count += 1
                    if self._same_count >= SAME_LINE_LIMIT and time.monotonic() - self._same_since >= SAME_LINE_QUIET_S:
                        raise BadStep("repeated the same step with no screen change; look again")
                else:
                    self._same_line, self._same_count, self._same_since = norm, 1, time.monotonic()
            else:
                self._same_line, self._same_count = "", 0
            if self.moved_on and s.verb not in ("ink", "every") and (s.element or any(not isinstance(p, str) or p[0] == "#" for p in s.points)):
                raise BadStep("another window opened, so the old coordinates no longer apply; look again")
            if s.verb == "press" and s.text.strip().lower() in ("win", "cmd", "super", "rwin"):
                fg = windows.foreground()
                self._start_fg = fg.hwnd if fg else None
            prev_cs = getattr(a, "coord_space", "pixels")
            a.coord_space = self.coord_space
            try:
                note = a._one(s, self.view, self.said)
            finally:
                a.coord_space = prev_cs
            self.hit = a.hit
            rep.done.append(s.line[:80] + (f" -> {note}" if note else ""))
            self.last = s
            self.moved_on = self.moved_on or s.verb in ("open", "focus")
        except Stopped:
            rep.stopped, rep.problem = True, "the user said stop. Do nothing more."
        except Takeover:
            rep.stopped = True
            rep.problem = "the user moved the mouse and took over. Wait for them; do not continue on your own."
        except (BadStep, InputBlocked, ValueError, OSError) as e:
            rep.problem, rep.declined = str(e) or type(e).__name__, isinstance(e, Declined)
        return not self.over

    def end(self) -> None:
        if self.begun:
            self.a.hands.release_all()


class Actor:
    """Runs steps on the real desktop. Blocking: call it from a worker thread."""

    def __init__(self, hands: Hands, eyes: Eyes, apps: windows.AppIndex, settings: Callable,
                 confirm: Callable[[str], bool], show_target: Callable[[int, int], None] = lambda x, y: None) -> None:
        self.hands, self.eyes, self.apps, self.settings = hands, eyes, apps, settings
        self.confirm, self.show_target = confirm, show_target
        self.typed_since_ask = False
        self.ink = Ink()
        self.marks: dict[str, Mark] = {}  # P1, P2, ...: places the user pointed at
        self.hit = ""  # the kind of control the last click went to
        self.prefetched_risk: dict[int, str | None] = {}
        self.coord_space: str = "pixels"

    # -- guards ----------------------------------------------------------
    def _front(self) -> windows.Win:
        w = windows.foreground()
        if not w:
            raise BadStep("no window is in front")
        return self._allowed(w)

    def _allowed(self, w: windows.Win) -> windows.Win:
        blocked = {n.lower() for n in self.settings().never_act_in}
        if w.exe.lower() in blocked:
            raise BadStep(f"{w.exe} is a game with anti-cheat; Vesper never sends input to it")
        if windows.is_elevated(w.pid):
            raise BadStep(f"{w.exe} runs as administrator, so Windows blocks Vesper's input. Ask the user to do this "
                          "step, or to restart that app without administrator rights")
        return w

    def _ask(self, reason: str | None) -> None:
        if reason and not self.confirm(reason):
            raise Declined(f"the user did not approve: {reason}")

    def _element(self, view: View | None, eid: int) -> Element:
        for v in (view, *view.others) if view else ():
            for e in v.elements:
                if e.id == eid:
                    return e
        raise BadStep(f"there is no #{eid} in the latest look")

    def _found_again(self, el: Element) -> Element:
        now = self.eyes.look()
        same = [e for e in now.elements if e.kind == el.kind and e.name == el.name]
        if not same:
            wanted = windows.fold(el.name)
            same = [e for e in now.elements if e.enabled and e.kind == el.kind and windows.fold(e.name) == wanted]
        if not same:
            wanted = windows.fold(el.name)
            same = [e for e in now.elements if e.enabled and windows.fold(e.name) == wanted]
        same = [e for e in same if e.rect == el.rect] or same
        if len(same) > 1:
            ex, ey = el.center
            ranked = sorted(same, key=lambda e: (e.center[0] - ex) ** 2 + (e.center[1] - ey) ** 2)
            d0 = ((ranked[0].center[0] - ex) ** 2 + (ranked[0].center[1] - ey) ** 2) ** 0.5
            d1 = ((ranked[1].center[0] - ex) ** 2 + (ranked[1].center[1] - ey) ** 2) ** 0.5
            if d0 <= 120 and d1 - d0 >= 30:
                return ranked[0]
        if len(same) != 1:
            raise BadStep(f"{el.name!r} is no longer where it was; look again")
        return same[0]

    @staticmethod
    def _under(view: View | None, x: int, y: int) -> Element | None:
        """The smallest known control at a point."""
        hits = [e for e in view.elements if e.rect[0] <= x < e.rect[2] and e.rect[1] <= y < e.rect[3]] if view else []
        return min(hits, key=lambda e: (e.rect[2] - e.rect[0]) * (e.rect[3] - e.rect[1]), default=None)

    def _screen(self, view: View | None, p, coord_space: str = "pixels") -> tuple[int, int]:
        """The physical pixel that a place in a step means."""
        if isinstance(p, str):
            return self._marked(p) if p[0] == "P" else self._element(view, int(p[1:])).center
        if view is None:
            raise BadStep("look at the screen first")
        try:
            target = view.on(p[2] if len(p) > 2 else None)
            x, y = float(p[0]), float(p[1])
            if coord_space == "norm1000":
                x = x * target.image.width / 1000.0
                y = y * target.image.height / 1000.0
            return target.to_screen(x, y)
        except ValueError as e:
            raise BadStep(str(e)) from None

    def _marked(self, name: str) -> tuple[int, int]:
        """A place the user pointed at, wherever its window is by now, with that window on top."""
        m = self.marks.get(name)
        if m is None:
            raise BadStep(f"there is no {name}")
        if not m.hwnd or not windows.user32.IsWindow(m.hwnd):
            return m.x, m.y
        now = windows.describe(m.hwnd)
        if now.minimized or windows.at(m.x, m.y) != m.hwnd:
            self._allowed(now)
            if not windows.focus(m.hwnd):
                raise BadStep(f"could not bring {now.title!r} to the front")
            self.hands.pause(0.15)
            now = windows.describe(m.hwnd)
        return m.x + now.rect[0] - m.rect[0], m.y + now.rect[1] - m.rect[1]

    # -- run -------------------------------------------------------------
    def run(self, steps: list[Step], said: str = "") -> Report:
        r = Run(self, said, self.eyes.last)
        for s in steps:
            if not r.do(s):
                break
        r.end()
        return r.report

    # -- reading ---------------------------------------------------------
    def copy_all(self) -> str:
        """Select all and copy in the focused editor; the user's clipboard text comes back afterwards."""
        front = self._front()
        if front.exe.lower() in safety.TERMINALS:
            raise BadStep("in a terminal Ctrl+C stops the running program; use how=scroll")
        if self.eyes.uia.focused_password():
            raise BadStep("the cursor is in a password field")
        self.hands.begin()
        before = get_clipboard()
        set_clipboard("")
        try:
            self.hands.press("ctrl+a")
            self.hands.pause(0.05)
            self.hands.press("ctrl+c")
            got = ""
            for _ in range(20):
                self.hands.pause(0.04)
                got = get_clipboard() or ""
                if got:
                    break
            self.hands.press("right")  # nothing stays selected, so the next key cannot replace the whole text
        finally:
            self.hands.release_all()
            set_clipboard(before or "")
        return got

    def scroll_through(self, pages: int) -> tuple[list, bool]:
        """Photograph the front window screen by screen. Returns (pictures, reached the end)."""
        front = self._front()
        self.hands.begin()
        x, y = (front.rect[0] + front.rect[2]) // 2, (front.rect[1] + front.rect[3]) // 2
        scale = windows.user32.GetDpiForWindow(front.hwnd) / 96 or 1
        notches = max(2, int((front.rect[3] - front.rect[1]) * 0.7 / (100 * scale)))
        shots = [self.eyes.window_picture()]
        while True:
            small = shots[-1].convert("L").resize((480, 270))
            self.hands.scroll(notches, x, y)
            self.eyes.settle(self.hands.check, 1.2)
            if (windows.foreground() or front).hwnd != front.hwnd:
                raise BadStep("another window came to the front while reading")
            img = self.eyes.window_picture()
            if changed(small, img.convert("L").resize((480, 270))) < 0.003:
                return shots, True
            if len(shots) >= pages:
                return shots, False  # already scrolled on, so the next call continues here
            shots.append(img)

    def _one(self, s: Step, view: View | None, said: str, coord_space: str | None = None) -> str:
        """`view`: what the coordinates and ids in the step refer to."""
        h = self.hands
        coord_space = coord_space or getattr(self, "coord_space", "pixels")
        s_fn = getattr(self, "settings", None)
        input_mode = getattr(s_fn(), "input_mode", "coexist") if callable(s_fn) else "coexist"
        if s.verb == "done":
            return ""
        if s.verb == "wait":
            h.pause(s.amount / 1000)
            return ""
        if s.verb == "settle":
            self.eyes.settle(h.check, timeout=4)
            return ""
        if s.verb == "ink":
            try:
                self.ink.do(s.text, lambda x, y, n: self._screen(view, (x, y, n) if n else (x, y), coord_space), view.scale if view else 1.0)
            except BadInk as e:
                raise BadStep(str(e)) from None
            return ""
        if s.verb == "every":
            began = time.perf_counter()
            for n in range(s.count):  # on the beat, however long the step itself takes
                h.pause(max(0.0, began + n * s.amount - time.perf_counter()))
                self._one(s.points[0], view, said, coord_space)
            return ""
        if s.verb == "open":
            return self._open(s.text)
        if s.verb == "focus":
            w = windows.find_window(s.text)
            if not w:
                raise BadStep(f"no open window matches {s.text!r}")
            if not windows.focus(w.hwnd):
                raise BadStep(f"could not bring {w.title!r} to the front")
            return w.title
        if s.verb == "hold":
            if input_mode == "drive" and hasattr(h, "wait_modifiers_clear"):
                h.wait_modifiers_clear()
            if s.text == "mouse":
                h.hold_mouse(s.button)
            else:
                h.hold_key(s.text)
            return ""
        if s.verb == "release":
            if s.text == "mouse":
                h.release_mouse(s.button)
            else:
                h.release_key(s.text)
            return ""

        front = self._front()
        if s.verb in ("click", "move", "press_el", "focus_el", "type_el"):
            el = self._element(view, s.element) if s.element else None
            pt = el.center if el else self._screen(view, s.points[0], coord_space) if s.points else None
            here = view.holding(*pt) if view and pt else None
            if here is view and view and view.window and view.window.hwnd != front.hwnd and view.window.pid != front.pid and \
                    not (s.points and isinstance(s.points[0], str)):
                raise BadStep(f"the front window is now {front.title!r}; look again before clicking")
            if pt and (under := windows.at(*pt)) and under != front.hwnd:
                self._allowed(windows.describe(under))
            if s.verb == "move":
                h.move(*pt)
                return ""
            by_name = el is not None
            el = el or (self._under(here, *pt) if pt else None)
            if by_name and here and el.name and not self.eyes.still_there(here, el.rect):
                el = self._found_again(el)  # a list scrolled or a window moved since the mind saw it
                pt = el.center
            self.hit = el.kind if el else ""
            if el and not el.enabled:
                return f"#{el.id} {el.name!r} is disabled, not clicked"
            if el and (s.verb in ("press_el",) or (s.verb == "click" and s.button == "left" and el.kind not in ("field", "document"))):
                pf = getattr(self, "prefetched_risk", None)
                risk = pf.get(el.id) if (pf and el.id in pf) else safety.click_risk(el.name, said)
                self._ask(risk)
            elif not el and s.button == "left" and s.points and isinstance(s.points[0], str) and (m := self.marks.get(s.points[0])) and "'" in m.what:
                self._ask(safety.click_risk(m.what.split("'", 1)[1].rstrip("'"), said))

            if s.verb == "focus_el":
                if pt and hasattr(self.eyes.uia, "focus_at") and self.eyes.uia.focus_at(front.hwnd, *pt):
                    return f"focused {el.kind} {el.name[:50]!r}" if el and el.name else "focused"
                if pt:
                    self.show_target(*pt)
                    h.click(*pt)
                return f"focused {el.kind} {el.name[:50]!r}" if el and el.name else ""

            if s.verb == "type_el":
                if (el and el.password) or self.eyes.uia.focused_password():
                    raise BadStep("the cursor is in a password field; Vesper never types passwords. Ask the user to type it")
                if safety.types_command(s.text, front.exe, front.title, said):
                    self._ask("run this in a terminal: " + s.text.strip()[:200])
                self.typed_since_ask = True
                if pt and input_mode == "background" and hasattr(self.eyes.uia, "set_value_at") and self.eyes.uia.set_value_at(front.hwnd, *pt, s.text):
                    return f"set {el.kind} {el.name[:50]!r}" if el and el.name else ""
                if pt:
                    self.show_target(*pt)
                    h.click(*pt)
                    h.pause(0.04)
                if len(s.text) > 120:
                    paste(h, s.text)
                else:
                    h.type(s.text)
                return ""

            if pt and (s.verb == "press_el" or (input_mode == "background" and s.button == "left" and s.count == 1 and not s.mods)):
                if hasattr(self.eyes.uia, "invoke_at"):
                    ok, pat = self.eyes.uia.invoke_at(front.hwnd, *pt, el.name if el else "")
                    if ok:
                        self.show_target(*pt)
                        return f"{pat.lower()} {el.kind} {el.name[:50]!r}" if el and el.name else pat.lower()

            if pt and input_mode == "background" and not s.mods and hasattr(h, "bg_click"):
                if h.bg_click(front.hwnd, *pt, button=s.button, count=s.count):
                    return f"bg clicked {el.kind} {el.name[:50]!r}" if el and el.name else ""

            if input_mode == "drive" and hasattr(h, "wait_modifiers_clear"):
                h.wait_modifiers_clear()
            if pt:
                self.show_target(*pt)
                h.click(*pt, button=s.button, count=s.count, mods=s.mods)
            else:
                h.click(button=s.button, count=s.count, mods=s.mods)
            return f"clicked {el.kind} {el.name[:50]!r}" if el and el.name else ""
        if s.verb == "drag":
            path = [self._screen(view, p, coord_space) for p in s.points]
            for p in (path[0], path[-1]):
                if (under := windows.at(*p)) and under != front.hwnd:
                    self._allowed(windows.describe(under))
            if input_mode == "drive" and hasattr(h, "wait_modifiers_clear"):
                h.wait_modifiers_clear()
            h.drag(path, button=s.button, mods=s.mods)
            return ""
        if s.verb == "scroll":
            pt = self._screen(view, s.points[0], coord_space) if s.points else None
            sign = 1 if s.text in ("down", "right") else -1
            if pt and input_mode == "background" and not s.mods and hasattr(h, "bg_scroll"):
                if h.bg_scroll(front.hwnd, sign * s.amount, *pt, horizontal=s.text in ("left", "right")):
                    return ""
            h.scroll(sign * s.amount, *(pt or (None, None)), horizontal=s.text in ("left", "right"), mods=s.mods)
            return ""
        if s.verb == "press":
            self._ask(safety.key_risk(s.text, front.exe, front.title, self.typed_since_ask, said))
            if input_mode == "background" and hasattr(h, "bg_press"):
                try:
                    h.bg_press(front.hwnd, s.text, s.count)
                    return ""
                except ValueError:
                    pass  # chords fall back to SendInput
            if input_mode == "drive" and hasattr(h, "wait_modifiers_clear"):
                h.wait_modifiers_clear()
            h.press(s.text, s.count)
            return ""
        # type / paste
        if self.eyes.uia.focused_password():
            raise BadStep("the cursor is in a password field; Vesper never types passwords. Ask the user to type it")
        if safety.types_command(s.text, front.exe, front.title, said):
            self._ask("run this in a terminal: " + s.text.strip()[:200])
        self.typed_since_ask = True
        if input_mode == "background" and s.verb == "type" and len(s.text) <= 120 and hasattr(h, "bg_type"):
            h.bg_type(front.hwnd, s.text)
            return ""
        if input_mode == "drive" and hasattr(h, "wait_modifiers_clear"):
            h.wait_modifiers_clear()
        if s.verb == "paste" or len(s.text) > 120:
            paste(h, s.text)
        else:
            h.type(s.text)
        return ""

    def _open(self, target: str) -> str:
        if re.match(r"https?://", target, re.I):
            os.startfile(target)
            return "opened in the browser"
        if re.match(r"[a-z]:[\\/]", target, re.I):
            p = Path(target)
            if not p.exists():
                raise BadStep(f"{target} does not exist")
            if p.is_file() and p.suffix.lower() in {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".msi", ".scr",
                                                    ".reg", ".com", ".hta", ".lnk", ".wsf", ".jar", ".py", ".pyw"}:
                self._ask(f"run the program {p}")
            os.startfile(p)
            return f"opened {p.name}"
        if re.match(r"[a-z][\w+.-]*:", target, re.I):
            raise BadStep("only http(s) links, folders, files and app names can be opened")
        ok, msg = windows.open_app(target, self.apps)
        if not ok:
            raise BadStep(msg)
        return msg


def get_clipboard() -> str | None:
    import win32clipboard as cb

    for _ in range(10):
        try:
            cb.OpenClipboard()
        except Exception:  # noqa: BLE001 - pywintypes.error: another app holds it
            time.sleep(0.02)
            continue
        try:
            return cb.GetClipboardData(13) if cb.IsClipboardFormatAvailable(13) else None
        finally:
            cb.CloseClipboard()
    return None


def set_clipboard(text: str) -> bool:
    import win32clipboard as cb

    for _ in range(10):
        try:
            cb.OpenClipboard()
        except Exception:  # noqa: BLE001
            time.sleep(0.02)
            continue
        try:
            cb.EmptyClipboard()
            cb.SetClipboardData(13, text)
            return True
        finally:
            cb.CloseClipboard()
    return False


def paste(hands: Hands, text: str) -> None:
    """Paste text, then give the user their own clipboard text back."""
    before = get_clipboard()
    if not set_clipboard(text.replace("\r\n", "\n").replace("\n", "\r\n")):
        raise BadStep("another app is holding the clipboard")
    hands.press("ctrl+v")
    time.sleep(0.25)
    if before is not None:
        set_clipboard(before)
