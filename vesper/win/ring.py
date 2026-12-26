"""Freefall-style ChangeGate and bounded active FrameRing for Windows.

Captures only while active (mic on or thinking) so idle CPU usage stays at 0%.
Filters identical frames, caret blinks (<= 4x48 px), and tracks pre-busy
regions (videos, tickers) so UIA caching and settle never stall unnecessarily.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageStat

from . import windows

log = logging.getLogger("emma.ring")

THUMB = (160, 90)
CELL = 4
LOCAL_PER_THRESHOLD = 4.0
CARET_W = 4
CARET_H = 48


def diff_score(a: Image.Image | None, b: Image.Image) -> float:
    """Mean pixel difference between two gray thumbnails, 0..255."""
    if a is None:
        return 255.0
    return float(ImageStat.Stat(ImageChops.difference(a, b)).mean[0])


def moved_rect(a: Image.Image, b: Image.Image, level: float) -> list[int] | None:
    """[x, y, w, h] around pixels where gray `b` differs from `a` by > `level`."""
    box = ImageChops.difference(a, b).point(lambda v: 255 if v > level else 0).getbbox()
    return None if box is None else [box[0], box[1], box[2] - box[0], box[3] - box[1]]


class ChangeGate:
    """Three-tier screen change detector ported from Freefall `capture/gate.py`."""

    def __init__(self, threshold: float = 1.5, heartbeat_s: float = 2.0) -> None:
        self.threshold = threshold
        self.heartbeat_s = heartbeat_s
        self.last_thumb: Image.Image | None = None
        self.last_kept_t: float | None = None
        self.rect: list[int] = []
        self._last_gray: Image.Image | None = None
        self._last_bytes: bytes | None = None
        self._last_cells: Image.Image | None = None

    def check(self, img: Image.Image, t: float) -> tuple[bool, bool, float]:
        """Return (keep, changed, score)."""
        gray = img.convert("L")
        raw = gray.tobytes()
        th: Image.Image | None = None
        cells: Image.Image | None = None
        rect: list[int] = []
        same_size = self._last_gray is not None and self._last_gray.size == gray.size
        if same_size and self.threshold > 0 and raw == self._last_bytes:
            score, changed = 0.0, False
        else:
            th = gray.resize(THUMB, Image.Resampling.BILINEAR)
            score = diff_score(self.last_thumb, th)
            changed = score >= self.threshold or not same_size
            local = LOCAL_PER_THRESHOLD * self.threshold
            if changed:
                full = [0, 0, gray.width, gray.height]
                if not same_size:
                    rect = full
                else:
                    rect = moved_rect(self._last_gray, gray, local) or ([] if raw == self._last_bytes else full)
            elif same_size:
                if self._last_cells is None:
                    self._last_cells = self._last_gray.reduce(CELL)
                cells = gray.reduce(CELL)
                if ImageChops.difference(self._last_cells, cells).getextrema()[1] > local:
                    r = moved_rect(self._last_gray, gray, local)
                    caret = r is not None and r[2] <= CARET_W and r[3] <= CARET_H
                    changed = not caret
                    rect = r or []
        heartbeat = self.last_kept_t is None or (t - self.last_kept_t) >= self.heartbeat_s
        keep = changed or heartbeat
        if keep:
            if th is not None:
                self.last_thumb = th
                self._last_gray, self._last_bytes, self._last_cells = gray, raw, cells
            self.last_kept_t = t
        self.rect = rect if changed else []
        return keep, changed, score


@dataclass
class RingFrame:
    at: float
    image: Image.Image
    full: Image.Image
    origin: tuple[int, int]
    scale: float
    screen: int
    mon: dict
    hwnd: int
    changed: bool
    rect: list[int]
    gen: int


class FrameRing:
    """Bounded background capture ring active only while listening or thinking."""

    def __init__(self, eyes, fps: float = 6.0, maxlen: int = 8) -> None:
        self.eyes = eyes
        self.interval = 1.0 / max(1.0, fps)
        self.frames: deque[RingFrame] = deque(maxlen=maxlen)
        self.gate = ChangeGate()
        self.change_gen = 0
        self._busy_rects: deque[list[int]] = deque(maxlen=6)
        self._lock = threading.Lock()
        self._active = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="vesper-frame-ring", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._active.set()
        if self._thread and self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.5)

    def set_active(self, on: bool) -> None:
        if on:
            self.start()
            self._active.set()
        else:
            self._active.clear()

    def latest(self, max_age_s: float = 0.35, hwnd: int | None = None) -> RingFrame | None:
        now = time.monotonic()
        with self._lock:
            if not self.frames:
                return None
            f = self.frames[-1]
            if now - f.at > max_age_s:
                return None
            if hwnd is not None and f.hwnd != hwnd:
                return None
            return f

    def busy_rects(self) -> list[list[int]]:
        """Regions that changed repeatedly in recent idle captures (videos, tickers)."""
        with self._lock:
            rects = list(self._busy_rects)
        if len(rects) < 2:
            return []
        out: list[list[int]] = []
        for r in rects:
            if r and r[2] * r[3] < 400_000 and r not in out:
                out.append(r)
        return out

    def _run(self) -> None:
        windows.dpi_aware_thread()
        while not self._stop.is_set():
            if not self._active.is_set():
                self._active.wait(0.5)
                continue
            t0 = time.monotonic()
            try:
                win = windows.foreground()
                mon = self.eyes._monitor(win)
                full = self.eyes._grab(mon)
                self.eyes._mask(full, mon)
                from .screen import MAX_EDGE

                scale = max(1.0, max(full.size) / MAX_EDGE)
                img = full.resize((round(full.width / scale), round(full.height / scale)),
                                  Image.Resampling.BICUBIC, reducing_gap=2.0) if scale > 1 else full
                keep, changed, _ = self.gate.check(img, t0)
                if changed:
                    self.change_gen += 1
                    if self.gate.rect:
                        with self._lock:
                            self._busy_rects.append(self.gate.rect)
                if keep or not self.frames:
                    sct_mons = self.eyes._local.sct.monitors[1:]
                    idx = sct_mons.index(mon) + 1 if mon in sct_mons else 1
                    rf = RingFrame(
                        at=t0, image=img, full=full, origin=(mon["left"], mon["top"]),
                        scale=scale, screen=idx, mon=dict(mon),
                        hwnd=win.hwnd if win else 0, changed=changed,
                        rect=list(self.gate.rect), gen=self.change_gen,
                    )
                    with self._lock:
                        self.frames.append(rf)
            except Exception:  # noqa: BLE001 - capture hiccup must never kill ring thread
                pass
            elapsed = time.monotonic() - t0
            wait = max(0.01, self.interval - elapsed)
            self._stop.wait(wait)
