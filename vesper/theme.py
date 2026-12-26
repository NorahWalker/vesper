"""Midnight Sapphire, the look Vesper shares with Onyx: dark glass, hairline light, one blue family."""

from __future__ import annotations

import ctypes
import math

from PySide6.QtCore import (Property, QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt,
                            QVariantAnimation)
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QSizePolicy, QWidget

user32 = ctypes.WinDLL("user32")
user32.GetWindowLongPtrW.restype = user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t)
user32.GetWindowLongPtrW.argtypes = (ctypes.c_void_p, ctypes.c_int)

BG, SOLID, TEXT, MUTED, DIM = "#070a12", "#0e1422", "#e8eefb", "#93a1bb", "#5f6c85"
SAPPHIRE, ICE, DEEP, TEAL, WARN, SILVER, PALE = "#4c8dff", "#8fb4ff", "#2f5fd0", "#46d9c6", "#f2b35e", "#c7cfdc", "#c3d9ff"
INK = "#06122b"  # text on a sapphire button
DISPLAY = "'Bahnschrift','Segoe UI Variable Display','Segoe UI'"
BODY = "'Segoe UI Variable Text','Segoe UI'"
EASE = QEasingCurve(QEasingCurve.BezierSpline)
EASE.addCubicBezierSegment(QPointF(0.2, 0.9), QPointF(0.25, 1.0), QPointF(1.0, 1.0))
SHADOW = 26  # room around a glass panel for its shadow

STYLE = f"""
* {{ font-family: {BODY}; }}
QLabel {{ color: {TEXT}; font-size: 15px; background: transparent; }}
QLabel#small {{ color: {MUTED}; font-size: 12px; }}
QLabel#body {{ color: {MUTED}; font-size: 13px; }}
QLabel#title {{ font-family: {DISPLAY}; font-size: 18px; font-weight: 600; padding-top: 5px; qproperty-indent: 0; }}
QLabel#h1 {{ font-family: {DISPLAY}; font-size: 25px; font-weight: 600; padding-top: 6px; qproperty-indent: 0; }}
QLabel#h2 {{ font-family: {DISPLAY}; font-size: 14px; font-weight: 600; color: {PALE}; padding-top: 5px; qproperty-indent: 0; }}
QTextBrowser {{ color: {TEXT}; background: transparent; border: none; font-size: 14px; selection-background-color: {DEEP}; }}
QLineEdit {{ color: {TEXT}; background: transparent; border: none; font-size: 16px; selection-background-color: {DEEP}; }}
QLineEdit#field {{ background: rgba(255,255,255,0.05); border: 1px solid rgba(185,209,255,0.12); border-radius: 10px;
  padding: 8px 12px; font-size: 14px; }}
QLineEdit#field:focus {{ border: 1px solid {SAPPHIRE}; background: rgba(76,141,255,0.10); }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: rgba(143,180,255,0.24); border-radius: 2px; min-height: 36px; }}
QScrollBar::handle:vertical:hover {{ background: rgba(143,180,255,0.45); }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}
QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: rgba(185,209,255,0.14); }}
QSlider::sub-page:horizontal {{ height: 4px; border-radius: 2px;
  background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {DEEP}, stop:1 {ICE}); }}
QSlider::handle:horizontal {{ width: 16px; height: 16px; margin: -6px 0; border-radius: 8px; background: {TEXT};
  border: 1px solid {ICE}; }}
QMenu {{ background: #0e1524; color: {TEXT}; border: 1px solid rgba(185,209,255,0.20); border-radius: 14px; padding: 8px; }}
QMenu::item {{ padding: 9px 22px 9px 14px; border-radius: 9px; font-size: 14px; }}
QMenu::item:selected {{ background: rgba(76,141,255,0.22); color: white; }}
QMenu::item:disabled {{ color: {DIM}; font-size: 12px; }}
QMenu::separator {{ height: 1px; background: rgba(185,209,255,0.10); margin: 7px 10px; }}
QToolTip {{ background: #0e1524; color: {TEXT}; border: 1px solid rgba(185,209,255,0.20); padding: 6px 9px; }}
"""


def color(c: str, a: float = 1.0) -> QColor:
    q = QColor(c)
    q.setAlphaF(max(0.0, min(1.0, a)))
    return q


def animations_on() -> bool:
    """The user's Windows setting 'Animation effects'."""
    on = ctypes.c_int(1)
    user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)
    return bool(on.value)


def hide_from_capture(w: QWidget) -> None:
    user32.SetWindowDisplayAffinity(ctypes.c_void_p(int(w.winId())), 0x11)


def click_through(w: QWidget, on: bool) -> None:
    """Let the mouse reach what is underneath, for example while Vesper itself is clicking."""
    h = int(w.winId())
    style = user32.GetWindowLongPtrW(h, -20)
    new = style | 0x20 if on else style & ~0x20
    if new != style:
        user32.SetWindowLongPtrW(h, -20, new)


def floating(w: QWidget, focus: bool = False) -> None:
    flags = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint
    if not focus:
        flags |= Qt.WindowDoesNotAcceptFocus
        w.setAttribute(Qt.WA_ShowWithoutActivating)
    w.setWindowFlags(flags)
    w.setAttribute(Qt.WA_TranslucentBackground)


def sunset(r: QRectF) -> QLinearGradient:
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    for at, c in ((0, PALE), (0.34, ICE), (0.66, SAPPHIRE), (1, DEEP)):
        g.setColorAt(at, QColor(c))
    return g


def paint_glass(p: QPainter, r: QRectF, radius: float = 20, shadow: bool = True, tint: str = SAPPHIRE,
                strength: float = 0.95) -> None:
    """Dark glass: a deep soft shadow, a faint light from the top left, and a hairline edge that catches it."""
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    if shadow:
        for i in range(SHADOW - 2, 0, -2):
            p.setBrush(color("#02040a", 0.032 * (1 - i / SHADOW) ** 0.6))
            p.drawRoundedRect(r.adjusted(-i, -i + 5, i, i + 5 if i < SHADOW - 5 else i), radius + i, radius + i)
    shape = QPainterPath()
    shape.addRoundedRect(r, radius, radius)
    body = QLinearGradient(r.topLeft(), r.bottomLeft())
    body.setColorAt(0, color("#141d32", strength))
    body.setColorAt(1, color("#090e1a", min(1.0, strength + 0.02)))
    p.fillPath(shape, body)
    light = QRadialGradient(QPointF(r.left() + r.width() * 0.18, r.top()), max(150.0, r.width() * 0.62))
    light.setColorAt(0, color(tint, 0.17))
    light.setColorAt(1, color(tint, 0))
    p.fillPath(shape, light)
    edge = QLinearGradient(r.topLeft(), r.bottomRight())
    edge.setColorAt(0, color(PALE, 0.46))
    edge.setColorAt(0.30, color(PALE, 0.13))
    edge.setColorAt(0.75, color(PALE, 0.07))
    edge.setColorAt(1, color(tint, 0.30))
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QBrush(edge), 1))
    p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)


class Glass(QWidget):
    """A widget that paints itself as a glass panel; `inner` is where its contents go."""

    def __init__(self, parent: QWidget | None = None, radius: float = 20, tint: str = SAPPHIRE) -> None:
        super().__init__(parent)
        self.radius, self.tint = radius, tint
        self.setContentsMargins(SHADOW, SHADOW, SHADOW, SHADOW)
        self._cache: QPixmap | None = None

    def paintEvent(self, _e) -> None:
        ratio = self.devicePixelRatioF()
        if self._cache is None or self._cache.size() != self.size() * ratio:
            self._cache = QPixmap(self.size() * ratio)
            self._cache.setDevicePixelRatio(ratio)
            self._cache.fill(Qt.transparent)
            q = QPainter(self._cache)
            paint_glass(q, QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW), self.radius, True, self.tint)
            q.end()
        QPainter(self).drawPixmap(0, 0, self._cache)


class Appear:
    """Fade and rise for a top-level window; the same short motion everywhere."""

    def __init__(self, w: QWidget, rise: int = 14, ms: int = 260) -> None:
        self.w, self.rise, self.ms = w, rise, ms
        self.at = 0.0
        self.home = None
        self.anim = QVariantAnimation(w)
        self.anim.setEasingCurve(EASE)
        self.anim.valueChanged.connect(self._set)
        self.anim.finished.connect(self._done)

    def _set(self, v) -> None:
        self.at = float(v)
        self.w.setWindowOpacity(self.at)
        if self.home is not None:
            self.w.move(self.home.x(), self.home.y() + round((1 - self.at) * self.rise))

    def _go(self, to: float) -> None:
        self.anim.stop()
        if not animations_on():
            self._set(to)
            return self._done()
        self.anim.setDuration(int(self.ms * max(0.35, abs(to - self.at)) * (1 if to else 0.75)))
        self.anim.setStartValue(self.at)
        self.anim.setEndValue(to)
        self.anim.start()

    def show(self, home) -> None:
        """Bring the window to `home`. A visible window only moves."""
        self.home = home
        self._set(self.at)
        if not self.w.isVisible():
            self.w.show()
            user32.SetWindowPos(ctypes.c_void_p(int(self.w.winId())), ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0013)
        if self.at < 1 and not (self.anim.state() == QVariantAnimation.Running and self.anim.endValue() == 1.0):
            self._go(1.0)

    def hide(self) -> None:
        if self.w.isVisible() and not (self.anim.state() == QVariantAnimation.Running and self.anim.endValue() == 0.0):
            self._go(0.0)

    def _done(self) -> None:
        if self.at <= 0.01:
            self.w.hide()


class Button(QAbstractButton):
    """`primary` is the one sapphire action of a window; everything else is quiet glass."""

    def __init__(self, text: str, primary: bool = False, on=None) -> None:
        super().__init__()
        self.setText(text)
        self.primary = primary
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.f = QFont()
        self.f.setFamilies(["Segoe UI Variable Text", "Segoe UI"])
        self.f.setPixelSize(14)
        self.f.setWeight(QFont.DemiBold if primary else QFont.Medium)
        self._hover = 0.0
        self._sweep = -1.0
        self.anim = QPropertyAnimation(self, b"hover", self, duration=170)
        if primary and animations_on():
            self.shine = QVariantAnimation(self, startValue=-0.4, endValue=3.2, duration=3600, loopCount=-1)
            self.shine.valueChanged.connect(self._shine)
        if on:
            self.clicked.connect(lambda *_: on())

    def _shine(self, v) -> None:
        was, self._sweep = self._sweep, float(v)
        if was < 1.3 or self._sweep < 1.3:
            self.update()

    def showEvent(self, _e) -> None:
        if hasattr(self, "shine"):
            self.shine.start()

    def hideEvent(self, _e) -> None:
        if hasattr(self, "shine"):
            self.shine.stop()

    def sizeHint(self) -> QSize:
        m = QFontMetricsF(self.f)
        return QSize(math.ceil(m.horizontalAdvance(self.text())) + (44 if self.primary else 34), 40)

    def _get(self) -> float:
        return self._hover

    def _put(self, v: float) -> None:
        self._hover = v
        self.update()

    hover = Property(float, _get, _put)

    def _to(self, v: float) -> None:
        self.anim.stop()
        self.anim.setEndValue(v)
        self.anim.start()

    def enterEvent(self, _e) -> None:
        self._to(1.0)

    def leaveEvent(self, _e) -> None:
        self._to(0.0)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.isDown():
            r.adjust(1.5, 1, -1.5, -1)
        path = QPainterPath()
        path.addRoundedRect(r, 12, 12)
        if self.primary:
            p.fillPath(path, sunset(r))
            p.fillPath(path, color("#ffffff", 0.14 * self._hover))
            if -0.4 < self._sweep < 1.3:
                x = r.left() + self._sweep * r.width()
                g = QLinearGradient(x - 26, 0, x + 26, 12)
                for at, a in ((0, 0), (0.5, 0.5), (1, 0)):
                    g.setColorAt(at, color("#ffffff", a))
                p.fillPath(path, g)
        else:
            p.fillPath(path, color("#ffffff", 0.06 + 0.07 * self._hover))
            p.setPen(QPen(color(PALE, 0.12 + 0.22 * self._hover), 1))
            p.drawPath(path)
        p.setPen(QColor(INK if self.primary else TEXT))
        p.setFont(self.f)
        p.drawText(r, Qt.AlignCenter, self.text())


class Switch(QAbstractButton):
    def __init__(self, on: bool, changed) -> None:
        super().__init__()
        self.setCheckable(True)
        self.setChecked(on)
        self.setFixedSize(46, 26)
        self.setCursor(Qt.PointingHandCursor)
        self.at = float(on)
        self.anim = QVariantAnimation(self, duration=190)
        self.anim.setEasingCurve(EASE)
        self.anim.valueChanged.connect(self._move)
        self.toggled.connect(self._go)
        self.clicked.connect(lambda v: changed(bool(v)))

    def _move(self, v) -> None:
        self.at = float(v)
        self.update()

    def _go(self, on: bool) -> None:
        self.anim.stop()
        self.anim.setStartValue(self.at)
        self.anim.setEndValue(float(on))
        self.anim.start()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(color(PALE, 0.18), 1))
        p.setBrush(color("#ffffff", 0.08))
        p.drawRoundedRect(r, 12, 12)
        p.setPen(Qt.NoPen)
        p.setOpacity(self.at)
        p.setBrush(sunset(r))
        p.drawRoundedRect(r, 12, 12)
        p.setOpacity(1)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QPointF(13 + 20 * self.at, 13), 8.5, 8.5)


class Segments(QWidget):
    """A few choices side by side; the chosen one glides to its place."""

    def __init__(self, options: list[tuple], value, changed) -> None:
        super().__init__()
        self.options, self.value, self.changed = options, value, changed
        self.f = QFont()
        self.f.setFamilies(["Segoe UI Variable Text", "Segoe UI"])
        self.f.setPixelSize(13)
        self.f.setWeight(QFont.Medium)
        m = QFontMetricsF(self.f)
        self.w = [math.ceil(m.horizontalAdvance(o[1])) + 28 for o in options]
        self.setFixedSize(sum(self.w) + 6, 38)
        self.setCursor(Qt.PointingHandCursor)
        self.x, self.cw = self._place()
        self.anim = QVariantAnimation(self, duration=240, startValue=0.0, endValue=1.0)
        self.anim.setEasingCurve(EASE)
        self.anim.valueChanged.connect(self._move)

    def _place(self) -> tuple[float, float]:
        x = 3.0
        for (v, *_), w in zip(self.options, self.w):
            if v == self.value:
                return x, float(w)
            x += w
        return -400.0, 0.0  # a value set by hand that is not among the choices

    def _move(self, v) -> None:
        (x0, w0), (x1, w1) = self.start, self._place()
        self.x, self.cw = x0 + (x1 - x0) * v, w0 + (w1 - w0) * v
        self.update()

    def mousePressEvent(self, e) -> None:
        x = 3
        for (v, *_), w in zip(self.options, self.w):
            if x <= e.position().x() < x + w and v != self.value:
                self.start = (self.x, self.cw) if self.cw else (float(x), float(w))
                self.value = v
                self.anim.stop()
                self.anim.start()
                self.changed(v)
                return
            x += w

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(color(PALE, 0.10), 1))
        p.setBrush(color("#ffffff", 0.045))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)
        r = QRectF(self.x, 3, self.cw, self.height() - 6)
        p.setPen(QPen(color(ICE, 0.55), 1))
        p.setBrush(color(SAPPHIRE, 0.30))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 9.5, 9.5)
        p.setFont(self.f)
        x = 3
        for (v, label, *_), w in zip(self.options, self.w):
            p.setPen(QColor("#ffffff" if v == self.value else MUTED))
            p.drawText(QRectF(x, 0, w, self.height()), Qt.AlignCenter, label)
            x += w


def row(*widgets, spacing: int = 10, stretch: bool = True) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setSpacing(spacing)
    for w in widgets:
        lay.addWidget(w)
    if stretch:
        lay.addStretch()
    return lay


