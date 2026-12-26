"""Adaptive step settle: returns immediately once the screen goes quiet.

Ported from Freefall `brain/settle.py`: ignores blinking text carets and
pre-existing busy areas (videos/tickers) so a playing video never stalls
settle up to the hard timeout.
"""

from __future__ import annotations

import time
from typing import Callable, Iterable

from PIL import Image, ImageDraw

from .ring import CARET_H, CARET_W, ChangeGate


def _mask_busy(img: Image.Image, busy_rects: Iterable[list[int]], scale_xy: tuple[float, float]) -> Image.Image:
    rects = list(busy_rects)
    if not rects:
        return img
    out = img.copy()
    d = ImageDraw.Draw(out)
    sx, sy = scale_xy
    for x, y, w, h in rects:
        d.rectangle((int(x * sx), int(y * sy), int((x + w) * sx), int((y + h) * sy)), fill=0)
    return out


def adaptive_settle(
    grab_thumb: Callable[[], Image.Image],
    check: Callable[[], None] = lambda: None,
    timeout: float = 1.2,
    quiet: float = 0.10,
    poll_s: float = 0.02,
    pre_busy_rects: Iterable[list[int]] = (),
    base_size: tuple[int, int] = (1568, 882),
) -> float:
    """Wait until the screen stops changing (excluding carets and pre-busy areas)."""
    t0 = time.monotonic()
    end = t0 + max(0.02, timeout)
    busy = list(pre_busy_rects)
    gate = ChangeGate(threshold=0.8, heartbeat_s=timeout + 1.0)
    prev = grab_thumb()
    sx = prev.width / max(1, base_size[0])
    sy = prev.height / max(1, base_size[1])
    gate.check(_mask_busy(prev, busy, (sx, sy)), t0)
    still_since = t0
    while True:
        now = time.monotonic()
        if now >= end:
            return now - t0
        time.sleep(min(poll_s, max(0.0, end - now)))
        check()
        cur = grab_thumb()
        masked = _mask_busy(cur, busy, (cur.width / max(1, base_size[0]), cur.height / max(1, base_size[1])))
        _, changed, _ = gate.check(masked, time.monotonic())
        if changed and gate.rect:
            # Also ignore tiny caret-sized changes at thumbnail scale
            if gate.rect[2] <= max(2, int(CARET_W * sx) + 1) and gate.rect[3] <= max(4, int(CARET_H * sy) + 2):
                changed = False
        now = time.monotonic()
        if changed:
            still_since = now
        elif now - still_since >= quiet:
            return now - t0
