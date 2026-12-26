"""Where the user's mouse was at every word they said.

"Copy this icon and put it into this timeline" means two places. While the microphone is on, Vesper remembers
where the pointer went and what lay under it each time it came to rest, and matches that with the moment of
each "this", "that" and "here".
"""

from __future__ import annotations

import concurrent.futures
import logging
import os
import re
import threading
import time
import unicodedata
from collections import deque
from dataclasses import dataclass, field
from typing import Callable

from PIL import Image, ImageDraw, ImageFont

from . import windows
from .inputs import cursor
from .screen import PRIVATE_APPS, Eyes, View

log = logging.getLogger("vesper.pointer")
STILL_PX = 7
STILL_S = 0.11
KEEP_S = 45.0
W, H = 380, 240  # the piece of screen kept for each rest


@dataclass
class Rest:
    """The pointer stayed in one place."""

    t0: float
    t1: float
    x: int
    y: int
    hwnd: int = 0
    seen: float = 0.0
    exe: str = ""
    title: str = ""
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    what: str = ""
    picture: tuple[Image.Image, tuple[int, int]] | None = None  # what is around it, and where in that the pointer was
    job: concurrent.futures.Future | None = field(default=None, repr=False)


@dataclass
class Mark:
    """A place the user pointed at while saying "this" or "that"."""

    name: str  # P1
    words: str  # "icon này"
    x: int
    y: int
    hwnd: int = 0
    exe: str = ""
    title: str = ""
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)  # of the window, at that time
    what: str = ""  # the control or text there
    area: tuple[int, int, int, int] | None = None  # when the pointer went around several things
    picture: tuple[Image.Image, tuple[int, int]] | None = None  # what is around it, and where in that the pointer was

    def line(self, view: View | None) -> str:
        here = view.holding(self.x, self.y) if view else None
        at = "{},{}".format(*here.from_screen(self.x, self.y)) + (f" s{here.screen}" if here is not view else "") if here else "off screen"
        what = self.what or (near(here, self.x, self.y) if here else "") or "no name, see its picture"
        out = f'{self.name} = "{self.words}": at {at}, {what}, in {self.exe or "?"} "{self.title[:60]}"'
        if self.area and here:
            a, b = here.from_screen(*self.area[:2]), here.from_screen(*self.area[2:])
            out += f"; the mouse went around {a[0]},{a[1]} to {b[0]},{b[1]}"
        return out


def near(view: View, x: int, y: int) -> str:
    """What is written at or right beside a point; app icons often have their name below."""
    def gap(e) -> float:
        x0, y0, x1, y1 = e.rect
        return max(x0 - x, x - x1, 0) + max(y0 - y, y - y1, 0)

    e = min((e for e in view.elements if e.name and e.kind != "document"), key=gap, default=None)
    return f"{'on' if gap(e) == 0 else 'near'} {e.kind} {e.name[:60]!r}" if e and gap(e) < 60 else ""


class Pointer:
    def __init__(self, eyes: Eyes, paused: Callable[[], bool] = lambda: False) -> None:
        self.eyes, self.paused = eyes, paused
        self.trail: deque[tuple[float, int, int]] = deque(maxlen=int(KEEP_S * 60))
        self.rests: deque[Rest] = deque(maxlen=40)
        self.marks: dict[str, Mark] = {}  # the last few places pointed at while speaking
        self._n = 0
        self.pool = concurrent.futures.ThreadPoolExecutor(1, "pointer-see")
        self._stop: threading.Event | None = None

    def start(self) -> None:
        self.stop()
        self._stop = stop = threading.Event()
        threading.Thread(target=self._run, args=(stop,), daemon=True, name="pointer").start()

    def stop(self) -> None:
        if self._stop:
            self._stop.set()
            self._stop = None

    def _run(self, stop: threading.Event) -> None:
        windows.dpi_aware_thread()
        ax = ay = None
        since, now, tick = 0.0, None, 0.0
        while not stop.wait(0.016):
            t = time.monotonic()
            if self.paused():
                ax, now = None, None
                continue
            x, y = cursor()
            self.trail.append((t, x, y))
            if ax is None or abs(x - ax) > STILL_PX or abs(y - ay) > STILL_PX:
                ax, ay, since, now = x, y, t, None
            elif now is None:
                if t - since >= STILL_S:
                    now = Rest(since, t, x, y)
                    self._see(now)
                    tick = t
            else:
                now.t1 = t
                if t - tick > 0.25:
                    tick = t
                    if windows.at(x, y) != now.hwnd and now.seen:  # another window came under it
                        now = Rest(t, t, x, y)
                        self._see(now)

    def _see(self, r: Rest) -> None:
        self.rests.append(r)
        r.job = self.pool.submit(self._look, r)

    def _look(self, r: Rest) -> None:
        windows.dpi_aware_thread()
        r.hwnd = windows.at(r.x, r.y)
        r.seen = time.monotonic()
        if not r.hwnd:
            return
        w = windows.describe(r.hwnd)
        if w.pid == os.getpid() or w.exe.lower() in PRIVATE_APPS:
            return
        r.exe, r.title, r.rect = w.exe, w.title, w.rect
        r.picture = self.eyes.piece(r.x, r.y, W, H)
        e = self.eyes.uia.at(r.x, r.y, 0.2)
        if e and e.name:
            r.what = f"{e.kind} {e.name!r}"

    def refresh(self) -> None:
        """The user starts to speak: what the resting pointer is on may have changed since it stopped there."""
        r = self.rests[-1] if self.rests else None
        t = time.monotonic()
        if r and t - r.t1 < 0.1 and r.seen and t - r.seen > 1.0:
            self._see(Rest(r.t0, r.t1, r.x, r.y))

    # -- words and places ------------------------------------------------
    def during(self, t0: float, t1: float) -> Rest | None:
        """Where the pointer mostly was in this time, or None when it only passed through."""
        best, mark = None, 0.0
        for r in list(self.rests):
            shared = min(t1, r.t1) - max(t0, r.t0)
            if shared > 0 and shared >= mark:
                best, mark = r, shared
        if best and best.job:
            concurrent.futures.wait([best.job], 0.3)
        return best

    def find(self, text: str, words: list[tuple[str, float]], span: tuple[float, float]) -> list[Mark]:
        """The places meant by "this" and "here" in a sentence. `words`: the same sentence with times, when the ears know them."""
        spots, timed = points(spread(text, *span), span[1]), points(words, span[1])
        if len(timed) == len(spots):
            spots = [(s[0], t[1], t[2], s[3]) for s, t in zip(spots, timed)]
        out: list[Mark] = []
        for said, t0, t1, many in spots:
            m = self._mark(said, t0, t1, many)
            if m is None:
                continue
            same = next((o for o in out if o.hwnd == m.hwnd and abs(o.x - m.x) + abs(o.y - m.y) < 16 and not (m.area or o.area)), None)
            if same:
                same.words += f'" and "{said}'
                continue
            self._n = self._n % 99 + 1
            m.name = f"P{self._n}"
            self.marks[m.name] = m
            out.append(m)
        for old in list(self.marks)[:-8]:
            del self.marks[old]
        return out

    def _mark(self, said: str, t0: float, t1: float, many: bool) -> Mark | None:
        r, area = self.during(t0 - 0.45, t1 + 0.4), None
        path = self.passed(t0 - 1.0, t1 + 0.8) if many else self.passed(t0 - 0.45, t1 + 0.4)
        if len(path) > 8 and (many or r is None):
            xs, ys = [p[0] for p in path], [p[1] for p in path]
            box, way = (min(xs), min(ys), max(xs), max(ys)), sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(path, path[1:]))
            size = box[2] - box[0] + box[3] - box[1]
            if size > 90 and (many or way > 1.6 * size):
                area = box
        if r is None and area is None:  # it was on its way there, or had just left
            near_by = [(min(abs(x.t0 - t1), abs(x.t1 - t0)), i) for i, x in enumerate(self.rests)]
            if not near_by or min(near_by)[0] > 1.5:
                return None
            r = self.rests[min(near_by)[1]]
            if r.job:
                concurrent.futures.wait([r.job], 0.3)
        if r is None:
            r = Rest(t0, t1, (area[0] + area[2]) // 2, (area[1] + area[3]) // 2)
            self.pool.submit(self._look, r).result(1)
        if not r.exe:  # Vesper's own window, or one it must not look into
            return None
        return Mark("", said, r.x, r.y, r.hwnd, r.exe, r.title, r.rect, r.what, area, r.picture)

    def passed(self, t0: float, t1: float) -> list[tuple[int, int]]:
        return [(x, y) for t, x, y in list(self.trail) if t0 <= t <= t1]


# "này", "kia", "this": a place is meant. After these words they are only a manner of speaking.
_POINT_VI = {"này", "nè", "kia", "đó", "đây", "đấy", "ấy"}
_ONLY_TALK_VI = {"thế", "vậy", "lúc", "lần", "hồi", "khi", "ngày", "tuần", "tháng", "năm", "sau", "trước", "như", "từ", "do", "sáng", "chiều",
                 "tối", "đêm", "đời", "kiểu", "điều", "việc", "chuyện", "giờ", "nay", "nhờ", "vì"}
_POINT_EN = {"this", "these", "here", "those", "that", "there"}
_AFTER_THAT = {"i", "you", "he", "she", "it", "we", "they", "is", "was", "will", "would", "the", "a", "s", "are", "can", "has", "have"}
_MANY = {"những", "mấy", "các", "chúng", "these", "those", "hết", "nhóm", "đống", "loạt"}


def points(words: list[tuple[str, float]], end: float) -> list[tuple[str, float, float, bool]]:
    """The spots in a sentence where something is pointed at: (the words, from, to, several things)."""
    low = [re.sub(r"[^\w]", "", unicodedata.normalize("NFC", w).lower()) for w, _ in words]
    out = []
    for i, w in enumerate(low):
        before, after = low[i - 1] if i else "", low[i + 1] if i + 1 < len(low) else ""
        if w in _POINT_VI:
            if before in _ONLY_TALK_VI or (w == "đó" and before == "") or (w == "nè" and before in _POINT_VI) or (w in ("nè", "đấy", "đây") and after == "" and before in ("xem", "đi", "nhé")):
                continue
        elif w in _POINT_EN:
            if (w == "that" and (after in _AFTER_THAT or before in ("so", "like", "say", "think", "is"))) or (w == "there" and after in ("is", "are", "s", "was")) \
                    or (w == "this" and after in ("is", "time", "morning", "week", "way")):
                continue
        else:
            continue
        t0, t1 = words[i][1], words[i + 1][1] if i + 1 < len(words) else end
        near = low[max(0, i - 3):i + 1]
        start = max(0, i - 2) if w in _POINT_VI else i
        out.append((" ".join(low[start:i + 1 if w in _POINT_VI else i + 3]).strip(), t0, max(t1, t0 + 0.15), bool(_MANY & set(near))))
    return out


def spread(text: str, start: float, end: float) -> list[tuple[str, float]]:
    """About when each word was said, when the ears do not tell: longer words take longer."""
    ws = text.split()
    total, t, out = sum(len(w) + 1 for w in ws) or 1, start, []
    for w in ws:
        out.append((w, t))
        t += (end - start) * (len(w) + 1) / total
    return out


def strip(marks: list, height: int = 200) -> Image.Image | None:
    """The pieces of screen around the places pointed at, side by side, each with its name and a cross where the mouse was."""
    got = [m for m in marks if m.picture]
    if not got:
        return None
    k = height / H
    out = Image.new("RGB", (int(W * k + 8) * len(got), height + 24), (0, 0, 0))
    d = ImageDraw.Draw(out)
    try:
        font = ImageFont.truetype("segoeui.ttf", 17)
    except OSError:
        font = ImageFont.load_default()
    for i, m in enumerate(got):
        x = i * int(W * k + 8)
        pic, (cx, cy) = m.picture[0].copy(), m.picture[1]
        p = ImageDraw.Draw(pic)
        for color, wide in (((0, 0, 0), 4), ((255, 60, 60), 2)):
            p.ellipse((cx - 13, cy - 13, cx + 13, cy + 13), outline=color, width=wide)
        out.paste(pic.resize((int(W * k), height), Image.Resampling.LANCZOS), (x, 24))
        d.text((x + 4, 1), m.name, fill=(255, 255, 255), font=font)
    return out


def under(screen: Image.Image, pieces: Image.Image | None) -> Image.Image:
    """One picture instead of two: the pieces go below the screenshot, whose coordinates stay as they are."""
    if pieces is None:
        return screen
    if pieces.width > screen.width:
        pieces = pieces.resize((screen.width, round(pieces.height * screen.width / pieces.width)), Image.Resampling.LANCZOS)
    out = Image.new("RGB", (screen.width, screen.height + 8 + pieces.height), (0, 0, 0))
    out.paste(screen, (0, 0))
    out.paste(pieces, (0, screen.height + 8))
    return out
