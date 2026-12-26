"""The best move in 2048: looks a few moves ahead over every tile that could appear. A board is four rows of 16 bits, four bits a tile."""

from __future__ import annotations

import random
from functools import lru_cache

Board = tuple[int, int, int, int]
KEYS = ("left", "right", "up", "down")
AHEAD = 6  # empty cells looked at when there are more


@lru_cache(1)
def _tables() -> tuple[list[int], list[int], list[float]]:
    """For every possible row: the row after moving left, after moving right, and how good it is. Takes about half a second, once."""
    left, good = [0] * 65536, [0.0] * 65536
    for v in range(65536):
        r = [v >> 12 & 15, v >> 8 & 15, v >> 4 & 15, v & 15]
        merges = prev = same = 0
        for x in r:
            if x:
                if prev == x:
                    same += 1
                elif same:
                    merges, same = merges + 1 + same, 0
                prev = x
        merges += 1 + same if same else 0
        fall = rise = 0
        for a, b in zip(r, r[1:]):
            if a > b:
                fall += a ** 4 - b ** 4
            else:
                rise += b ** 4 - a ** 4
        good[v] = 200000 + 270 * r.count(0) + 700 * merges - 47 * min(fall, rise) - 11 * sum(x ** 3.5 for x in r)
        q, o = [x for x in r if x], []
        while q:
            if len(q) > 1 and q[0] == q[1] and q[0] < 15:
                o.append(q[0] + 1)
                q = q[2:]
            else:
                o.append(q.pop(0))
        o += [0] * (4 - len(o))
        left[v] = o[0] << 12 | o[1] << 8 | o[2] << 4 | o[3]

    def back(v: int) -> int:
        return (v & 15) << 12 | (v & 240) << 4 | (v >> 4 & 240) | v >> 12
    turned = [back(v) for v in range(65536)]
    return left, [turned[left[turned[v]]] for v in range(65536)], good


def _turn(b: Board) -> Board:
    a, c, d, e = b
    return ((a >> 12) << 12 | (c >> 12) << 8 | (d >> 12) << 4 | e >> 12,
            (a >> 8 & 15) << 12 | (c >> 8 & 15) << 8 | (d >> 8 & 15) << 4 | e >> 8 & 15,
            (a >> 4 & 15) << 12 | (c >> 4 & 15) << 8 | (d >> 4 & 15) << 4 | e >> 4 & 15,
            (a & 15) << 12 | (c & 15) << 8 | (d & 15) << 4 | e & 15)


def _moves(b: Board) -> list[tuple[int, Board]]:
    left, right, _ = _tables()
    t, out = _turn(b), []
    for n, x, f in ((0, b, left), (1, b, right), (2, t, left), (3, t, right)):
        y = (f[x[0]], f[x[1]], f[x[2]], f[x[3]])
        if y != x:
            out.append((n, y if n < 2 else _turn(y)))
    return out


def _worth(b: Board) -> float:
    good = _tables()[2]
    t = _turn(b)
    return good[b[0]] + good[b[1]] + good[b[2]] + good[b[3]] + good[t[0]] + good[t[1]] + good[t[2]] + good[t[3]]


def _empty(b: Board) -> list[tuple[int, int]]:
    return [(i, s) for i in range(4) for s in (12, 8, 4, 0) if not b[i] >> s & 15]


def _expect(b: Board, depth: int, rnd: random.Random) -> float:
    cells = _empty(b)
    if len(cells) > AHEAD:
        cells = rnd.sample(cells, AHEAD)
    total = 0.0
    for i, s in cells:
        for v, p in ((1, 0.9), (2, 0.1)):
            m = _moves(b[:i] + (b[i] | v << s,) + b[i + 1:])
            if m:
                total += p * max(_worth(y) if depth <= 1 else _expect(y, depth - 1, rnd) for _, y in m)
    return total / len(cells)


def pack(tiles: list[int]) -> Board:
    """16 values, row by row, 0 for empty."""
    e = [v.bit_length() - 1 if v else 0 for v in tiles]
    return tuple(e[r] << 12 | e[r + 1] << 8 | e[r + 2] << 4 | e[r + 3] for r in (0, 4, 8, 12))  # type: ignore[return-value]


def unpack(b: Board) -> list[int]:
    return [1 << x if (x := row >> s & 15) else 0 for row in b for s in (12, 8, 4, 0)]


_rnd = random.Random(1)


def best(tiles: list[int]) -> tuple[str, list[int]] | None:
    """The key to press and the board right after it, before the new tile. None when no move is left."""
    m = _moves(b := pack(tiles))
    if not m:
        return None
    depth = 2 if len(_empty(b)) < 3 else 1
    n, after = m[0] if len(m) == 1 else max(m, key=lambda y: _expect(y[1], depth, _rnd))
    return KEYS[n], unpack(after)
