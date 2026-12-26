"""Small pretend games, drawn 60 times a second as a browser would, to play against without a screen."""

from __future__ import annotations

import random
import time
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from vesper.games import solver

W, H = 800, 600


@lru_cache(64)
def font(size: int, name: str = "arialbd"):
    return ImageFont.truetype(f"C:/Windows/Fonts/{name}.ttf", size)


class World:
    """`tap` and `press` are Vesper's hands; `grab` its eyes. Both see and reach the game one frame late."""

    def __init__(self) -> None:
        self.taps: list[tuple[float, int, int]] = []
        self.keys: list[str] = []
        self.shot: tuple[int, np.ndarray] | None = None
        self.stopped = False

    # hands
    def begin(self): pass

    def check(self):
        from vesper.win.inputs import Stopped
        if self.stopped:
            raise Stopped()

    def tap(self, x, y, hold=0.008):
        self.taps.append((time.perf_counter(), x, y))
        self.clicked(x, y, time.perf_counter())
        time.sleep(hold)

    def press(self, key, times=1):
        time.sleep(0.012)
        self.keys.append(key)
        self.pressed(key, time.perf_counter())

    # eyes
    def grabber(self):
        def grab(box):
            n = int(time.perf_counter() * 60) - 1
            if self.shot is None or self.shot[0] != n:
                self.shot = (n, np.asarray(self.draw(n / 60)))
            time.sleep(0.003)
            return self.shot[1][box[1]:box[3], box[0]:box[2]]
        return grab

    def clicked(self, x, y, t): pass
    def pressed(self, key, t): pass
    def draw(self, t) -> Image.Image: raise NotImplementedError


COLOURS = {0: "#cdc1b4", 2: "#eee4da", 4: "#ede0c8", 8: "#f2b179", 16: "#f59563", 32: "#f67c5f", 64: "#f65e3b", 128: "#edcf72", 256: "#edcc61",
           512: "#edc850", 1024: "#edc53f", 2048: "#edc22e", 4096: "#3c3a32"}


class Game2048(World):
    """`slide`, `grow`: how long the animations take, in seconds; the original has 0.1 and 0.2."""

    def __init__(self, seed=1, slide=0.1, grow=0.2, tiles=None):
        super().__init__()
        self.rnd, self.slide, self.grow = random.Random(seed), slide, grow
        self.tiles = tiles or [0] * 16
        self.moved_at, self.old, self.fresh, self.merged = -9.0, list(self.tiles), set(), set()
        while tiles is None and sum(map(bool, self.tiles)) < 2:
            self._add()
        self.fresh.clear()

    def _add(self):
        i = self.rnd.choice([i for i, v in enumerate(self.tiles) if not v])
        self.tiles[i] = 2 if self.rnd.random() < 0.9 else 4
        self.fresh.add(i)

    def pressed(self, key, t):
        for n, b in solver._moves(solver.pack(self.tiles)):
            if solver.KEYS[n] == key:
                self.old, new = self.tiles, solver.unpack(b)
                self.merged = {i for i in range(16) if new[i] and new[i] not in (self.old[i],) and new.count(new[i]) != self.old.count(new[i])}
                self.tiles, self.fresh, self.moved_at = new, set(), t
                self._add()

    @lru_cache(256)
    def _tile(self, v: int) -> Image.Image:
        img = Image.new("RGB", (107, 107), COLOURS.get(v, "#3c3a32"))
        if v:
            size = 55 if v < 100 else 45 if v < 1000 else 35
            ImageDraw.Draw(img).text((53, 53), str(v), fill="#776e65" if v < 8 else "#f9f6f2", font=font(size), anchor="mm")
        return img

    def draw(self, t):
        img = Image.new("RGB", (W, H), "#faf8ef")
        d = ImageDraw.Draw(img)
        d.text((150, 30), "2048", fill="#776e65", font=font(60), anchor="mm")
        d.rounded_rectangle((100, 80, 600, 580), 6, fill="#bbada0")
        age = t - self.moved_at
        for i in range(16):
            x, y = 115 + i % 4 * 121, 95 + i // 4 * 121
            img.paste(self._tile(0), (x, y))
        for i in range(16):
            x, y = 115 + i % 4 * 121, 95 + i // 4 * 121
            if age < self.slide > 0:  # on their way: the old picture, pushed a little
                if self.old[i]:
                    img.paste(self._tile(self.old[i]), (x + int(30 * age / self.slide), y))
                continue
            k = min(1.0, (age - self.slide) / self.grow) if self.grow and i in self.fresh | self.merged else 1.0
            if self.tiles[i] and k > 0.02:
                tile = self._tile(self.tiles[i])
                if k < 1:  # a new tile fades in while it grows; a merged one jumps out a little too far
                    grown = i in self.fresh
                    s = max(2, int(107 * (k if grown else min(1.2, 2.4 * k) if k < 0.5 else 1.4 - 0.4 * k)))
                    small = tile.resize((s, s))
                    at = (x + (107 - s) // 2, y + (107 - s) // 2)
                    img.paste(Image.blend(img.crop((*at, at[0] + s, at[1] + s)), small, k) if grown else small, at)
                else:
                    img.paste(tile, (x, y))
        return img


class Range(World):
    """Round targets that vanish when hit. `speed`: pixels a second; `live`: how many at a time; `life`: seconds until one leaves by itself."""

    def __init__(self, live=1, speed=0.0, life=0.0, radius=22, seed=3, decoys=0, total=10 ** 9):
        super().__init__()
        self.rnd, self.speed, self.life, self.r, self.total = random.Random(seed), speed, life, radius, total
        self.hits = self.misses = self.gone = self.wrong = 0
        self.things = [self._new(time.perf_counter()) for _ in range(live)]
        self.decoys = [self._new(time.perf_counter()) for _ in range(decoys)]

    def _new(self, t):
        a = self.rnd.random() * 6.283
        return [self.rnd.uniform(60, W - 60), self.rnd.uniform(100, H - 60), self.speed * np.cos(a), self.speed * np.sin(a), t]

    def _at(self, o, t):
        def bounce(p, v, lo, hi):
            q = (p + v * (t - o[4]) - lo) % (2 * (hi - lo))
            return lo + (q if q < hi - lo else 2 * (hi - lo) - q)
        return bounce(o[0], o[2], 40, W - 40), bounce(o[1], o[3], 80, H - 40)

    def clicked(self, x, y, t):
        for o in list(self.things):
            ox, oy = self._at(o, t)
            if (ox - x) ** 2 + (oy - y) ** 2 <= self.r ** 2:
                self.things.remove(o)
                self.hits += 1
                if self.hits + len(self.things) < self.total:
                    self.things.append(self._new(t))
                return
        self.misses += 1
        self.wrong += any((self._at(o, t)[0] - x) ** 2 + (self._at(o, t)[1] - y) ** 2 <= self.r ** 2 for o in self.decoys)

    def draw(self, t):
        for i, o in enumerate(self.things):
            if self.life and t - o[4] > self.life:
                self.things[i] = self._new(t)
                self.gone += 1
        img = Image.new("RGB", (W, H), "#2b87d1")
        d = ImageDraw.Draw(img)
        d.text((400, 30), f"Remaining {30 - self.hits % 30}", fill="white", font=font(28), anchor="mm")
        for o in self.decoys:
            x, y = self._at(o, t)
            d.ellipse((x - self.r, y - self.r, x + self.r, y + self.r), fill="#1fae4b")
        for o in self.things:
            x, y = self._at(o, t)
            for k, c in ((1, "#e02020"), (0.66, "white"), (0.33, "#e02020")):
                d.ellipse((x - self.r * k, y - self.r * k, x + self.r * k, y + self.r * k), fill=c)
        return img


class Sequence(World):
    """Tiles light up one after another; the player repeats them, and the row gets one longer."""

    def __init__(self, on=0.4, off=0.15, seed=5, last=8):
        super().__init__()
        self.rnd, self.on, self.off, self.last = random.Random(seed), on, off, last
        self.row, self.round, self.lost = [], 0, False
        self.click = (-9.0, 0)
        self._next(time.perf_counter() + 0.5)

    def _next(self, t):
        self.row.append(self.rnd.randrange(9))
        self.shown_from, self.given = t, 0

    def clicked(self, x, y, t):
        c, r = (x - 220) // 125, (y - 140) // 125
        if not (0 <= c < 3 and 0 <= r < 3) or self.lost or t < self.shown_from + len(self.row) * (self.on + self.off) - self.off:
            return
        n = r * 3 + c
        self.click = (t, n)
        if n != self.row[self.given]:
            self.lost = True
            return
        self.given += 1
        if self.given == len(self.row):
            self.round += 1
            if self.round < self.last:
                self._next(t + 0.8)

    def draw(self, t):
        img = Image.new("RGB", (W, H), "#2b87d1")
        d = ImageDraw.Draw(img)
        d.text((400, 60), f"Level: {self.round + 1}", fill="white", font=font(34), anchor="mm")
        k = (t - self.shown_from) / (self.on + self.off)
        lit = self.row[int(k)] if 0 <= k < len(self.row) and (k % 1) * (self.on + self.off) < self.on else None
        for n in range(9):
            x, y = 220 + n % 3 * 125, 140 + n // 3 * 125
            own = t - self.click[0] < 0.2 and self.click[1] == n
            d.rounded_rectangle((x, y, x + 112, y + 112), 10, fill="white" if n == lit or own else "#2573c1")
        return img


class Numbers(World):
    """Tiles 1 to n in random places. `hide`: they vanish when clicked; `rounds`: then a bigger board comes."""

    def __init__(self, n=25, hide=True, rounds=1, seed=7, face="arialbd"):
        super().__init__()
        self.rnd, self.n, self.hide, self.rounds, self.face = random.Random(seed), n, hide, rounds, face
        self.round, self.wrong = 0, 0
        self._deal()

    def _deal(self):
        spots = [(x, y) for x in range(8) for y in range(6)]
        self.at = dict(enumerate(self.rnd.sample(spots, self.n), 1))
        self.next = 1

    def clicked(self, x, y, t):
        for v, (c, r) in self.at.items():
            if 40 + c * 90 <= x < 120 + c * 90 and 60 + r * 88 <= y < 138 + r * 88 and v >= self.next:
                if v == self.next:
                    self.next += 1
                    if self.next > self.n:
                        self.round += 1
                        if self.round < self.rounds:
                            self.n += 1
                            self._deal()
                else:
                    self.wrong += 1

    def draw(self, t):
        img = Image.new("RGB", (W, H), "#f4f6fb")
        d = ImageDraw.Draw(img)
        d.text((700, 28), f"Score {self.round * 7}", fill="#223", font=font(22), anchor="mm")
        for v, (c, r) in self.at.items():
            if self.hide and v < self.next:
                continue
            x, y = 40 + c * 90, 60 + r * 88
            d.rounded_rectangle((x, y, x + 80, y + 78), 8, fill="white", outline="#2b87d1", width=3)
            d.text((x + 40, y + 39), str(v), fill="#223344", font=font(38, self.face), anchor="mm")
        return img


class ReactionTest(World):
    """Human Benchmark style reaction time test: start (blue) -> wait (red) -> go (green/custom) -> result -> repeat."""

    def __init__(self, rounds=5, delays=None, trigger_hex="#4bdb6a", wait_hex="#ce2636", force_too_soon_once=False):
        super().__init__()
        self.total_rounds = rounds
        self.delays = list(delays or [0.18, 0.22, 0.16, 0.25, 0.20])
        self.trigger_hex = trigger_hex
        self.wait_hex = wait_hex
        self.force_too_soon_once = force_too_soon_once
        self.state = "start"  # start | wait | go | result | too_soon | done
        self.round = 0
        self.early_clicks = 0
        self.reaction_times_ms = []
        self.state_at = 0.0
        self.go_at = 0.0

    def _next_wait(self, t):
        self.state = "wait"
        self.state_at = t
        delay = self.delays[self.round % len(self.delays)]
        self.go_at = t + delay

    def clicked(self, x, y, t):
        if self.state == "done":
            return
        if self.state == "start":
            self._next_wait(t)
        elif self.state == "wait":
            if t >= self.go_at and not self.force_too_soon_once:
                # Transitioned right as clicked
                self.reaction_times_ms.append((t - self.go_at) * 1000.0)
                self.round += 1
                self.state = "done" if self.round >= self.total_rounds else "result"
                self.state_at = t
            else:
                self.early_clicks += 1
                self.state = "too_soon"
                self.state_at = t
        elif self.state == "go":
            self.reaction_times_ms.append((t - self.go_at) * 1000.0)
            self.round += 1
            self.state = "done" if self.round >= self.total_rounds else "result"
            self.state_at = t
        elif self.state in ("result", "too_soon"):
            self._next_wait(t)

    def draw(self, t):
        if self.state == "wait" and t >= self.go_at:
            if self.force_too_soon_once:
                self.force_too_soon_once = False
                self.state = "too_soon"
                self.state_at = t
            else:
                self.state = "go"
        bg = {
            "start": "#2b87d1",
            "wait": self.wait_hex,
            "go": self.trigger_hex,
            "result": "#2b87d1",
            "too_soon": "#2b87d1",
            "done": "#2b87d1",
        }[self.state]
        img = Image.new("RGB", (W, H), bg)
        d = ImageDraw.Draw(img)
        msg = {
            "start": "Reaction Time Test\nClick anywhere to start",
            "wait": "Wait for green...",
            "go": "Click!",
            "result": f"{int(self.reaction_times_ms[-1]) if self.reaction_times_ms else 20} ms\nClick to keep going",
            "too_soon": "Too soon!\nClick to try again",
            "done": f"Average {sum(self.reaction_times_ms)/max(1,len(self.reaction_times_ms)):.0f} ms",
        }[self.state]
        d.text((W // 2, H // 2), msg, fill="white", font=font(34), anchor="mm", align="center")
        return img


class RespawnRange(World):
    """30-target aim trainer that can respawn targets at the exact same coordinates."""

    def __init__(self, spots, target_hex="#e63946", bg_hex="#1d3557", radius=28):
        super().__init__()
        self.spots = list(spots)
        self.idx = 0
        self.target_hex = target_hex
        self.bg_hex = bg_hex
        self.r = radius
        self.hits = 0
        self.misses = 0

    def clicked(self, x, y, t):
        if self.idx >= len(self.spots):
            return
        tx, ty = self.spots[self.idx]
        if (x - tx) ** 2 + (y - ty) ** 2 <= (self.r + 3) ** 2:
            self.hits += 1
            self.idx += 1
        else:
            self.misses += 1

    def draw(self, t):
        img = Image.new("RGB", (W, H), self.bg_hex)
        d = ImageDraw.Draw(img)
        if self.idx < len(self.spots):
            tx, ty = self.spots[self.idx]
            d.ellipse((tx - self.r, ty - self.r, tx + self.r, ty + self.r), fill=self.target_hex)
        return img


class HumanBenchmarkAim(World):
    """Exact visual replica of Human Benchmark Aim Trainer: white navbar, #2b87d1 banner, 'Remaining N', mute icon, translucent bullseyes."""

    def __init__(self, total=30, seed=19):
        super().__init__()
        rnd = random.Random(seed)
        self.total = total
        self.remaining = total
        self.hits = 0
        self.chrome_clicks = 0
        self.r = 28
        # Include positions near the top counter and near the bottom-left mute icon
        self.spots = [(325, 365), (400, 120), (235, 410)] + [
            (rnd.randint(95, W - 95), rnd.randint(105, H - 55)) for _ in range(max(0, total - 3))
        ]
        self.idx = 0

    def clicked(self, x, y, t):
        if y < 44 or (150 <= x <= 210 and 430 <= y <= 475):
            self.chrome_clicks += 1
            return
        if self.idx >= len(self.spots):
            return
        tx, ty = self.spots[self.idx]
        if (x - tx) ** 2 + (y - ty) ** 2 <= (self.r + 4) ** 2:
            self.hits += 1
            self.remaining -= 1
            self.idx += 1

    def draw(self, t):
        img = Image.new("RGB", (W, H), "#2b87d1")
        d = ImageDraw.Draw(img)
        # White top navbar
        d.rectangle((0, 0, W, 36), fill="#ffffff")
        d.text((165, 18), "HUMAN BENCHMARK", fill="#111111", font=font(13), anchor="mm")
        d.text((290, 18), "DASHBOARD", fill="#111111", font=font(13), anchor="mm")
        d.text((590, 18), "SIGN UP", fill="#111111", font=font(13), anchor="mm")
        d.text((665, 18), "LOGIN", fill="#111111", font=font(13), anchor="mm")
        # Remaining counter
        d.text((400, 62), f"Remaining  {self.remaining}", fill="#cde4f7", font=font(20), anchor="mm")
        # Bottom-left mute speaker icon
        d.polygon([(170, 452), (178, 452), (186, 444), (186, 464), (178, 456), (170, 456)], fill="#63a8e0")
        d.line((191, 449, 198, 459), fill="#63a8e0", width=2)
        d.line((198, 449, 191, 459), fill="#63a8e0", width=2)
        # Translucent bullseye target
        if self.idx < len(self.spots):
            tx, ty = self.spots[self.idx]
            d.ellipse((tx - 28, ty - 28, tx + 28, ty + 28), fill="#94c3e8", outline="#ffffff", width=2)
            d.ellipse((tx - 18, ty - 18, tx + 18, ty + 18), outline="#ffffff", width=2)
            d.ellipse((tx - 8, ty - 8, tx + 8, ty + 8), outline="#ffffff", width=2)
            d.line((tx - 28, ty, tx + 28, ty), fill="#ffffff", width=1)
            d.line((tx, ty - 28, tx, ty + 28), fill="#ffffff", width=1)
        return img


class DarkModeAimWeb(World):
    """Dark #111418 canvas with light browser top bar + right sidebar + cyan/orange targets + score HUD."""

    def __init__(self, total=15, seed=23):
        super().__init__()
        rnd = random.Random(seed)
        self.spots = [(rnd.randint(70, 560), rnd.randint(90, 440)) for _ in range(total)]
        self.idx = 0
        self.hits = 0
        self.hud_clicks = 0
        self.r = 22

    def clicked(self, x, y, t):
        if y < 44 or x > 620:
            self.hud_clicks += 1
            return
        if self.idx >= len(self.spots):
            return
        tx, ty = self.spots[self.idx]
        if (x - tx) ** 2 + (y - ty) ** 2 <= (self.r + 4) ** 2:
            self.hits += 1
            self.idx += 1

    def draw(self, t):
        img = Image.new("RGB", (W, H), "#111418")
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, W, 38), fill="#f3f5f8")
        d.text((120, 19), "AIMLAB WEB", fill="#111111", font=font(13), anchor="mm")
        d.rectangle((625, 38, W, H), fill="#1b2230")
        d.text((710, 90), f"Score: {self.hits}", fill="#9bb0d3", font=font(18), anchor="mm")
        if self.idx < len(self.spots):
            tx, ty = self.spots[self.idx]
            col = "#00e5ff" if self.idx % 2 == 0 else "#ff9e2c"
            d.ellipse((tx - self.r, ty - self.r, tx + self.r, ty + self.r), fill=col)
        return img


class GridCanvasAim(World):
    """Textured grid background with a 'Start' button that must be clicked before moving targets + green decoys appear."""

    def __init__(self):
        super().__init__()
        self.started = False
        self.hits = 0
        self.wrong = 0
        self.start_box = (330, 210, 470, 268)
        self.targets = [(180, 150, 220, 0), (500, 320, -210, 120)]
        self.decoys = [(140, 360, 120, -80)]

    def _pos(self, item, t):
        x0, y0, vx, vy = item
        x = 60 + abs(((x0 + vx * t) % 1300) - 650)
        y = 70 + abs(((y0 + vy * t) % 680) - 340)
        return x, y

    def clicked(self, x, y, t):
        if not self.started:
            sx0, sy0, sx1, sy1 = self.start_box
            if sx0 <= x <= sx1 and sy0 <= y <= sy1:
                self.started = True
            return
        for i, item in enumerate(list(self.targets)):
            tx, ty = self._pos(item, t)
            if (x - tx) ** 2 + (y - ty) ** 2 <= 28 ** 2:
                self.hits += 1
                self.targets[i] = ((tx + 170) % 600 + 80, (ty + 110) % 300 + 90, -item[2], item[3] or 90)
                return
        for item in self.decoys:
            dx, dy = self._pos(item, t)
            if (x - dx) ** 2 + (y - dy) ** 2 <= 28 ** 2:
                self.wrong += 1

    def draw(self, t):
        img = Image.new("RGB", (W, H), "#1e2736")
        d = ImageDraw.Draw(img)
        for gx in range(0, W, 40):
            d.line((gx, 0, gx, H), fill="#263144", width=1)
        for gy in range(0, H, 40):
            d.line((0, gy, W, gy), fill="#263144", width=1)
        if not self.started:
            d.rounded_rectangle(self.start_box, 10, fill="#3b82f6")
            d.text((400, 239), "Start", fill="#ffffff", font=font(28), anchor="mm")
            return img
        for item in self.targets:
            tx, ty = self._pos(item, t)
            d.ellipse((tx - 24, ty - 24, tx + 24, ty + 24), fill="#ff6b35")
        for item in self.decoys:
            dx, dy = self._pos(item, t)
            d.ellipse((dx - 24, dy - 24, dx + 24, dy + 24), fill="#2ecc71")
        return img


class ThemeShiftAim(World):
    """Background shifts mid-game from #1a2639 to #3b1d4a after 5 hits."""

    def __init__(self, total=12):
        super().__init__()
        rnd = random.Random(31)
        self.spots = [(rnd.randint(90, W - 90), rnd.randint(90, H - 90)) for _ in range(total)]
        self.idx = 0
        self.hits = 0
        self.r = 25

    def clicked(self, x, y, t):
        if self.idx >= len(self.spots):
            return
        tx, ty = self.spots[self.idx]
        if (x - tx) ** 2 + (y - ty) ** 2 <= (self.r + 4) ** 2:
            self.hits += 1
            self.idx += 1

    def draw(self, t):
        bg = "#1a2639" if self.hits < 5 else "#3b1d4a"
        img = Image.new("RGB", (W, H), bg)
        d = ImageDraw.Draw(img)
        if self.idx < len(self.spots):
            tx, ty = self.spots[self.idx]
            d.ellipse((tx - self.r, ty - self.r, tx + self.r, ty + self.r), fill="#f9c74f")
        return img


class PopupInterruptedAim(World):
    """After 3 hits, an unrelated modal popup covers the game and blocks target clicks."""

    def __init__(self):
        super().__init__()
        self.spots = [(200, 200), (550, 180), (350, 340), (420, 240)]
        self.idx = 0
        self.hits = 0
        self.popup = False

    def clicked(self, x, y, t):
        if self.popup or self.idx >= len(self.spots):
            return
        tx, ty = self.spots[self.idx]
        if (x - tx) ** 2 + (y - ty) ** 2 <= 28 ** 2:
            self.hits += 1
            self.idx += 1
            if self.hits >= 3:
                self.popup = True

    def draw(self, t):
        img = Image.new("RGB", (W, H), "#16202c")
        d = ImageDraw.Draw(img)
        if not self.popup and self.idx < len(self.spots):
            tx, ty = self.spots[self.idx]
            d.ellipse((tx - 24, ty - 24, tx + 24, ty + 24), fill="#e63946")
        if self.popup:
            d.rounded_rectangle((180, 110, 620, 370), 14, fill="#ffffff", outline="#334155", width=3)
            d.text((400, 180), "Session Paused", fill="#0f172a", font=font(26), anchor="mm")
            d.rounded_rectangle((330, 260, 470, 310), 8, fill="#2563eb")
            d.text((400, 285), "Resume", fill="#ffffff", font=font(20), anchor="mm")
        return img


class GenericFlashReaction(World):
    """Non-green/non-red reaction website: dark #22252a -> bright white #ffffff flash, 3 rounds, ends on 'Try again'."""

    def __init__(self, rounds=3, delays=None):
        super().__init__()
        self.total_rounds = rounds
        self.delays = list(delays or [0.18, 0.22, 0.16])
        self.state = "start"  # start | wait | go | result | done
        self.round = 0
        self.early_clicks = 0
        self.go_at = 0.0
        self.times = []

    def _begin_wait(self, t):
        self.state = "wait"
        self.go_at = t + self.delays[self.round % len(self.delays)]

    def clicked(self, x, y, t):
        if self.state == "done":
            return
        if self.state == "start":
            self._begin_wait(t)
        elif self.state == "wait":
            if t >= self.go_at:
                self.times.append((t - self.go_at) * 1000.0)
                self.round += 1
                self.state = "done" if self.round >= self.total_rounds else "result"
            else:
                self.early_clicks += 1
        elif self.state == "go":
            self.times.append((t - self.go_at) * 1000.0)
            self.round += 1
            self.state = "done" if self.round >= self.total_rounds else "result"
        elif self.state == "result":
            self._begin_wait(t)

    def draw(self, t):
        if self.state == "wait" and t >= self.go_at:
            self.state = "go"
        bg = {"start": "#2b303a", "wait": "#22252a", "go": "#ffffff", "result": "#2b303a", "done": "#2b303a"}[self.state]
        fg = "#111111" if self.state == "go" else "#f8fafc"
        img = Image.new("RGB", (W, H), bg)
        d = ImageDraw.Draw(img)
        msg = {
            "start": "Flash Reflex\nClick to start",
            "wait": "Wait for the flash...",
            "go": "NOW!",
            "result": f"{int(self.times[-1]) if self.times else 15} ms\nClick for next",
            "done": "All done\nTry again",
        }[self.state]
        d.text((W // 2, H // 2), msg, fill=fg, font=font(32), anchor="mm", align="center")
        return img


class SmallCircleReaction(World):
    """Dark screen where only a small central circle (~10% area) turns from red to green, with an off-center 'Start' button."""

    def __init__(self, rounds=3):
        super().__init__()
        self.total_rounds = rounds
        self.state = "start"
        self.round = 0
        self.early_clicks = 0
        self.go_at = 0.0
        self.start_box = (110, 350, 250, 410)

    def _begin_wait(self, t):
        self.state = "wait"
        self.go_at = t + 0.16

    def clicked(self, x, y, t):
        if self.state == "done":
            return
        if self.state == "start":
            sx0, sy0, sx1, sy1 = self.start_box
            if sx0 <= x <= sx1 and sy0 <= y <= sy1:
                self._begin_wait(t)
        elif self.state == "wait":
            if t >= self.go_at:
                self.round += 1
                self.state = "done" if self.round >= self.total_rounds else "result"
            else:
                self.early_clicks += 1
        elif self.state == "go":
            self.round += 1
            self.state = "done" if self.round >= self.total_rounds else "result"
        elif self.state == "result":
            self._begin_wait(t)

    def draw(self, t):
        if self.state == "wait" and t >= self.go_at:
            self.state = "go"
        img = Image.new("RGB", (W, H), "#141821")
        d = ImageDraw.Draw(img)
        if self.state == "start":
            d.rounded_rectangle(self.start_box, 10, fill="#2563eb")
            d.text((180, 380), "Start", fill="white", font=font(24), anchor="mm")
        elif self.state in ("wait", "go"):
            col = "#ef4444" if self.state == "wait" else "#22c55e"
            # Small central circle (~10% of 800x480 = 38400 px -> radius ~110px)
            d.ellipse((400 - 110, 240 - 110, 400 + 110, 240 + 110), fill=col)
        else:
            d.text((400, 240), "Click to keep going" if self.state == "result" else "Try again", fill="white", font=font(28), anchor="mm")
        return img
