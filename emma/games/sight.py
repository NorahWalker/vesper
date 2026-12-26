"""Eyes for games: finds coloured shapes, numbers and boards in a picture within milliseconds. No model, only arithmetic."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageDraw, ImageFont

Box = tuple[int, int, int, int]


@dataclass
class Shape:
    box: Box
    area: int
    colour: tuple[int, int, int] = (0, 0, 0)
    id: int = 0

    @property
    def w(self) -> int:
        return self.box[2] - self.box[0]

    @property
    def h(self) -> int:
        return self.box[3] - self.box[1]

    @property
    def centre(self) -> tuple[float, float]:
        return (self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2


def _join(n: int, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Which of n pieces belong together, given pairs that touch: the smallest member of the group, for each."""
    root = np.arange(n)
    while len(u):
        a, b = root[u], root[v]
        low = np.minimum(a, b)
        np.minimum.at(root, a, low)
        np.minimum.at(root, b, low)
        while True:
            up = root[root]
            if (up == root).all():
                break
            root = up
        apart = root[u] != root[v]
        u, v = u[apart], v[apart]
    return root


def _label(starts: np.ndarray, down: np.ndarray, keep: np.ndarray | None = None):
    """Runs of pixels in each row, joined where they touch the row below. Returns (label of every pixel, label, row, from, to of every run)."""
    h, w = starts.shape
    run = (np.cumsum(starts.ravel()) - 1).reshape(h, w)
    n = int(run[-1, -1]) + 1
    u, v = run[:-1][down], run[1:][down]
    if len(u):
        new = np.ones(len(u), bool)
        new[1:] = (u[1:] != u[:-1]) | (v[1:] != v[:-1])
        u, v = u[new], v[new]
    root = _join(n, u, v)
    at = np.flatnonzero(starts.ravel())
    row, x0 = np.divmod(at, w)
    x1 = x0 + np.diff(np.append(at, h * w))
    return root[run], root, row, x0, x1


def _shapes(root, row, x0, x1, colours, least: int, wanted: np.ndarray | None = None) -> list[Shape]:
    n = len(root)
    size = x1 - x0
    area = np.bincount(root, size, n).astype(int)
    big = area >= least
    if wanted is not None:
        big &= np.bincount(root, wanted, n) > 0
    ids = np.flatnonzero(big)
    if not len(ids):
        return []
    lo_x, hi_x, lo_y, hi_y = np.full(n, 1 << 30), np.zeros(n, int), np.full(n, 1 << 30), np.zeros(n, int)
    np.minimum.at(lo_x, root, x0)
    np.maximum.at(hi_x, root, x1)
    np.minimum.at(lo_y, root, row)
    np.maximum.at(hi_y, root, row + 1)
    tone = [np.bincount(root, size * colours[:, c], n) for c in range(3)] if colours is not None else None
    return [Shape((int(lo_x[i]), int(lo_y[i]), int(hi_x[i]), int(hi_y[i])), int(area[i]),
                  tuple(int(t[i] / area[i]) for t in tone) if tone else (0, 0, 0), int(i)) for i in ids]


def zones(a: np.ndarray, tol: int = 12, least: int = 12) -> tuple[list[Shape], np.ndarray]:
    """Every patch of even colour, and which patch each pixel is in."""
    b = a.astype(np.int16)
    h, w = b.shape[:2]
    starts = np.ones((h, w), bool)
    starts[:, 1:] = np.abs(b[:, 1:] - b[:, :-1]).max(2) > tol
    down = np.abs(b[1:] - b[:-1]).max(2) <= tol
    pixels, root, row, x0, x1 = _label(starts, down)
    return _shapes(root, row, x0, x1, b[row, (x0 + x1) // 2], least), pixels


def blobs(mask: np.ndarray, least: int = 6) -> list[Shape]:
    """The separate patches of True."""
    starts = np.ones(mask.shape, bool)
    starts[:, 1:] = mask[:, 1:] != mask[:, :-1]
    _, root, row, x0, x1 = _label(starts, mask[1:] & mask[:-1])
    return _shapes(root, row, x0, x1, None, least, mask[row, x0].astype(float))


# -- colours -----------------------------------------------------------------
_HUES = {"red": (345, 15), "orange": (15, 42), "yellow": (42, 70), "green": (70, 165), "cyan": (165, 195), "blue": (195, 255), "purple": (255, 295), "pink": (295, 345)}
COLOURS = (*_HUES, "white", "black", "grey")


def like(a: np.ndarray, colour: str) -> np.ndarray:
    """Where a picture has this colour: a name, or #rrggbb."""
    b = a.astype(np.int16)
    if colour.startswith("#"):
        want = np.array([int(colour[i:i + 2], 16) for i in (1, 3, 5)], np.int16)
        return np.abs(b - want).max(2) < 40
    hi, lo = b.max(2), b.min(2)
    span = hi - lo
    if colour == "white":
        return (lo > 200) & (span < 30)
    if colour == "black":
        return hi < 50
    if colour == "grey":
        return (span < 25) & (hi >= 50) & (lo <= 200)
    r, g, bl = b[..., 0], b[..., 1], b[..., 2]
    s = np.maximum(span, 1)
    hue = np.where(hi == r, (60 * (g - bl) / s) % 360, np.where(hi == g, 120 + 60 * (bl - r) / s, 240 + 60 * (r - g) / s))
    x0, x1 = _HUES[colour]
    return (span > 60) & (hi > 80) & ((hue >= x0) | (hue < x1) if x0 > x1 else (hue >= x0) & (hue < x1))


def main_colour(a: np.ndarray) -> tuple[tuple[int, int, int], float]:
    """The commonest colour and how much of the picture it fills."""
    p = a[::4, ::4].reshape(-1, 3)
    k = (p >> 3).astype(np.int32)
    k = k[:, 0] << 10 | k[:, 1] << 5 | k[:, 2]
    n = np.bincount(k, minlength=1 << 15)
    best = int(n.argmax())
    colour = np.median(p[k == best], axis=0)
    near = np.abs(p.astype(np.int16) - colour).max(1) < 24
    return tuple(int(c) for c in colour), float(near.mean())


# -- digits ------------------------------------------------------------------
GW, GH = 24, 28
_FONTS = ("arial", "arialbd", "segoeui", "segoeuib", "seguisb", "verdana", "verdanab", "tahoma", "tahomabd", "calibri", "calibrib", "consola", "consolab", "trebuc", "trebucbd",
          "bahnschrift", "impact", "georgia", "georgiab", "times", "timesbd", "comic", "comicbd", "cour", "courbd", "GOTHIC", "GOTHICB", "framd", "corbel", "candara", "ariblk")


def _norm(soft: np.ndarray) -> np.ndarray:
    """A glyph (0..1) in a fixed frame, its proportions kept, ready to compare."""
    h, w = soft.shape
    nw = max(1, min(GW, round(w * GH / h)))
    img = Image.fromarray((np.clip(soft, 0, 1) * 255).astype(np.uint8)).resize((nw, GH), Image.Resampling.BOX if h > GH else Image.Resampling.BILINEAR)
    out = np.zeros((GH, GW), np.float32)
    x = (GW - nw) // 2
    out[:, x:x + nw] = np.asarray(img, np.float32) / 255
    out -= out.mean()
    return (out / (np.linalg.norm(out) or 1)).ravel()


def _trim(soft: np.ndarray) -> np.ndarray:
    ys, xs = np.flatnonzero(soft.max(1) > 0.5), np.flatnonzero(soft.max(0) > 0.5)
    return soft[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1] if len(ys) and len(xs) else soft


def _drawn(path: Path) -> np.ndarray | None:
    """The ten digits of one font."""
    try:
        font = ImageFont.truetype(str(path), 48)
        rows = []
        for d in range(10):
            img = Image.new("L", (96, 96))
            ImageDraw.Draw(img).text((48, 48), str(d), fill=255, font=font, anchor="mm")
            a = np.asarray(img, np.float32) / 255
            if a.max() < 0.6:
                return None
            rows.append(_norm(_trim(a)))
        return np.array(rows)
    except (OSError, ValueError):
        return None


def _folders() -> list[Path]:
    return [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts", Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/Windows/Fonts"]


@lru_cache(1)
def _digits() -> tuple[np.ndarray, np.ndarray]:
    rows = [a for f in _FONTS if (a := _drawn(_folders()[0] / f"{f}.ttf")) is not None]
    if not rows:
        raise OSError("no fonts to compare digits with")
    return _learned or (np.concatenate(rows), np.tile(np.arange(10), len(rows)))


_learned: tuple[np.ndarray, np.ndarray] | None = None


def learn_fonts(skip: Callable[[str], bool] = lambda name: False, seconds: float = 20.0) -> int:
    """Knows digits in every other font of this PC too, as long as they look like digits. Once, in the background; the result is kept."""
    global _learned
    _digits.cache_clear()
    _learned = None
    rows, names = _digits()
    more, end = [rows], time.perf_counter() + seconds
    for p in sorted(p for f in _folders() if f.is_dir() for p in f.glob("*.[to]tf")):
        if time.perf_counter() > end:
            break
        if p.stem.lower() in {f.lower() for f in _FONTS} or skip(p.stem) or (a := _drawn(p)) is None:
            continue
        s = a @ rows.T
        if (names[s.argmax(1)] == np.arange(10)).sum() >= 8 and np.median(s.max(1)) > 0.75:  # not a font of symbols
            if max((a * b).sum(1).min() for b in more[1:][-12:] or [-a]) < 0.985:  # nor the same one in another cut
                more.append(a)
        time.sleep(0.001)
    out = np.concatenate(more)
    _learned = (out, np.tile(np.arange(10), len(out) // 10))
    _digits.cache_clear()
    return len(out) // 10


def _scores(glyph: np.ndarray) -> np.ndarray:
    """How much a glyph looks like each digit."""
    rows, names = _digits()
    s = rows @ glyph
    return np.array([s[names == d].max() for d in range(10)])


def _apart(soft: np.ndarray) -> list[tuple[np.ndarray, int, int]]:
    """Digits of small bold print run into each other: cut where there is the least ink. (piece, from, width)"""
    h, w = soft.shape
    n = 2 if w / h < 1.7 else 3
    ink, cuts = soft.sum(0), [0]
    for k in range(1, n):
        lo, hi = int(w * (k / n - 0.11)), int(w * (k / n + 0.11)) + 1
        cuts.append(lo + int(ink[lo:hi].argmin()))
    cuts.append(w)
    return [(soft[:, a:b], a, b - a) for a, b in zip(cuts, cuts[1:]) if b - a > 1]


@dataclass
class Number:
    value: int
    box: Box
    sure: float
    glyphs: list  # the scores of each digit

    @property
    def centre(self) -> tuple[int, int]:
        return (self.box[0] + self.box[2]) // 2, (self.box[1] + self.box[3]) // 2


def numbers(a: np.ndarray, least: int = 11, most: int = 160, sure: float = 0.8) -> list[Number]:
    """The numbers in a picture. Digits must be an even colour on an even background, as in nearly every simple game."""
    h, w = a.shape[:2]
    found, pixels = zones(a, least=10)
    f = a.astype(np.float32)
    # Small print is all edges: there a digit is whatever is not one of the large even areas.
    large = np.zeros(int(pixels.max()) + 1, bool)
    large[[s.id for s in found if s.area >= 900]] = True
    small = [s for s in blobs(~large[pixels], 8) if s.h < 30]
    for s in small:
        s.id = -1
    glyphs = []
    for s in small + [s for s in found if s.h >= 24]:
        if not (least <= s.h <= most and 0.1 <= s.w / s.h <= (2.6 if s.id < 0 else 1.05)) or s.w < 2:
            continue
        x0, y0, x1, y1 = s.box
        if x0 < 2 or y0 < 2 or x1 > w - 2 or y1 > h - 2:
            continue
        rim = np.concatenate([f[y0 - 2, x0 - 2:x1 + 2], f[y1 + 1, x0 - 2:x1 + 2], f[y0 - 2:y1 + 2, x0 - 2], f[y0 - 2:y1 + 2, x1 + 1]])
        back = np.median(rim, axis=0)
        ink = np.array(s.colour, np.float32)
        if s.id < 0:
            inside = f[y0:y1, x0:x1].reshape(-1, 3)
            off = np.abs(inside - back).max(1)
            ink = np.median(inside[off >= 0.85 * off.max()], axis=0)
            s.colour = tuple(int(c) for c in ink)
        way = ink - back
        far = float(way @ way)
        if far < 40 ** 2 or (np.abs(rim - back).max(1) < 40).mean() < 0.6:
            continue
        soft = np.clip(((f[y0 - 1:y1 + 1, x0 - 1:x1 + 1] - back) @ way) / far, 0, 1)
        soft = _trim(soft)
        if soft.shape[0] < least:
            continue
        whole = soft.shape[1] / soft.shape[0] < 0.95
        parts = [(soft, 0, s.w)] if whole else _apart(soft)
        scored = [(_scores(_norm(_trim(p))), x, wide) for p, x, wide in parts]
        if not whole and (soft.mean() < 0.3 or min(sc.max() for sc, _, _ in scored) < 0.84):
            continue
        for sc, x, wide in scored:
            glyphs.append((Shape((x0 + x, y0, x0 + x + wide, y1), s.area, s.colour, s.id), sc, back))
    good = [g for g in glyphs if g[1].max() >= sure]

    def hole(g) -> bool:  # the inside of a 0, 6, 8 or 9 has the colour behind the digit
        x0, y0, x1, y1 = g[0].box
        return any(o is not g and o[0].box[0] < x0 and o[0].box[1] < y0 and o[0].box[2] > x1 and o[0].box[3] > y1 and np.abs(np.array(g[0].colour) - o[2]).max() < 40 for o in good)
    left = []
    for g in sorted((g for g in good if not hole(g)), key=lambda g: (g[0].box[0], -g[1].max())):
        b = g[0].box
        if not any(abs(b[0] - o[0].box[0]) < 4 and abs(b[1] - o[0].box[1]) < 4 and abs(b[2] - o[0].box[2]) < 4 for o in left[-6:]):  # found both ways
            left.append(g)
    out: list[list] = []
    for g in left:
        b = g[0].box
        for word in out:
            last = word[-1][0]
            q = last.box
            tall = max(last.h, g[0].h)
            if -0.15 * tall <= b[0] - q[2] < 0.42 * tall and min(b[3], q[3]) - max(b[1], q[1]) > 0.75 * tall and \
                    max(abs(p - r) for p, r in zip(last.colour, g[0].colour)) < 50:
                word.append(g)
                break
        else:
            out.append([g])
    return [Number(int("".join(str(int(g[1].argmax())) for g in word)),
                   (word[0][0].box[0], min(g[0].box[1] for g in word), word[-1][0].box[2], max(g[0].box[3] for g in word)),
                   float(min(g[1].max() for g in word)), [g[1] for g in word]) for word in out if len(word) <= 6]


# -- boards ------------------------------------------------------------------
def grid(a: np.ndarray, side: int = 4, enough: float = 0.7) -> list[Box] | None:
    """A board of side x side equal squares: the box of every cell, row by row."""
    if got := _squares(zones(a, least=400)[0], side, enough):
        return got
    # Cells with a shade of light on them are not even patches. Then they are what lies between lines of one colour.
    p = a[::3, ::3].reshape(-1, 3).astype(np.int32) >> 3
    n = np.bincount(p[:, 0] << 10 | p[:, 1] << 5 | p[:, 2], minlength=1 << 15)
    for k in np.argsort(n)[::-1][:14]:
        if n[k] < 0.004 * len(p):
            break
        line = np.array([k >> 10, k >> 5 & 31, k & 31]) * 8 + 4
        if got := _squares(blobs(np.abs(a.astype(np.int16) - line).max(2) > 13, 400), side, enough):
            return got
    return None


def _squares(found: list[Shape], side: int, enough: float) -> list[Box] | None:
    squares = [s for s in found if s.w >= 28 and 0.8 < s.w / s.h < 1.25 and s.area > 0.55 * s.w * s.h]
    best, best_n = None, enough * side * side - 1e-6
    for s in squares:
        same = [q for q in squares if abs(q.w - s.w) <= 0.1 * s.w + 2 and abs(q.h - s.h) <= 0.1 * s.h + 2]
        if len(same) < best_n:
            continue
        at = np.array([q.centre for q in same])
        x, y = s.centre
        for step in sorted({round(float(q[0] - x), 1) for q in at if s.w * 0.98 < q[0] - x < s.w * 1.45 and abs(q[1] - y) < 0.1 * s.h}):
            want = np.array([(x + c * step, y + r * step) for r in range(side) for c in range(side)])
            hit = np.abs(want[:, None] - at[None]).max(2) < 0.12 * s.w
            n = int(hit.any(1).sum())
            if n > best_n:
                best_n = n
                best = [(round(cx - s.w / 2), round(cy - s.h / 2), round(cx + s.w / 2), round(cy + s.h / 2)) for cx, cy in want]
    return best
