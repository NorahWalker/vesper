"""The see-through window over each screen that shows Vesper's ink. Clicks go through it, and screenshots do not see it."""

from __future__ import annotations

import ctypes
import math
import time
from ctypes import wintypes

import mss
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from .ink import Item
from .theme import floating, hide_from_capture, user32

GREEN = "#3ddc84"
SHADE = QColor(4, 9, 26)


def _ease(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return 1 - (1 - t) ** 3


def _shade(alpha: float) -> QColor:
    c = QColor(SHADE)
    c.setAlphaF(alpha)
    return c


def _font(i: Item, px: float) -> QFont:
    f = QFont()
    f.setFamilies(([i.font] if i.font else []) + ["Segoe UI Variable Display", "Segoe UI"])
    f.setPixelSize(max(6, round(px)))
    f.setWeight(QFont.DemiBold)
    return f


def _light(colour: str) -> bool:
    c = QColor(colour)
    return 0.3 * c.redF() + 0.59 * c.greenF() + 0.11 * c.blueF() > 0.3


def _write(p: QPainter, f: QFont, x: float, base: float, text: str, colour: str, alpha: float = 1.0) -> None:
    """Letters that can be read on any background: a soft dark edge around light ones, a light one around dark ones."""
    path = QPainterPath()
    path.addText(QPointF(x, base), f, text)
    edge = _shade(0.0) if _light(colour) else QColor(255, 255, 255)
    for wide, a in ((0.30, 0.13), (0.18, 0.22), (0.09, 0.5)):
        edge.setAlphaF(a * alpha)
        p.strokePath(path, QPen(edge, f.pixelSize() * wide, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    ink = QColor(colour)
    ink.setAlphaF(alpha)
    p.fillPath(path, ink)


def _wrapped(lines: list[str], m: QFontMetricsF, most: float) -> list[str]:
    out: list[str] = []
    for line in lines:
        now = ""
        for w in line.split():
            if now and m.horizontalAdvance(f"{now} {w}") > most:
                out.append(now)
                now = w
            else:
                now = f"{now} {w}".strip()
        out.append(now)
    return out


def _within(at: float, size: float, lo: float, hi: float) -> float:
    return max(lo, min(at, hi - size))


def paint(p: QPainter, i: Item, now: float, still: bool = False, room: QRectF = QRectF(-1e5, -1e5, 2e5, 2e5)) -> None:
    """Draws one item in the pixels of the desktop. `room`: the screen it has to stay on."""
    t = 1.0 if still else _ease((now - i.born) / 0.42)
    x, y = i.points[0]
    if i.kind in ("text", "label"):
        f = _font(i, i.size)
        m = QFontMetricsF(f)
        lines = _wrapped("\n".join(i.texts).split("\n"), m, room.width() * 0.86)
        wide = max(m.horizontalAdvance(s) for s in lines)
        high = m.height() * len(lines)
        x = _within(x - wide / 2, wide, room.left() + i.size, room.right() - i.size) + wide / 2
        top = _within(y - high / 2, high, room.top() + 8, room.bottom() - 8) + (1 - t) * i.size * 0.25
        if i.kind == "label":
            r = QRectF(x - wide / 2 - i.size * 0.6, top - i.size * 0.28, wide + i.size * 1.2, high + i.size * 0.56)
            back = _shade(0.80 * t)
            p.setPen(QPen(QColor(255, 255, 255, int(60 * t)), max(1.0, i.size * 0.05)))
            p.setBrush(back)
            p.drawRoundedRect(r, min(r.height() / 2, i.size), min(r.height() / 2, i.size))
        for n, s in enumerate(lines):
            _write(p, f, x - m.horizontalAdvance(s) / 2, top + n * m.height() + m.ascent(), s, i.colour, t)
        return
    if i.kind == "list":
        f = _font(i, i.size)
        m = QFontMetricsF(f)
        step, box = m.height() * 1.42, i.size * 0.86
        wide = max(m.horizontalAdvance(s) for s in i.texts) + box + i.size * 2.1
        high = step * len(i.texts) + i.size * 1.1
        x, y = _within(x, wide, room.left() + 8, room.right() - 8), _within(y, high, room.top() + 8, room.bottom() - 8)
        back = QRectF(x, y, wide, high)
        p.setPen(QPen(QColor(255, 255, 255, int(46 * t)), max(1.0, i.size * 0.05)))
        p.setBrush(_shade(0.80 * t))
        p.drawRoundedRect(back, i.size * 0.8, i.size * 0.8)
        for n, s in enumerate(i.texts):
            each = 1.0 if still else _ease((now - i.born - 0.07 * n) / 0.4)
            row = y + i.size * 0.55 + n * step
            r = QRectF(x + i.size * 0.75, row + (step - box) / 2, box, box)
            done = n + 1 in i.ticked
            edge = QColor(GREEN if done else "#8ea2cc")
            edge.setAlphaF(each)
            p.setPen(QPen(edge, i.size * 0.085))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r, box * 0.28, box * 0.28)
            if done:
                k = 1.0 if still else _ease((now - i.ticked_at) / 0.35)
                a, b, c = (QPointF(r.x() + box * u, r.y() + box * v) for u, v in ((0.22, 0.54), (0.43, 0.75), (0.92, 0.12)))
                tick = QPainterPath(a)
                tick.lineTo(a + (b - a) * min(1.0, k / 0.4))
                if k > 0.4:
                    tick.lineTo(b + (c - b) * ((k - 0.4) / 0.6))
                p.setPen(QPen(QColor(GREEN), i.size * 0.16, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawPath(tick)
            ink = QColor("#93a3c4" if done else i.colour if _light(i.colour) else "#ffffff")
            ink.setAlphaF(each)
            p.setPen(ink)
            p.setFont(f)
            p.drawText(QPointF(x + i.size * 1.35 + box, row + (step - m.height()) / 2 + m.ascent()), s)
        return
    pen = max(2.0, i.size)
    path = QPainterPath()
    if i.kind in ("box", "circle"):
        r = QRectF(QPointF(*i.points[0]), QPointF(*i.points[1])).normalized()
        path.addEllipse(r) if i.kind == "circle" else path.addRoundedRect(r, min(12.0, r.height() / 4), min(12.0, r.height() / 4))
    else:
        path.moveTo(QPointF(*i.points[0]))
        for q in i.points[1:]:
            path.lineTo(QPointF(*q))
    part = path
    if t < 1:  # it is drawn, not just there
        part = QPainterPath(path.pointAtPercent(0))
        for k in range(1, 41):
            part.lineTo(path.pointAtPercent(min(1.0, t * k / 40)))
    if i.kind == "arrow":
        tip, back = part.currentPosition(), QPointF(*i.points[-2])
        a = math.atan2(tip.y() - back.y(), tip.x() - back.x())
        for side in (2.62, -2.62):
            part.moveTo(tip)
            part.lineTo(tip + QPointF(math.cos(a + side), math.sin(a + side)) * (pen * 3.2 + 9))
    p.setBrush(Qt.NoBrush)
    edge = _shade(0.35) if _light(i.colour) else QColor(255, 255, 255, 110)
    p.strokePath(part, QPen(edge, pen + 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.strokePath(part, QPen(QColor(i.colour), pen, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))


def _cover(w: QWidget, rect: tuple[int, int, int, int]) -> None:
    """Exactly over a screen, in physical pixels whatever the display scale: topmost, not activated."""
    h, r = ctypes.c_void_p(int(w.winId())), wintypes.RECT()
    for _ in range(3):  # a window that goes over to another screen is given its old size again
        user32.SetWindowPos(h, ctypes.c_void_p(-1), *rect, 0x0010)
        user32.GetWindowRect(h, ctypes.byref(r))
        if (r.left, r.top, r.right - r.left, r.bottom - r.top) == rect:
            return


class Pane(QWidget):
    """One screen's worth of glass."""

    def __init__(self, rect: tuple[int, int, int, int]) -> None:
        super().__init__()
        self.rect_ = rect  # physical left, top, width, height
        self.items: list[Item] = []
        floating(self)
        self.setWindowFlag(Qt.WindowTransparentForInput, True)
        hide_from_capture(self)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        k = self.devicePixelRatioF()
        p.scale(1 / k, 1 / k)
        p.translate(-self.rect_[0], -self.rect_[1])
        now = time.monotonic()
        for i in self.items:
            paint(p, i, now, room=QRectF(*self.rect_))


class Glass:
    def __init__(self) -> None:
        self.panes: list[Pane] = []
        self.timer = QTimer(interval=16)
        self.timer.timeout.connect(self._tick)
        self.until = 0.0

    def put(self, items: list[Item]) -> None:
        """Show exactly these."""
        with mss.mss() as s:
            rects = [(m["left"], m["top"], m["width"], m["height"]) for m in s.monitors[1:]]
        if [p.rect_ for p in self.panes] != rects:
            for p in self.panes:
                p.close()
            self.panes = [Pane(r) for r in rects]
        for p in self.panes:
            x, y, w, h = p.rect_
            p.items = [i for i in items if any(x <= a < x + w and y <= b < y + h for a, b in i.points)]
            if p.items and not p.isVisible():
                p.resize(8, 8)
                p.show()
            if p.items:
                _cover(p, p.rect_)
            elif p.isVisible():
                p.hide()
            p.update()
        self.until = time.monotonic() + 1.4
        self.timer.start()

    def _tick(self) -> None:
        for p in self.panes:
            if p.isVisible():
                p.update()
        if time.monotonic() > self.until:
            self.timer.stop()
