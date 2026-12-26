"""Vesper's dedicated Midnight Sapphire virtual cursor overlay.

Sits above all windows, lets clicks pass through, and is excluded from screenshots
so Vesper's vision never sees its own cursor.
"""

from __future__ import annotations

import ctypes
import math
import time
from collections import deque

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath,
                           QPen, QRadialGradient)
from PySide6.QtWidgets import QWidget

from .theme import DEEP, ICE, PALE, SAPPHIRE, TEAL, TEXT, click_through, color, floating, hide_from_capture, user32


class CursorOverlay(QWidget):
    """Floating Midnight Sapphire pointer with comet trail, click ripple, and assistant glass badge."""

    SIZE = 220
    HOT = 110  # widget-local tip coordinate (center of SIZE x SIZE)
    IDLE_S = 1.8

    def __init__(self) -> None:
        super().__init__()
        floating(self)
        self.setWindowFlag(Qt.WindowTransparentForInput, True)
        self.setFixedSize(self.SIZE, self.SIZE)
        hide_from_capture(self)
        click_through(self, True)

        self._x = 0
        self._y = 0
        self._state = "idle"
        self._active = False
        self._opacity = 0.0
        self._last_at = 0.0
        self._click_at = -10.0
        self._trail: deque[tuple[float, int, int]] = deque(maxlen=8)

        self._font = QFont()
        self._font.setFamilies(["Segoe UI Variable Text", "Segoe UI"])
        self._font.setPixelSize(11)
        self._font.setWeight(QFont.DemiBold)
        self._label = "Vesper"

        self._timer = QTimer(self, interval=16)
        self._timer.timeout.connect(self._tick)

    def set_label(self, name: str) -> None:
        clean = (name or "Vesper").strip()[:16]
        if clean != self._label:
            self._label = clean
            if self.isVisible():
                self.update()

    def at(self, x: int, y: int, state: str = "move") -> None:
        """Move or trigger an effect at physical desktop coordinates (x, y)."""
        if state == "hide":
            self._active = False
            self._trail.clear()
            if self.isVisible():
                self._opacity = 0.0
                self.hide()
            self._timer.stop()
            return

        now = time.monotonic()
        self._x, self._y = int(x), int(y)
        self._state = state
        self._last_at = now
        self._active = True
        self._opacity = 1.0
        self._trail.append((now, self._x, self._y))
        if state in ("click", "down"):
            self._click_at = now

        if not self.isVisible():
            self.show()
            click_through(self, True)
            hide_from_capture(self)
        self._place()
        self.update()
        if not self._timer.isActive():
            self._timer.start()

    def _place(self) -> None:
        """Position the widget in physical pixels so (HOT, HOT) lands exactly on (self._x, self._y)."""
        k = max(1.0, self.devicePixelRatioF())
        half = round(self.HOT * k)
        size = round(self.SIZE * k)
        user32.SetWindowPos(
            ctypes.c_void_p(int(self.winId())),
            ctypes.c_void_p(-1),
            self._x - half,
            self._y - half,
            size,
            size,
            0x0010,  # SWP_NOACTIVATE
        )

    def _tick(self) -> None:
        now = time.monotonic()
        age = now - self._last_at
        if age > self.IDLE_S:
            self._opacity = max(0.0, 1.0 - (age - self.IDLE_S) / 0.45)
            if self._opacity <= 0.01:
                self._active = False
                self._trail.clear()
                self.hide()
                self._timer.stop()
                return
        while self._trail and now - self._trail[0][0] > 0.24:
            self._trail.popleft()
        self.update()
        if age > 0.35 and now - self._click_at > 0.55 and not self._trail and self._opacity >= 0.99:
            # Idle pause before fade starts: check again at low rate
            self._timer.setInterval(80)
        else:
            self._timer.setInterval(16)

    def paintEvent(self, _e) -> None:
        if self._opacity <= 0.01:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(self._opacity)

        now = time.monotonic()
        k = max(1.0, self.devicePixelRatioF())
        cx = cy = float(self.HOT)

        # 1. Comet trail (relative to current physical position)
        pts = [(cx + (px - self._x) / k, cy + (py - self._y) / k, t) for t, px, py in self._trail]
        if len(pts) >= 2:
            for i in range(1, len(pts)):
                x0, y0, t0 = pts[i - 1]
                x1, y1, _ = pts[i]
                frac = i / len(pts)
                fade = max(0.0, 1.0 - (now - t0) / 0.24) * frac
                pen = QPen(color(TEAL if self._state == "drag" else ICE, 0.42 * fade), 2.8 * frac, Qt.SolidLine, Qt.RoundCap)
                p.setPen(pen)
                p.drawLine(QPointF(x0, y0), QPointF(x1, y1))

        # 2. Click ripple
        dt = now - self._click_at
        if 0.0 <= dt < 0.48:
            t = dt / 0.48
            ease = 1.0 - (1.0 - t) ** 3
            r1 = 5.0 + 34.0 * ease
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(color(TEAL, 0.85 * (1.0 - t)), 2.2 * (1.0 - 0.5 * t)))
            p.drawEllipse(QPointF(cx, cy), r1, r1)
            if dt > 0.06:
                t2 = (dt - 0.06) / 0.42
                r2 = 4.0 + 22.0 * (1.0 - (1.0 - t2) ** 2)
                p.setPen(QPen(color(ICE, 0.65 * (1.0 - t2)), 1.4))
                p.drawEllipse(QPointF(cx, cy), r2, r2)

        # 3. Soft radial Sapphire aura behind the pointer
        aura = QRadialGradient(QPointF(cx + 6, cy + 8), 24)
        aura.setColorAt(0.0, color(SAPPHIRE, 0.34))
        aura.setColorAt(0.55, color(DEEP, 0.12))
        aura.setColorAt(1.0, color(SAPPHIRE, 0.0))
        p.setPen(Qt.NoPen)
        p.setBrush(aura)
        p.drawEllipse(QPointF(cx + 6, cy + 8), 24, 24)

        # 4. Crisp Midnight Sapphire vector pointer arrow (tip exact at cx, cy)
        scale = 0.90 if 0.0 <= dt < 0.12 else 1.0
        arrow = QPainterPath(QPointF(cx, cy))
        arrow.lineTo(QPointF(cx + 0.5 * scale, cy + 21.0 * scale))
        arrow.lineTo(QPointF(cx + 5.8 * scale, cy + 16.0 * scale))
        arrow.lineTo(QPointF(cx + 10.6 * scale, cy + 24.5 * scale))
        arrow.lineTo(QPointF(cx + 13.6 * scale, cy + 23.0 * scale))
        arrow.lineTo(QPointF(cx + 9.0 * scale, cy + 14.8 * scale))
        arrow.lineTo(QPointF(cx + 15.8 * scale, cy + 14.2 * scale))
        arrow.closeSubpath()

        body = QLinearGradient(QPointF(cx, cy), QPointF(cx + 14, cy + 24))
        body.setColorAt(0.0, QColor("#1f3566"))
        body.setColorAt(0.6, QColor("#101b36"))
        body.setColorAt(1.0, QColor("#080d1a"))
        p.setBrush(QBrush(body))
        p.setPen(QPen(color(PALE, 0.92), 1.35, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(arrow)

        # Luminous core dot at the tip
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(TEAL if 0.0 <= dt < 0.2 else ICE))
        p.drawEllipse(QPointF(cx + 1.2, cy + 1.4), 1.9, 1.9)

        # 5. Micro glass assistant badge
        m = QFontMetricsF(self._font)
        tw = m.horizontalAdvance(self._label)
        pill = QRectF(cx + 18, cy + 20, tw + 20, 18)
        bg = QLinearGradient(pill.topLeft(), pill.bottomLeft())
        bg.setColorAt(0.0, color("#15203a", 0.90))
        bg.setColorAt(1.0, color("#090f1d", 0.92))
        p.setBrush(bg)
        p.setPen(QPen(color(ICE, 0.35), 0.9))
        p.drawRoundedRect(pill, 9, 9)

        dot_c = TEAL if self._state in ("click", "down", "drag") or (0.0 <= dt < 0.3) else SAPPHIRE
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(dot_c))
        p.drawEllipse(QPointF(pill.left() + 8.5, pill.center().y()), 2.4, 2.4)

        p.setFont(self._font)
        p.setPen(QColor(TEXT))
        p.drawText(pill.adjusted(14, -0.5, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, self._label)
        # Keep math imported cleanly if used later
        _ = math.hypot
