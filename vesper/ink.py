"""What Vesper writes and draws on the glass, over everything else on the screen: words, labels, arrows, checklists, sketches.

The mind writes one line per change:
    ink NAME text X Y "words" [color] [size N] [font "Name"]     ink NAME label X Y "words"
    ink NAME list X Y "one" "two"        ink NAME tick 2          ink NAME add "three"
    ink NAME arrow X1 Y1 X2 Y2           ink NAME line|path X Y X Y [X Y ...]
    ink NAME box X Y W H                 ink NAME circle X Y R
    ink NAME red | size 80 | bigger | smaller | move X Y | say "other words" | clear
    ink clear
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass, field, replace
from typing import Callable

COLOURS = {"white": "#ffffff", "red": "#ff4d5e", "orange": "#ff9d3c", "yellow": "#ffd84a", "green": "#3ddc84", "cyan": "#4fe3f0", "blue": "#4f8dff",
           "purple": "#a678ff", "pink": "#ff7ac0", "black": "#0b1020", "grey": "#a8b3c7", "gray": "#a8b3c7", "gold": "#e8c872"}
SHAPES = {"text": 1, "label": 1, "list": 1, "arrow": 2, "line": 2, "path": 2, "box": 2, "circle": 2}
MOST = 60


class BadInk(ValueError):
    pass


@dataclass(frozen=True)
class Item:
    """`points` are physical pixels of the whole desktop; for a circle and a box the second one is a corner of its frame."""

    name: str
    kind: str
    points: tuple[tuple[int, int], ...]
    texts: tuple[str, ...] = ()
    colour: str = "#ffffff"
    size: float = 40.0
    font: str = ""
    ticked: frozenset[int] = frozenset()
    born: float = field(default_factory=time.monotonic)
    ticked_at: float = 0.0


_WORD = re.compile(r'"(?:[^"\\]|\\.)*"|\S+')


def _words(line: str) -> list[str]:
    return _WORD.findall(line.replace("＠", "@"))


def _said(w: str) -> str:
    try:
        return str(json.loads(w, strict=False))
    except ValueError:
        return w.strip('"')


def _colour(w: str) -> str | None:
    w = w.lower()
    return COLOURS.get(w) or (w if re.fullmatch(r"#[0-9a-f]{6}", w) else None)


class Ink:
    """All that is on the glass now. Safe from any thread; `show` gets the whole list after every change."""

    def __init__(self, show: Callable[[list[Item]], None] = lambda items: None) -> None:
        self.items: dict[str, Item] = {}
        self.show, self.lock = show, threading.RLock()
        self.last, self.at = "", 0.0  # what was changed last, and when

    def _put(self, item: Item | None, name: str) -> None:
        if item is None:
            self.items.pop(name, None)
        else:
            self.items[name] = item
            while len(self.items) > MOST:
                self.items.pop(next(iter(self.items)))
            self.last = name
        self.at = time.monotonic()
        self.show(list(self.items.values()))

    def clear(self, name: str = "") -> bool:
        with self.lock:
            had = bool(self.items) and (not name or name in self.items)
            if name:
                self._put(None, name)
            else:
                self.items.clear()
                self._put(None, "")
            self.last = next(reversed(self.items), "")
            return had

    def recolour(self, name: str, colour: str) -> bool:
        with self.lock:
            if name not in self.items or not (c := _colour(colour)):
                return False
            self._put(replace(self.items[name], colour=c), name)
            return True

    def resize(self, name: str, by: float) -> bool:
        with self.lock:
            if name not in self.items:
                return False
            i = self.items[name]
            self._put(replace(i, size=min(400.0, max(9.0, i.size * by))), name)
            return True

    def do(self, line: str, place: Callable[[float, float, int | None], tuple[int, int]], scale: float = 1.0) -> None:
        """One change in the words above. `place` turns a point of the screenshot into one of the desktop, `scale` a length."""
        w = _words(line)
        if not w:
            raise BadInk("ink what?")
        if w[0].lower() == "clear" and len(w) == 1:
            self.clear()
            return
        if len(w) < 2:
            raise BadInk(f"ink {line}: expected a name and what to do with it")
        name, verb, rest = w[0].lower(), w[1].lower(), w[2:]
        with self.lock:
            now = self.items.get(name)
            if verb in SHAPES:
                self._put(self._new(name, verb, rest, place, scale, line), name)
                return
            if now is None:
                raise BadInk(f"there is no ink called {name!r}; on the screen: {', '.join(self.items) or 'nothing'}")
            self._put(self._changed(now, verb, rest, place, scale, line), name)

    def _numbers(self, rest: list[str], line: str) -> tuple[list[float], int | None, list[str]]:
        nums: list[float] = []
        while rest and re.fullmatch(r"-?\d+(?:\.\d+)?,?", rest[0]):
            nums.append(float(rest[0].rstrip(",")))
            rest = rest[1:]
        screen = None
        if rest and re.fullmatch(r"s[1-9]", rest[0], re.I):
            screen, rest = int(rest[0][1]), rest[1:]
        return nums, screen, rest

    def _new(self, name, kind, rest, place, scale, line) -> Item:
        nums, screen, rest = self._numbers(rest, line)
        if len(nums) < 2:
            raise BadInk(f"ink {line}: X Y is missing")
        if kind == "circle":
            if len(nums) != 3:
                raise BadInk(f"ink {line}: a circle needs X Y R")
            x, y, r = nums
            nums = [x - r, y - r, x + r, y + r]
        elif kind == "box":
            if len(nums) != 4:
                raise BadInk(f"ink {line}: a box needs X Y W H")
            nums = [nums[0], nums[1], nums[0] + nums[2], nums[1] + nums[3]]
        elif len(nums) % 2 or len(nums) < 2 * SHAPES[kind]:
            raise BadInk(f"ink {line}: the points are pairs of X Y")
        points = tuple(place(x, y, screen) for x, y in zip(nums[::2], nums[1::2]))
        texts, colour, size, face = [], "", 0.0, ""
        i = 0
        while i < len(rest):
            if rest[i].startswith('"'):
                texts.append(_said(rest[i]))
            elif rest[i].lower() in ("size", "font") and i + 1 < len(rest):
                if rest[i].lower() == "size":
                    size = self._size(rest[i + 1], line) * scale
                else:
                    face = _said(rest[i + 1])
                i += 1
            elif c := _colour(rest[i]):
                colour = c
            else:
                raise BadInk(f"ink {line}: what is {rest[i]!r}? Words belong in quotes")
            i += 1
        if kind in ("text", "label", "list") and not texts:
            raise BadInk(f"ink {line}: the words are missing")
        usual = {"text": 44, "label": 22, "list": 24}.get(kind, 4)
        return Item(name, kind, points, tuple(texts), colour or COLOURS["white" if texts else "cyan"], size or usual * scale, face)

    @staticmethod
    def _size(w: str, line: str) -> float:
        try:
            return min(400.0, max(2.0, float(w)))
        except ValueError:
            raise BadInk(f"ink {line}: size needs a number") from None

    def _changed(self, i: Item, verb, rest, place, scale, line) -> Item | None:
        if verb == "clear":
            return None
        if c := _colour(verb if verb not in ("color", "colour") else rest[0] if rest else ""):
            return replace(i, colour=c)
        if verb == "size" and rest:
            return replace(i, size=self._size(rest[0], line) * scale)
        if verb in ("bigger", "smaller"):
            return replace(i, size=min(400.0, max(9.0, i.size * (1.5 if verb == "bigger" else 1 / 1.5))))
        if verb == "font" and rest:
            return replace(i, font=_said(rest[0]))
        if verb == "move":
            nums, screen, _ = self._numbers(rest, line)
            if len(nums) == 2:
                x, y = place(*nums, screen)
                dx, dy = x - i.points[0][0], y - i.points[0][1]
                return replace(i, points=tuple((a + dx, b + dy) for a, b in i.points))
        if verb == "say" and rest:
            return replace(i, texts=tuple(_said(t) for t in rest), born=time.monotonic())
        if verb == "add" and rest and i.kind == "list":
            return replace(i, texts=i.texts + tuple(_said(t) for t in rest))
        if verb in ("tick", "untick") and rest and i.kind == "list":
            try:
                n = {int(r) for r in rest}
            except ValueError:
                n = {k + 1 for k, t in enumerate(i.texts) if t in {_said(r) for r in rest}}
            if not n or not n <= set(range(1, len(i.texts) + 1)):
                raise BadInk(f"ink {line}: the list has {len(i.texts)} entries")
            return replace(i, ticked=i.ticked | n if verb == "tick" else i.ticked - n, ticked_at=time.monotonic())
        raise BadInk(f"ink {line}: not understood")

    def told(self, where: Callable[[int, int], str]) -> str:
        """For the mind, which cannot see the glass in its pictures."""
        out = []
        with self.lock:
            for i in self.items.values():
                words = " ".join(f'"{t[:40]}"' + (" (ticked)" if n + 1 in i.ticked else "") for n, t in enumerate(i.texts[:12]))
                out.append(f"{i.name} {i.kind} at {where(*i.points[0])} {words}".rstrip())
        return "; ".join(out)
