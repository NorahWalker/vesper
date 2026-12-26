"""Plays simple games far faster than the mind could: eyes and hands work in a loop on this PC, without asking anyone.

Four kinds: 2048; clicking things that appear or move; repeating tiles in the order they lit up; clicking numbers in order.
"""

from __future__ import annotations

import logging
import statistics
import time
from dataclasses import dataclass, field
from typing import Callable

import mss
import numpy as np

from ..demo import Guard
from . import sight, solver
from .sight import Box, Shape

log = logging.getLogger("vesper.games")
GAMES = ("2048", "targets", "sequence", "numbers", "reaction")
PAUSES = (0.0, 0.07, 0.2, 0.45, 0.9)  # extra time between two moves; the first is as fast as she can
SPEEDS = {"fastest": 0, "fast": 1, "normal": 2, "slow": 3, "slowest": 4}
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "coccoc.exe", "browser.exe", "arc.exe"}


def area(rect: Box, exe: str) -> Box:
    """The part of a window a game can be in: never its title bar, tabs or address bar."""
    top = 125 if exe.lower() in BROWSERS else 40
    return rect[0] + 8, rect[1] + top, rect[2] - 8, rect[3] - 8


def find_board(where: list[tuple[int, Box]]) -> tuple[int, Box] | None:
    """The first of these places that shows a 2048 board."""
    grab = screen_grabber()
    for hwnd, box in where:
        if box[2] - box[0] > 150 and box[3] - box[1] > 150:
            a = grab(box)
            cells = sight.grid(a)
            if cells and _Board(cells).read(a):
                return hwnd, box
    return None


def detect_play_region(box: Box, grab: Callable[[Box], np.ndarray]) -> Box:
    """Find the dominant uniform play region inside `box` (works for coloured, dark, or light canvases), or fall back to `box`."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    if w < 100 or h < 100:
        return box
    a = grab(box)
    strips = 24
    sh = max(1, a.shape[0] // strips)
    uniform: list[tuple[int, np.ndarray, bool]] = []
    for i in range(strips):
        ry0, ry1 = i * sh, min(a.shape[0], (i + 1) * sh)
        if ry1 <= ry0:
            continue
        band = a[ry0:ry1, ::4].reshape(-1, 3)
        med = np.median(band, axis=0)
        even = (np.abs(band.astype(np.int16) - med).max(1) < 22).mean()
        is_white = bool(med.min() >= 238)
        if even > 0.70:
            uniform.append((i, med, is_white))
    if not uniform:
        return box

    def _longest_run(items: list[tuple[int, np.ndarray, bool]]) -> list[int]:
        if not items:
            return []
        best: list[int] = []
        cur: list[int] = [items[0][0]]
        cur_c = items[0][1]
        for idx, col, _ in items[1:]:
            if idx == cur[-1] + 1 and np.abs(col - cur_c).max() < 28:
                cur.append(idx)
            else:
                if len(cur) > len(best):
                    best = cur
                cur, cur_c = [idx], col
        return cur if len(cur) > len(best) else best

    # Prefer non-white canvas over white browser navbars/footers when available
    best_run = _longest_run([u for u in uniform if not u[2]])
    if len(best_run) < 4:
        best_run = _longest_run(uniform)
    if len(best_run) >= 4:
        by0 = y0 + best_run[0] * sh
        by1 = min(y1, y0 + (best_run[-1] + 1) * sh)
        # Also trim a distinct left/right sidebar if present
        sub = a[by0 - y0:by1 - y0]
        cols = 20
        cw = max(1, sub.shape[1] // cols)
        c_meds = [np.median(sub[::4, c * cw:min(sub.shape[1], (c + 1) * cw)].reshape(-1, 3), axis=0) for c in range(cols)]
        main_col = np.median(np.stack(c_meds), axis=0)
        keep = [c for c, cm in enumerate(c_meds) if np.abs(cm - main_col).max() < 15]
        if keep and len(keep) >= 10 and (keep[0] > 0 or keep[-1] < cols - 1):
            bx0 = x0 + keep[0] * cw
            bx1 = min(x1, x0 + (keep[-1] + 1) * cw)
            if bx1 - bx0 >= 0.5 * w:
                return (bx0, by0, bx1, by1)
        return (x0, by0, x1, by1)
    return box


find_hero_banner = detect_play_region
find_reaction_area = detect_play_region


class GameError(Exception):
    """Cannot go on; the message says why, for the mind."""


@dataclass
class Spec:
    """What to play, and where. `box`: left, top, right, bottom on the screen."""

    game: str
    box: Box
    colour: str = ""  # of the targets: a name or #rrggbb; empty = whatever stands out
    avoid: str = ""  # never click this colour
    seconds: float = 0.0  # at most this long; 0 = until it is over or stopped
    count: int = 0  # at most this many clicks, or rounds
    goal: int = 2048  # the tile to stop at; 0 = play on until no move is left
    start: tuple[int, int] | None = None  # clicked first, for example a Start button
    button: str = ""  # what stands on the button that starts the next round
    down: bool = False  # numbers from high to low
    pause: int = 0  # index into PAUSES


@dataclass
class Result:
    said: str  # for the user, in Vesper's words
    over: bool = True  # it came to its natural end
    moves: int = 0
    seconds: float = 0.0
    notes: dict = field(default_factory=dict)


def screen_grabber() -> Callable[[Box], np.ndarray]:
    """Pictures of a part of the screen, for the thread that calls this."""
    sct = mss.mss()

    def grab(box: Box) -> np.ndarray:
        s = sct.grab({"left": box[0], "top": box[1], "width": box[2] - box[0], "height": box[3] - box[1]})
        return np.frombuffer(s.bgra, np.uint8).reshape(s.height, s.width, 4)[:, :, 2::-1]
    return grab


def _for_long(s: float) -> str:
    return f"{s:.0f} seconds" if s < 90 else f"{s / 60:.0f} minutes"


class Gamer(Guard):
    """`hands` needs tap(x, y) and press(key); `front` raises when the window in front must not be touched and returns it otherwise;
    `under` tells which window is at a point; `find_text` where some words are in a picture."""

    def __init__(self, hands, front: Callable[[], object], mic_key: Callable[[], int], grabber: Callable[[], Callable[[Box], np.ndarray]] = screen_grabber,
                 under: Callable[[int, int], int] = lambda x, y: 0,
                 find_text: Callable[[np.ndarray, str], tuple[int, int] | None] = lambda a, text: None,
                 coexist: Callable[[], bool] = lambda: False, stopped: Callable[[], bool] = lambda: False) -> None:
        super().__init__(hands, front, mic_key, coexist, stopped)
        self.grabber, self.under, self.find_text = grabber, under, find_text
        self.pause = 0
        self.more: Callable[[], bool] = lambda: True
        self.on_move: Callable[[int], None] = lambda n: None

    # -- running ---------------------------------------------------------
    def play(self, spec: Spec, more: Callable[[], bool] = lambda: True, on_move: Callable[[int], None] = lambda n: None) -> Result:
        """Blocking. Ends by itself, or with Stopped or Takeover."""
        self.more, self.on_move, self.pause = more, on_move, min(len(PAUSES) - 1, max(0, spec.pause))
        self.grab = self.grabber()
        self.moves, self.began, self._gate = 0, time.perf_counter(), 0.0
        x0, y0, x1, y1 = spec.box
        if x1 - x0 < 40 or y1 - y0 < 40:
            raise GameError("that area is too small to play in")
        with self.watching():
            self.window = self.under((x0 + x1) // 2, (y0 + y1) // 2)
            if spec.start:
                self._tap(*spec.start)
                self._until(time.perf_counter() + 0.35)
            out = {"2048": self._2048, "targets": self._targets, "sequence": self._sequence, "numbers": self._numbers, "reaction": self._reaction}[spec.game](spec)
        out.moves, out.seconds = self.moves, time.perf_counter() - self.began
        return out

    def faster(self, by: int) -> bool:
        """by > 0: faster. Returns whether there was room for it."""
        new = min(len(PAUSES) - 1, max(0, self.pause - by))
        changed, self.pause = new != self.pause, new
        return changed

    def _time_up(self, spec: Spec) -> bool:
        return bool(spec.seconds and time.perf_counter() - self.began > spec.seconds) or not self.more()

    def _guarded(self) -> None:
        self._check()
        now = time.perf_counter()
        if now - self._gate > 0.3:
            self.front()  # never into a game with anti-cheat or an administrator window
            self._gate = now

    def _tap(self, x: float, y: float) -> bool:
        """Click, but only in the window the game is in."""
        self._guarded()
        x, y = round(x), round(y)
        if self.window and self.under(x, y) != self.window:
            return False
        self.hands.tap(x, y)
        self.moves += 1
        self.on_move(self.moves)
        return True

    def _rest(self) -> None:
        if p := PAUSES[self.pause]:
            self._until(time.perf_counter() + p)

    def _still(self, box: Box, for_s: float, at_most: float, few: float = 0.002) -> np.ndarray:
        """Wait until nothing moves there. Returns the picture."""
        end, last, since = time.perf_counter() + at_most, self.grab(box), time.perf_counter()
        while True:
            self._until(time.perf_counter() + 0.012)
            a, now = self.grab(box), time.perf_counter()
            if (np.abs(a[::2, ::2].astype(np.int16) - last[::2, ::2]).max(2) > 20).mean() > few:
                since = now
            last = a
            if now - since >= for_s or now > end:
                return a

    def _next_round(self, spec: Spec, a: np.ndarray) -> bool:
        """Click the button between two rounds, when there is one."""
        at = self.find_text(a, spec.button) if spec.button else None
        return at is not None and self._tap(spec.box[0] + at[0], spec.box[1] + at[1])

    # -- 2048 ------------------------------------------------------------
    def _2048(self, spec: Spec) -> Result:
        a = self._still(spec.box, 0.12, 1.5)
        cells = sight.grid(a)
        if not cells:
            raise GameError("no 2048 board to be seen there")
        x0, y0 = spec.box[:2]
        pad = 6
        bx, by = max(0, cells[0][0] - pad), max(0, cells[0][1] - pad)
        box = (x0 + bx, y0 + by, min(spec.box[2], x0 + cells[-1][2] + pad), min(spec.box[3], y0 + cells[-1][3] + pad))
        board = _Board([(c[0] - bx, c[1] - by, c[2] - bx, c[3] - by) for c in cells])
        tiles = board.read(self.grab(box))
        if tiles is None:
            raise GameError("the numbers on the board cannot be read; look at it and play it with > press, or tell the user")
        self._tap((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)  # so that the page has the keyboard
        self.moves = lost = 0
        while True:
            if spec.goal and max(tiles) >= spec.goal:
                return Result(f"There, {max(tiles)}. {self.moves} moves, {_for_long(time.perf_counter() - self.began)}.", notes={"tiles": tiles})
            if self._time_up(spec):
                return Result(f"I'm at {max(tiles)} after {self.moves} moves.", over=False, notes={"tiles": tiles})
            step = solver.best(tiles)
            if step is None:
                return Result(f"No moves left. Biggest tile was {max(tiles)}, after {self.moves} moves.", notes={"tiles": tiles})
            key, after = step
            self._rest()
            self._guarded()
            self.hands.press(key)
            new = self._landed(box, board, tiles, after)
            if new is tiles:  # the key did nothing; try again, but not for ever
                lost += 1
                if lost > 4:
                    raise GameError(f"the game does not react to the arrow keys, after {self.moves} moves")
                continue
            if new is None:  # not what the rules say: look again
                lost += 1
                if lost > 4:
                    raise GameError(f"the board does not do what 2048 does, after {self.moves} moves")
                new = board.read(self._still(box, 0.1, 1.5))
                if new is None:
                    raise GameError(f"something covers the board after {self.moves} moves, biggest tile {max(tiles)}. Perhaps it asks "
                                    "whether to go on, or the game is over")
                if new == tiles:
                    continue
            else:
                lost = 0
            tiles = new
            self.moves += 1
            self.on_move(self.moves)

    def _landed(self, box: Box, board: "_Board", before: list[int], after: list[int]) -> list[int] | None:
        """Wait until the tiles have slid and the new one is there. None when that does not come."""
        began = time.perf_counter()
        while True:
            self._check()
            a = self.grab(box)
            new = board.settled(a, after)
            if new:
                return new
            now = time.perf_counter()
            if now - began > 0.45 and board.settled(a, before, alone=True):
                return before
            if now - began > 1.2:
                return None
            time.sleep(0.002)

    # -- things to click -------------------------------------------------
    def _targets(self, spec: Spec) -> Result:
        x0, y0 = spec.box[:2]
        w, h = spec.box[2] - x0, spec.box[3] - y0
        find = _Finder(spec, self.grab, self._until, w, h)
        seen: list[_Target] = []
        leads = {k: [1, 2] for k in (0.034, 0.018, 0.05)}  # seconds a picture is behind the game, and how often aiming with it hit
        good: list[tuple[int, int]] = []  # sizes of what vanished when hit
        dead: list[tuple[float, float, float, float]] = []  # x, y, until, created_at
        started_at = last_seen = last_hit_at = time.perf_counter()
        clicks = hits = consecutive_misses = recalibrated = 0
        tried_start = False

        def _try_start(frame: np.ndarray) -> bool:
            for lbl in ("Start", "Play", "Begin", "Click to start", "Continue", "Bắt đầu", "Chơi"):
                if pos := self.find_text(frame, lbl):
                    return self._tap(x0 + pos[0], y0 + pos[1])
            return False

        while True:
            self._guarded()
            if self._time_up(spec) or spec.count and clicks >= spec.count:
                break
            t = time.perf_counter()
            a = self.grab(spec.box)
            shapes, mask = find(a)
            before, seen = seen, _follow(seen, shapes, t)
            for o in before:
                if o.tried and (t - o.tried_at) < 0.35 and o not in seen:
                    hits += 1
                    consecutive_misses = 0
                    last_hit_at = t
                    good = good[-7:] + [(o.shape.w, o.shape.h)]
                    if o.lead:
                        leads[o.lead][0] += 1
            if not spec.colour and (consecutive_misses >= 4 and t - last_hit_at > 1.2 and recalibrated >= 1 or consecutive_misses >= 8 and t - last_hit_at > 2.2):
                raise GameError(
                    f"stopped after {hits} hits: {consecutive_misses} clicks in a row had no effect "
                    "(an overlay, popup, or different screen may be blocking)"
                )
            if (consecutive_misses >= 2 and dead and t - last_hit_at > 0.5 or consecutive_misses >= 5 and t - last_hit_at > 1.2) and recalibrated < 2:
                _try_start(a)
                find.recalibrate(a, threshold=24 if recalibrated else 28)
                dead.clear()
                if hits == 0:
                    good.clear()
                recalibrated += 1
                continue
            fast = sum(o.speed > 60 for o in seen) > 0.5 * len(seen)
            dead = [d for d in dead if d[2] > t]
            pick = None
            med_w = statistics.median(g[0] for g in good) if len(good) >= 2 else 0.0
            med_h = statistics.median(g[1] for g in good) if len(good) >= 2 else 0.0

            def _order(s: _Target):
                if len(good) > 1 or spec.colour:
                    return (0, s.since) if len(good) > 1 else (0, -s.shape.area)
                sh = s.shape
                compact = (0.55 <= sh.w / max(1, sh.h) <= 1.8 and sh.area >= 0.32 * sh.w * sh.h and min(sh.w, sh.h) >= 24)
                return (0 if compact else 1, -sh.area)

            for s in sorted(seen, key=_order):
                if s.tried and t - s.tried_at < s.wait:
                    continue
                if any(abs(s.x - d[0]) < 14 and abs(s.y - d[1]) < 14 and s.since <= d[3] for d in dead):
                    continue
                if len(good) >= 2 and not (0.45 * med_w < s.shape.w < 2.6 * med_w and 0.45 * med_h < s.shape.h < 2.6 * med_h):
                    continue
                if fast and len(s.path) < 3 and t - s.since < 0.08:
                    continue  # it moves: a moment more shows where to
                if s.tried >= (3 if spec.colour else 2) and s.speed < 20:
                    s.tried = 0
                    dead.append((s.x, s.y, t + (0.25 if spec.colour else 2.5), s.since))
                    continue
                pick = s
                break
            if pick is None:
                if find.blocked and t - last_seen > 0.5:
                    raise GameError(f"stopped after {hits} hits: a large popup or overlay covered the play area")
                if clicks == 0 and not tried_start and t - started_at > 0.6:
                    tried_start = True
                    if _try_start(a):
                        self._until(time.perf_counter() + 0.15)
                        find.recalibrate(self.grab(spec.box))
                        last_seen = time.perf_counter()
                        continue
                if t - last_seen > (8 if clicks else 15):
                    break
                time.sleep(0.001)
                continue
            last_seen = t
            x, y = _inside(pick.shape, mask, good, pick.tried)
            if pick.speed > 60:
                pick.lead = max(leads, key=lambda k: leads[k][0] / leads[k][1])
                leads[pick.lead][1] += 1
                ahead = time.perf_counter() - t + pick.lead
                x, y = min(w - 2, max(1, x + pick.vx * ahead)), min(h - 2, max(1, y + pick.vy * ahead))
            if not self._tap(x0 + x, y0 + y):
                dead.append((pick.x, pick.y, t + 2, pick.since))  # another window is in front there
                continue
            clicks += 1
            consecutive_misses += 1
            pick.tried, pick.tried_at = pick.tried + 1, time.perf_counter()
            pick.wait = 0.09 if pick.tried == 1 else 0.2
            self._rest()
        secs = max(0.1, time.perf_counter() - self.began)
        if not clicks:
            return Result("I didn't see anything to hit there.")
        if hits == 0 and not spec.count:
            raise GameError("clicked shapes on screen, but none reacted — look at the screen to see if a Start button, popup, or different area is needed")
        return Result(f"Done. {clicks} clicks in {_for_long(secs)}.", notes={"clicks": clicks, "hits": hits})

    # -- the order they lit up in ----------------------------------------
    def _sequence(self, spec: Spec) -> Result:
        x0, y0, x1, y1 = spec.box
        whole = (x1 - x0) * (y1 - y0)
        base = self._still(spec.box, 0.2, 1.2)
        size: tuple[int, int] | None = None
        gap, rounds, due = 0.0, 0, 0  # due: how many should light up now, in a game where the row gets longer
        while True:
            order: list[tuple[float, float]] = []
            lit: tuple[float, float] | None = None
            began = ended = calm = time.perf_counter()
            prev = base
            while True:  # watch
                self._guarded()
                now = time.perf_counter()
                a = self.grab(spec.box)
                diff = np.abs(a.astype(np.int16) - base).max(2) > 26
                tiles = [s for s in sight.blobs(diff, max(300, whole // 900)) if s.area < 0.3 * whole and 0.4 < s.w / s.h < 2.5 and (
                    size is None or abs(s.w - size[0]) < 0.4 * size[0] and abs(s.h - size[1]) < 0.4 * size[1])]
                if tiles:
                    s = max(tiles, key=lambda s: s.area)
                    size = size or (s.w, s.h)
                    c = s.centre
                    if lit is None or max(abs(c[0] - lit[0]), abs(c[1] - lit[1])) > 0.4 * size[0]:
                        if order:
                            gap = max(gap, now - ended)
                        order.append(c)
                    lit, ended = c, now
                else:
                    if lit is not None:
                        lit = None
                    if (np.abs(a[::3, ::3].astype(np.int16) - prev[::3, ::3]).max(2) > 26).mean() > 0.001:
                        calm = now
                    elif not order and now - calm > 0.3 and diff.any():
                        base = a.copy()  # the page itself has changed, for example the level number
                    if order and now - ended > max(0.42 if len(order) >= due else 1.4, 1.5 * gap):
                        break
                prev = a
                if not order and now - ended > 1.2 and self._next_round(spec, a):
                    began = ended = calm = time.perf_counter()
                if not order and now - began > 8 or now - began > 90 or not order and self._time_up(spec):
                    if not rounds:
                        return Result("Nothing lit up there.")
                    return Result(f"That's it, {rounds} rounds.", notes={"rounds": rounds})
                time.sleep(0.002)
            for n, (cx, cy) in enumerate(order):
                if n:
                    self._until(time.perf_counter() + 0.035 + PAUSES[self.pause])
                if not self._tap(x0 + cx, y0 + cy):
                    raise GameError("another window is in front of the tiles")
            rounds, due = rounds + 1, len(order) + (rounds > 0 and len(order) == due or len(order) == 1)
            if spec.count and rounds >= spec.count:
                return Result(f"Done, {rounds} rounds.", notes={"rounds": rounds})
            end = time.perf_counter() + 0.6  # her own clicks light tiles up too
            self._until(time.perf_counter() + 0.05)
            while time.perf_counter() < end:
                self._check()
                if not (np.abs(self.grab(spec.box).astype(np.int16) - base).max(2) > 26).mean() > 0.004:
                    break
                time.sleep(0.004)

    # -- numbers in order ------------------------------------------------
    def _numbers(self, spec: Spec) -> Result:
        x0, y0 = spec.box[:2]
        rounds, done, idle, total = 0, None, time.perf_counter(), 0
        first, lowest = True, None
        while True:
            self._guarded()
            a = self._still(spec.box, 0.03 if first else 0.06, 1.0)
            first = False
            spots = in_order(a)
            key = tuple(sorted((v, round(x / 6), round(y / 6)) for v, x, y in spots))
            if len(spots) < 2 or key == done or lowest is not None and spots[0][0] != lowest:
                if time.perf_counter() - idle > (3 if not rounds else 1.5 if rounds == 1 else 2.5) or self._time_up(spec):
                    break
                if self._next_round(spec, a):
                    idle, done = time.perf_counter(), None
                    self._until(time.perf_counter() + 0.1)
                self._until(time.perf_counter() + 0.05)
                continue
            lowest = spots[0][0]
            for n, (_, x, y) in enumerate(sorted(spots, reverse=spec.down)):
                if n:
                    self._until(time.perf_counter() + 0.012 + PAUSES[self.pause])
                if not self._tap(x0 + x, y0 + y):
                    raise GameError("another window is in front of the numbers")
            total += len(spots)
            rounds, done, idle = rounds + 1, key, time.perf_counter()
            if spec.count and rounds >= spec.count or self._time_up(spec):
                break
            self._until(time.perf_counter() + 0.12)
        if not rounds:
            raise GameError("no numbers that follow each other can be read there")
        return Result(f"Done, all {total} in order." if rounds == 1 else f"Done, {rounds} rounds.", notes={"rounds": rounds, "clicked": total})

    # -- reaction time ---------------------------------------------------
    def _reaction(self, spec: Spec) -> Result:
        """Click the instant the signal changes — supports explicit colours, small centre indicators, and unknown flash sites."""
        x0, y0 = spec.box[:2]
        explicit = bool(spec.colour)
        trigger = spec.colour or "green"
        wait_colour = spec.avoid or "red"
        target_rounds = spec.count or 5
        cx, cy = (spec.box[0] + spec.box[2]) / 2, (spec.box[1] + spec.box[3]) / 2
        if spec.start:
            cx, cy = spec.start

        def frac(a: np.ndarray, colour: str) -> float:
            return float(sight.like(a[::8, ::8], colour).mean())

        def find_btn(a: np.ndarray, labels: tuple[str, ...]) -> tuple[int, int] | None:
            for lbl in labels:
                if pos := self.find_text(a, lbl):
                    return x0 + pos[0], y0 + pos[1]
            return None

        def settle_wait_frame(delay_s: float = 0.035) -> tuple[np.ndarray, float]:
            self._until(time.perf_counter() + delay_s)
            f = self.grab(spec.box)
            return f[::8, ::8].astype(np.int16), frac(f, trigger)

        def wait_for_ready(timeout_s: float = 2.0) -> tuple[bool, np.ndarray | None, float]:
            end = time.perf_counter() + timeout_s
            while time.perf_counter() < end:
                self._guarded()
                a = self.grab(spec.box)
                if frac(a, wait_colour) > 0.04 or frac(a, trigger) > 0.04:
                    return True, a[::8, ::8].astype(np.int16), frac(a, trigger)
                if not explicit:
                    return True, a[::8, ::8].astype(np.int16), frac(a, trigger)
                time.sleep(0.005)
            return False, None, 0.0

        a0 = self.grab(spec.box)
        wait_frame: np.ndarray | None = None
        base_trig = frac(a0, trigger)
        if spec.start:
            self._tap(*spec.start)
            _, wait_frame, base_trig = settle_wait_frame(0.04) if not explicit else wait_for_ready(1.5)[1:]
        elif frac(a0, wait_colour) < 0.04 and frac(a0, trigger) < 0.04:
            btn = find_btn(a0, ("Start", "Begin", "Play", "Click to start", "Bắt đầu"))
            self._tap(*(btn or (cx, cy)))
            if explicit:
                ok, wait_frame, base_trig = wait_for_ready(1.5)
                if not ok:
                    self._tap(*(btn or (cx, cy)))
                    _, wait_frame, base_trig = wait_for_ready(1.5)
            else:
                wait_frame, base_trig = settle_wait_frame(0.04)
        else:
            wait_frame = a0[::8, ::8].astype(np.int16)

        rounds, times, idle_since = 0, [], time.perf_counter()
        saw_wait = False
        while rounds < target_rounds and not self._time_up(spec):
            self._guarded()
            t = time.perf_counter()
            a = self.grab(spec.box)
            tf = frac(a, trigger)
            trig_hit = tf > 0.30 or (tf - base_trig) > 0.055
            flash_hit = (
                not explicit
                and wait_frame is not None
                and float((np.abs(a[::8, ::8].astype(np.int16) - wait_frame).max(2) > 36).mean()) > 0.08
            )
            if trig_hit or flash_hit:
                if flash_hit and not trig_hit and saw_wait and (frac(a, "blue") > 0.25 or self.find_text(a, "Too soon") is not None):
                    saw_wait = False
                    self._until(time.perf_counter() + 0.18)
                    self._tap(cx, cy)
                    _, wait_frame, base_trig = wait_for_ready(1.5)
                    idle_since = time.perf_counter()
                    continue
                if not self._tap(cx, cy):
                    raise GameError("another window is in front of the reaction test")
                rt_ms = (time.perf_counter() - t) * 1000.0
                times.append(rt_ms)
                rounds += 1
                saw_wait = False
                idle_since = time.perf_counter()
                # Wait until trigger screen clears to result screen
                clear_end = time.perf_counter() + 1.0
                while time.perf_counter() < clear_end:
                    self._check()
                    cur = self.grab(spec.box)
                    if frac(cur, trigger) < 0.03 and (not flash_hit or float((np.abs(cur[::8, ::8].astype(np.int16) - wait_frame).max(2) > 36).mean()) < 0.04 if wait_frame is not None else True):
                        break
                    time.sleep(0.004)
                if rounds >= target_rounds or self._time_up(spec):
                    break
                self._until(time.perf_counter() + 0.16)
                b = self.grab(spec.box)
                if find_btn(b, ("Try again", "Play again", "Save score", "Restart", "Thử lại")) is not None:
                    break
                if frac(b, wait_colour) < 0.04 and frac(b, trigger) < 0.04:
                    nxt = find_btn(b, ("Continue", "Next", "Keep going", "Tiếp tục"))
                    self._tap(*(nxt or (cx, cy)))
                    if explicit:
                        ok, wait_frame, base_trig = wait_for_ready(2.0)
                        if not ok:
                            break
                    else:
                        wait_frame, base_trig = settle_wait_frame(0.04)
                else:
                    wait_frame = b[::8, ::8].astype(np.int16)
                    base_trig = frac(b, trigger)
                idle_since = time.perf_counter()
                continue
            wf = frac(a, wait_colour)
            if wf > 0.04:
                saw_wait = True
                idle_since = t
            elif saw_wait and wf < 0.02:
                # False start / "Too soon!" screen: click to restart round
                saw_wait = False
                self._until(time.perf_counter() + 0.18)
                self._tap(cx, cy)
                _, wait_frame, base_trig = wait_for_ready(1.5)
                idle_since = time.perf_counter()
                continue
            elif t - idle_since > (4.0 if not explicit and rounds == 0 else 15.0):
                break
            time.sleep(0.001)

        if not rounds:
            raise GameError("no reaction signal appeared — look at the screen to see if a Start button or different area is needed")
        avg = sum(times) / len(times)
        return Result(f"Done, {rounds} rounds. Average {avg:.0f} ms.", over=True,
                      notes={"rounds": rounds, "times_ms": [round(x, 1) for x in times]})


# -- 2048: what the tiles look like ------------------------------------------
class _Board:
    """Knows each tile by its colour. The numbers are read once; from then on the rules of the game say what each new colour is."""

    def __init__(self, cells: list[Box]) -> None:
        self.cells = cells
        self.looks: dict[int, np.ndarray] = {}  # value -> what its cell looks like
        self.calm: dict[str, tuple[np.ndarray, float]] = {}

    def _seen(self, a: np.ndarray) -> np.ndarray:
        """For every cell: the colour above the digits, then a coarse picture of the middle."""
        out = np.empty((16, 3 + 24), np.float32)
        for i, (x0, y0, x1, y1) in enumerate(self.cells):
            w, h = x1 - x0, y1 - y0
            band = a[y0 + int(h * 0.2):y0 + max(int(h * 0.2) + 2, int(h * 0.27)), x0 + int(w * 0.34):x0 + int(w * 0.66)].reshape(-1, 3)
            out[i, :3] = np.median(band, axis=0)
            mid = a[y0 + int(h * 0.3):y0 + int(h * 0.7), x0 + int(w * 0.14):x0 + int(w * 0.86)].astype(np.float32).mean(2)
            mh, mw = mid.shape[0] // 4, mid.shape[1] // 6
            out[i, 3:] = mid[:mh * 4, :mw * 6].reshape(4, mh, 6, mw).mean((1, 3)).ravel()
        return out

    def read(self, a: np.ndarray) -> list[int] | None:
        """The board from its digits and the colours known so far. None when a tile stays unknown."""
        s = self._seen(a)
        tiles: list[int | None] = [None] * 16
        for n in sight.numbers(a, least=9, sure=0.72):
            for i, (x0, y0, x1, y1) in enumerate(self.cells):
                if x0 < n.centre[0] < x1 and y0 < n.centre[1] < y1 and abs(n.centre[0] - (x0 + x1) / 2) < 0.2 * (x1 - x0):
                    if n.value >= 2 and n.value & (n.value - 1) == 0 and n.value <= 32768:
                        tiles[i] = n.value
        for i, (x0, y0, x1, y1) in enumerate(self.cells):
            if tiles[i] is None:
                known = min(self.looks, key=lambda v: np.abs(self.looks[v] - s[i]).max(), default=None)
                if known is not None and np.abs(self.looks[known] - s[i]).max() < 14:
                    tiles[i] = known
                    continue
                inner = a[y0 + int((y1 - y0) * 0.15):y1 - int((y1 - y0) * 0.15), x0 + int((x1 - x0) * 0.12):x1 - int((x1 - x0) * 0.12)]
                if (np.abs(inner.astype(np.int16) - np.median(inner.reshape(-1, 3), axis=0)).max(2) > 18).mean() < 0.01:
                    tiles[i] = 0
        if None in tiles or not any(tiles):
            return None
        empty = [s[i, :3] for i in range(16) if tiles[i] == 0]
        if empty and np.ptp(np.array(empty), axis=0).max() > 10:
            return None  # an even patch that is no empty cell
        for i, v in enumerate(tiles):
            self.looks[v] = s[i]
        return tiles  # type: ignore[return-value]

    def _is(self, s: np.ndarray, v: int, early: bool = False) -> bool:
        """`early`: the colour is enough when no other tile has it, so there is no need to wait until the tile has stopped growing."""
        off = np.abs(self.looks[v] - s)
        if off[:3].max() >= 7:
            return False
        return off[3:].max() < 26 or early and all(k == v or np.abs(o[:3] - self.looks[v][:3]).max() > 14 for k, o in self.looks.items())

    def settled(self, a: np.ndarray, want: list[int], alone: bool = False) -> list[int] | None:
        """The board, once it shows `want` and one new tile. `alone`: `want` and nothing else."""
        s = self._seen(a)
        new = None
        fresh: list[int] = []
        for i, v in enumerate(want):
            if v in self.looks:
                if self._is(s[i], v, early=v > 0):
                    continue
                if v or alone or new is not None:
                    return None
                new = i
            elif v:
                if any(self._is(s[i], k) for k in self.looks):
                    return None  # still the old tile
                fresh.append(i)
        if alone:
            return want if new is None else None
        if 0 not in self.looks:  # the board was full so far
            spare = [i for i, v in enumerate(want) if v == 0]
            like = [i for i in spare for v in (2, 4) if v in self.looks and self._is(s[i], v)]
            if len(like) != 1:
                return None
            new = like[0]
            for i in spare:
                if i != new:
                    self.looks[0] = s[i]
        if new is None:
            return None
        value = self._new(s[new])
        if value is None:
            return None
        if fresh:
            if not self._calm("fresh", s[fresh]):  # a colour never seen: not before it has stopped changing
                return None
            for i in fresh:
                self.looks[want[i]] = s[i]
        out = list(want)
        out[new] = value
        return out

    def _calm(self, what: str, s: np.ndarray, for_s: float = 0.05) -> bool:
        """This has looked the same for a few pictures of the game."""
        now, (was, since) = time.perf_counter(), self.calm.get(what, (None, 0.0))
        if was is None or was.shape != s.shape or np.abs(was - s).max() > 2:
            self.calm[what] = (s.copy(), now)
            return False
        return now - since >= for_s

    def _new(self, s: np.ndarray) -> int | None:
        """2 or 4, as soon as the colour gives it away, even while the tile is still growing."""
        if 2 in self.looks and self._is(s, 2):
            return 2
        if 4 in self.looks and self._is(s, 4):
            return 4
        if 2 in self.looks and 4 in self.looks and 0 in self.looks:
            off = s[:3] - self.looks[0][:3]
            ways = [self.looks[v][:3] - self.looks[0][:3] for v in (2, 4)]
            like = [float(off @ w) / max(1e-6, float(np.linalg.norm(off) * np.linalg.norm(w))) for w in ways]
            k = like[1] > like[0]
            if np.linalg.norm(off) > 0.5 * np.linalg.norm(ways[k]) and like[k] > 0.994 and like[k] - like[not k] > 0.012:
                return (2, 4)[k]
        if 2 in self.looks and 4 not in self.looks and 0 in self.looks:
            # the first 4: an even tile of another colour, neither empty nor a 2 on its way
            way, off = self.looks[2][:3] - self.looks[0][:3], s[:3] - self.looks[0][:3]
            if np.abs(off).max() > 12 and self._calm("new", s) and (
                    off @ way < 0.985 * np.linalg.norm(off) * np.linalg.norm(way) or np.abs(s[3:] - self.looks[2][3:]).max() > 26):
                self.looks[4] = s.copy()
                return 4
        if 2 not in self.looks and np.abs(s[:3] - self.looks[0][:3]).max() > 12 and self._calm("new", s):
            self.looks[2] = s.copy()
            return 2
        return None


# -- targets: what counts as one ---------------------------------------------
@dataclass
class _Target:
    shape: Shape
    x: float
    y: float
    at: float
    since: float
    path: list = field(default_factory=list)  # (when, x, y) of the last few places
    vx: float = 0.0
    vy: float = 0.0
    lead: float = 0.0
    tried: int = 0
    tried_at: float = 0.0
    wait: float = 0.09

    @property
    def speed(self) -> float:
        return abs(self.vx) + abs(self.vy)


def _follow(old: list[_Target], shapes: list[Shape], t: float) -> list[_Target]:
    """Which shape is which from the picture before, and how fast it moves."""
    out, free = [], list(old)
    for s in shapes:
        x, y = s.centre
        near, best = None, 1e9
        for o in free:
            dt = t - o.at
            d = abs(o.x + o.vx * dt - x) + abs(o.y + o.vy * dt - y)
            if d < best and d < max(20, 0.8 * (s.w + s.h)) and 0.5 < (s.w * s.h) / max(1, o.shape.w * o.shape.h) < 2:
                near, best = o, d
        if near is None:
            out.append(_Target(s, x, y, t, t, [(t, x, y)]))
            continue
        free.remove(near)
        dt = max(1e-3, t - near.at)
        near.path = near.path[-3:]
        if abs(x - near.x) + abs(y - near.y) < 0.6 and dt < 0.02:  # the same frame of the game again
            near.shape = s
            out.append(near)
            continue
        if (x - near.x) * near.vx < -1 or (y - near.y) * near.vy < -1:
            near.path = near.path[-1:]  # it has turned round
        near.path.append((t, x, y))
        t0, px, py = near.path[0]
        near.vx, near.vy = (x - px) / max(1e-3, t - t0), (y - py) / max(1e-3, t - t0)
        near.shape, near.x, near.y, near.at = s, x, y, t
        out.append(near)
    return out


def _inside(s: Shape, mask: np.ndarray, usual: list[tuple[int, int]] = [], tried: int = 0) -> tuple[float, float]:  # noqa: B006 - only read
    """A point that surely belongs to it: the middle, unless the shape is hollow or bent there. Two that overlap look like one that is
    larger than `usual`: then the middle of the one at its left end, or at its right end the next time."""
    x, y = s.centre
    x0, y0, x1, y1 = s.box
    part = mask[y0:y1, x0:x1]
    if usual:
        w, h = (sorted(u[i] for u in usual)[len(usual) // 2] for i in (0, 1))
        if s.w > 1.3 * w or s.h > 1.3 * h:
            wide = s.w * h >= s.h * w
            line = part if wide else part.T
            at = min(line.shape[1] - 1, (w if wide else h) // 2)
            at = line.shape[1] - 1 - at if tried % 2 else at
            on = np.flatnonzero(line[:, at])
            if len(on):
                mid = float(on[len(on) // 2])
                return (x0 + at, y0 + mid) if wide else (x0 + mid, y0 + at)
    cy, cx = min(part.shape[0] - 1, int(y - y0)), min(part.shape[1] - 1, int(x - x0))
    if part[cy, cx] or part[cy, :cx].any() and part[cy, cx:].any() and part[:cy, cx].any() and part[cy:, cx].any():  # a ring counts
        return x, y
    ys, xs = np.nonzero(part)
    k = int(((xs - cx) ** 2 + (ys - cy) ** 2).argmin())
    return x0 + float(xs[k]), y0 + float(ys[k])


class _Finder:
    """Where the targets are in a picture."""

    def __init__(self, spec: Spec, grab, until, w: int, h: int) -> None:
        self.step = 2 if w * h > 150_000 else 1  # every second pixel is plenty for a large area
        self.spec, self.least = spec, max(30, w * h // 40000) // self.step ** 2
        self.whole = w * h // self.step ** 2
        self.thresh = 34
        self.blocked = False
        self.back: np.ndarray | None = None
        if spec.colour:
            return
        colour, share = sight.main_colour(grab(spec.box))
        if share > 0.40:
            self.back = np.array(colour, np.int16)
        else:  # a busy background: what it looks like without the things that move
            shots = []
            for _ in range(9):
                shots.append(grab(spec.box))
                until(time.perf_counter() + 0.06)
            self.back = np.median(np.stack([s[::self.step, ::self.step] for s in shots]), axis=0).astype(np.int16)

    def recalibrate(self, a: np.ndarray, threshold: int | None = None) -> None:
        """Re-sample the background when theme, level, or contrast changes."""
        if threshold is not None:
            self.thresh = threshold
        if self.spec.colour:
            return
        colour, share = sight.main_colour(a)
        self.back = np.array(colour, np.int16) if share > 0.40 else a[::self.step, ::self.step].astype(np.int16)

    def __call__(self, a: np.ndarray) -> tuple[list[Shape], np.ndarray]:
        s, k = self.spec, self.step
        a_ds = a[::k, ::k]
        mask = sight.like(a_ds, s.colour) if s.colour else np.abs(a_ds.astype(np.int16) - self.back).max(2) > self.thresh
        if not s.colour and mask.mean() > 0.65:
            new_col, new_share = sight.main_colour(a)
            if new_share > 0.45:
                self.back = np.array(new_col, np.int16)
                mask = np.abs(a_ds.astype(np.int16) - self.back).max(2) > self.thresh
        if s.avoid:
            mask &= ~sight.like(a_ds, s.avoid)
        raw = sight.blobs(mask, self.least)
        self.blocked = not s.colour and (float(mask.mean()) > 0.25 or any(b.area >= 0.20 * self.whole for b in raw))
        found = [b for b in raw if (s.colour or b.area < 0.25 * self.whole) and min(b.w, b.h) * k >= 6 and max(b.w, b.h) < 12 * min(b.w, b.h)]
        found.sort(key=lambda b: -b.w * b.h)
        out: list[Shape] = []
        for b in found:  # the rings of a bull's eye are one target
            if not any(o.box[0] <= b.box[0] and o.box[1] <= b.box[1] and o.box[2] >= b.box[2] and o.box[3] >= b.box[3] and
                       abs(o.centre[0] - b.centre[0]) < 0.25 * o.w and abs(o.centre[1] - b.centre[1]) < 0.25 * o.h for o in out):
                out.append(b)
        if k > 1:
            mask = mask.repeat(k, 0).repeat(k, 1)
            for b in out:
                b.box, b.area = tuple(v * k for v in b.box), b.area * k * k
        return out, mask


# -- numbers -----------------------------------------------------------------
def in_order(a: np.ndarray) -> list[tuple[int, int, int]]:
    """The numbers that belong to one game, 1 2 3 and so on: (value, x, y). What stands around it (a score, a clock) is left out."""
    got = sight.numbers(a, sure=0.62)
    if len(got) < 2:
        return [(n.value, *n.centre) for n in got if n.sure >= 0.8]
    tall = [n.box[3] - n.box[1] for n in got]
    # the height most of them share
    usual = max(tall, key=lambda t: (sum(abs(t - o) <= 0.12 * t + 1 for o in tall), t))
    got = [n for n, t in zip(got, tall) if abs(t - usual) <= 0.16 * usual + 1]
    by: dict[int, list[sight.Number]] = {}
    for n in got:
        by.setdefault(n.value, []).append(n)
    best: list[int] = []
    for v in sorted(by):
        run, miss, last = [], 0, v
        for k in range(v, v + 400):
            if k in by:
                run.append(k)
                last, miss = k, 0
            else:
                miss += 1
                if miss > 2:
                    break
        run = [k for k in run if k <= last]
        if len(run) > len(best):
            best = run
    if len(best) < 2:
        return []
    out = {k: max(by[k], key=lambda n: n.sure) for k in best}
    lost = [k for k in range(best[0], best[-1] + 1) if k not in out]
    spare = [n for n in got if all(n is not o for o in out.values())]
    if best[0] == 2 and spare:
        lost.insert(0, 1)
    if lost:  # a digit was misread: whoever is left over must be it
        for k in lost:
            fits = [(sum(float(g[int(d)]) for g, d in zip(n.glyphs, str(k))) / len(n.glyphs), i) for i, n in enumerate(spare) if len(n.glyphs) == len(str(k))]
            if not fits or max(fits)[0] < 0.45:
                return []
            out[k] = spare.pop(max(fits)[1])
    if statistics.median(n.sure for n in out.values()) < 0.7:
        return []
    return [(k, *out[k].centre) for k in sorted(out)]
