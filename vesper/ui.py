"""What the user sees: the orb with its caption, cards, confirmations, a pointer ring, a tray icon and a control panel.

None of these windows takes the keyboard focus unless the user opens it to
type, and all are left out of screenshots, so Vesper never clicks on or reads itself.
"""

from __future__ import annotations

import ctypes

import os
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QPoint, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import (QAction, QColor, QFont, QFontMetricsF, QGuiApplication, QIcon, QImage, QLinearGradient,
                           QPainter, QPainterPath, QPen, QPixmap, QRadialGradient, QTextFormat, QTextCursor)
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QLineEdit, QMenu, QSystemTrayIcon, QTextBrowser,
                               QVBoxLayout, QWidget)

from . import glass
from .cursor import CursorOverlay
from .orb import Orb
from .panel import ControlPanel
from .theme import (DEEP, EASE, ICE, INK, MUTED, PALE, SAPPHIRE, SHADOW, SILVER, STYLE, TEAL, TEXT, WARN, Appear, Button,
                    Glass, animations_on, click_through, color, floating, hide_from_capture, sunset, user32)
from .voice.tts import shown

if TYPE_CHECKING:
    from .app import Host

LABELS = {"loading": "Đang thức dậy", "idle": "Mic tắt", "listening": "Đang nghe", "thinking": "Đang nghĩ",
          "deep": "Đang nghĩ kỹ", "acting": "Đang làm", "watching": "Đang nhìn bạn làm", "speaking": "Đang nói", "problem": "Có trục trặc"}
DOTS = {"loading": SILVER, "idle": MUTED, "listening": ICE, "thinking": SAPPHIRE, "deep": "#8f8bff", "acting": TEAL,
        "watching": "#ff7f96", "speaking": "#ffffff", "problem": WARN}
CALM = ("idle", "listening", "problem")  # nothing is going on, so the caption may fade


class Bridge(QObject):
    """Signals from worker threads to the window thread."""

    state = Signal(str)
    level = Signal(float)
    mic = Signal(bool)
    heard = Signal(str)
    later = Signal(str)  # heard while busy, kept for its turn
    waiting = Signal(int)  # how many are kept
    note = Signal(str)  # a few words after the state, such as which round this is
    caption = Signal(str, bool)  # text, replace
    card = Signal(str, str)
    confirm = Signal(str)
    confirm_done = Signal()
    point = Signal(int, int)
    cursor = Signal(int, int, str)
    ink = Signal(object)  # everything Vesper has written on the glass
    ask_text = Signal()
    refresh = Signal()
    fullscreen = Signal(bool)
    hidden = Signal(bool)  # the user sent the orb away
    quit = Signal()


def font(px: int, weight=QFont.Normal, display: bool = False) -> QFont:
    f = QFont()
    f.setFamilies(["Bahnschrift", "Segoe UI Variable Display", "Segoe UI"] if display else ["Segoe UI Variable Text", "Segoe UI"])
    f.setPixelSize(px)
    f.setWeight(weight)
    return f


def paint_mic(p: QPainter, c: QPointF, h: float, on: bool, ink: QColor) -> None:
    """A small microphone; struck through when it is off."""
    pen = QPen(ink, h * 0.11, Qt.SolidLine, Qt.RoundCap)
    p.setPen(Qt.NoPen)
    p.setBrush(ink)
    p.drawRoundedRect(QRectF(c.x() - h * 0.15, c.y() - h * 0.48, h * 0.30, h * 0.56), h * 0.15, h * 0.15)
    p.setBrush(Qt.NoBrush)
    p.setPen(pen)
    p.drawArc(QRectF(c.x() - h * 0.29, c.y() - h * 0.34, h * 0.58, h * 0.58), 180 * 16, 180 * 16)
    p.drawLine(QPointF(c.x(), c.y() + h * 0.25), QPointF(c.x(), c.y() + h * 0.45))
    if not on:
        p.drawLine(QPointF(c.x() - h * 0.40, c.y() - h * 0.40), QPointF(c.x() + h * 0.40, c.y() + h * 0.42))


class OrbWindow(QWidget):
    """The orb, its state in words, and the microphone badge. The mouse passes through; OrbHandle takes the clicks."""

    ORB, W, H = 156, 280, 162

    def __init__(self) -> None:
        super().__init__()
        floating(self)
        self.setFixedSize(self.W, self.H)
        self.picture: QImage | None = None
        self.state, self.mic_on = "loading", False
        self.note, self.waiting = "", 0
        self.label = 1.0
        self.fade = QVariantAnimation(self, duration=320)
        self.fade.setEasingCurve(EASE)
        self.fade.valueChanged.connect(self._label)
        self.rest = QTimer(self, singleShot=True, interval=2600, timeout=lambda: self.show_label(False))
        self.badge = 0.0
        self.badge_move = QVariantAnimation(self, duration=300)
        self.badge_move.setEasingCurve(EASE)
        self.badge_move.valueChanged.connect(self._badge)

    def center(self) -> QPoint:
        return QPoint(self.x() + self.W // 2, self.y() + self.ORB // 2)

    def set_picture(self, img: QImage) -> None:
        self.picture = img
        self.update()

    def _label(self, v) -> None:
        self.label = float(v)
        self.update()

    def _badge(self, v) -> None:
        self.badge = float(v)
        self.update()

    def show_label(self, on: bool) -> None:
        self.rest.stop()
        self.fade.stop()
        self.fade.setStartValue(self.label)
        self.fade.setEndValue(1.0 if on else 0.0)
        self.fade.start()
        if on and self.state in CALM:
            self.rest.start()

    def set_state(self, s: str) -> None:
        if s != self.state:
            self.state = s
            self.show_label(True)

    def set_note(self, text: str) -> None:
        self.note = text
        self.show_label(True)

    def set_waiting(self, n: int) -> None:
        if n != self.waiting:
            self.waiting = n
            self.show_label(True)

    def set_mic(self, on: bool) -> None:
        self.mic_on = on
        self.show_label(True)

    def show_badge(self, on: bool) -> None:
        """The struck-through microphone: shown whenever Vesper cannot hear and is not busy."""
        if self.badge_move.endValue() != float(on):
            self.badge_move.stop()
            self.badge_move.setStartValue(self.badge)
            self.badge_move.setEndValue(float(on))
            self.badge_move.start()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.picture:
            p.drawImage(QPointF((self.W - self.ORB) / 2, 0), self.picture)
        if self.badge > 0.01:
            c = QPointF(self.W / 2 + 25, self.ORB / 2 + 25)
            p.setOpacity(self.badge)
            p.setPen(QPen(color(PALE, 0.45), 1))
            p.setBrush(QColor("#0d1526"))
            p.drawEllipse(c, 11.5, 11.5)
            paint_mic(p, c, 12, False, QColor(SILVER))
            p.setOpacity(1)
        if self.label > 0.01:
            text = " · ".join(x for x in (LABELS.get(self.state, ""), self.note if self.state == "acting" else "",
                                          f"chờ {self.waiting}" if self.waiting else "") if x)
            f = font(12, QFont.DemiBold)
            w = QFontMetricsF(f).horizontalAdvance(text) + 36
            r = QRectF((self.W - w) / 2, self.ORB - 24 + 4 * (1 - self.label), w, 25)
            p.setOpacity(self.label)
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            g.setColorAt(0, color("#16203a", 0.94))
            g.setColorAt(1, color("#0a101d", 0.94))
            p.setBrush(g)
            p.setPen(QPen(color(PALE, 0.22), 1))
            p.drawRoundedRect(r, 12.5, 12.5)
            dot = DOTS.get(self.state, ICE)
            p.setPen(Qt.NoPen)
            p.setBrush(color(dot, 0.28))
            p.drawEllipse(QPointF(r.left() + 14, r.center().y()), 6, 6)
            p.setBrush(QColor(dot))
            p.drawEllipse(QPointF(r.left() + 14, r.center().y()), 3, 3)
            p.setFont(f)
            p.setPen(QColor(TEXT))
            p.drawText(r.adjusted(24, -1, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, text)


class OrbHandle(QWidget):
    """An unseen disc over the sphere: click = microphone, middle click = stop, drag = move, right click = menu."""

    SIZE = 74

    def __init__(self, ui: "Ui") -> None:
        super().__init__()
        self.ui = ui
        floating(self)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setCursor(Qt.PointingHandCursor)
        self._press: QPoint | None = None
        self._moved = False

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 1))  # just enough for Windows to give us the click
        p.drawEllipse(self.rect())

    def enterEvent(self, _e) -> None:
        self.ui.orb_window.show_label(True)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self._press, self._moved = e.globalPosition().toPoint(), False
        elif e.button() == Qt.MiddleButton:
            self.ui.host.stop_all()

    def mouseMoveEvent(self, e) -> None:
        if self._press is None:
            return
        now = e.globalPosition().toPoint()
        if self._moved or (now - self._press).manhattanLength() > 6:
            self._moved = True
            self.ui.move_orb(now - self._press)
            self._press = now

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.LeftButton and self._press is not None:
            if self._moved:
                self.ui.keep_place()
            else:
                self.ui.host.toggle_mic()
            self._press = None

    def contextMenuEvent(self, e) -> None:
        self.ui.menu.popup(e.globalPos())


class Caption(Glass):
    """What the user said, small, and what Vesper answers. As wide as its text, never wider than is easy to read."""

    WIDEST = 520

    def __init__(self, ui: "Ui") -> None:
        super().__init__(None, 18)
        self.ui = ui
        floating(self)
        self.setStyleSheet(STYLE)
        self.heard, self.text = QLabel(objectName="small", wordWrap=True), QLabel(wordWrap=True)
        for w in (self.heard, self.text):
            w.setTextFormat(Qt.PlainText)
        self.text.setStyleSheet("font-size: 16px;")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 14, 20, 15)
        lay.setSpacing(5)
        lay.addWidget(self.heard)
        lay.addWidget(self.text)
        self.appear = Appear(self, 12)
        self.timer = QTimer(self, singleShot=True, timeout=self.appear.hide)

    def put(self, heard: str | None = None, text: str | None = None) -> None:
        if heard is not None:
            self.heard.setText(heard)
        if text is not None:
            self.text.setText(("…" + text[-620:]) if len(text) > 620 else text)
        self.heard.setVisible(bool(self.heard.text()))
        self.text.setVisible(bool(self.text.text()))
        self.timer.stop()
        if not self.heard.text() and not self.text.text():
            return self.appear.hide()
        self.place()

    def place(self) -> None:
        widest = 0.0
        for w, px in ((self.heard, 12), (self.text, 16)):
            if w.text():
                m = QFontMetricsF(font(px))
                widest = max(widest, max(m.horizontalAdvance(line) for line in w.text().split("\n")))
        w = int(min(self.WIDEST, max(120, widest + 6))) + 40 + 2 * SHADOW
        if self.appear.at > 0.5 and w < self.width():
            w = self.width()  # while words stream in, the panel only grows
        self.setFixedWidth(w)
        self.layout().activate()
        self.setFixedHeight(self.layout().heightForWidth(w - 2 * SHADOW) + 2 * SHADOW)
        self.appear.show(self.ui.above_orb(self.size()))

    def linger(self) -> None:
        """Start the countdown to fade, longer for longer text."""
        if self.isVisible():
            self.timer.start(3500 + 48 * len(self.text.text()))

    def mousePressEvent(self, _e) -> None:
        self.appear.hide()


class TypeBox(Glass):
    """Type to Vesper instead of talking."""

    def __init__(self, ui: "Ui") -> None:
        super().__init__(None, 20)
        self.ui = ui
        floating(self, focus=True)
        self.setStyleSheet(STYLE)
        self.edit = QLineEdit(placeholderText=f"Nói gì với {ui.assistant_name}…")
        self.edit.returnPressed.connect(self._send)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(22, 15, 16, 15)
        lay.setSpacing(12)
        lay.addWidget(self.edit, 1)
        lay.addWidget(Button("Gửi", True, self._send))
        self.setFixedWidth(560 + 2 * SHADOW)
        self.front = 0
        self.before: list[str] = []
        self.back = 0
        self.appear = Appear(self, 12, 200)

    def open(self) -> None:
        self.edit.setPlaceholderText(f"Nói gì với {self.ui.assistant_name}…")
        if not self.isVisible():
            self.front = user32.GetForegroundWindow()
        self.back = 0
        self.adjustSize()
        self.ui.caption.appear.hide()
        self.appear.show(self.ui.above_orb(self.size()))
        self.raise_()
        self.activateWindow()
        user32.SetForegroundWindow(ctypes.c_void_p(int(self.winId())))
        self.edit.setFocus()

    def _leave(self) -> None:
        self.appear.hide()
        if self.front:
            user32.SetForegroundWindow(ctypes.c_void_p(self.front))

    def _send(self) -> None:
        t = self.edit.text().strip()
        self.edit.clear()
        self._leave()
        if t:
            self.before = [x for x in self.before if x != t][-30:] + [t]
            QTimer.singleShot(120, lambda: self.ui.host.typed(t))  # let the user's window come back first

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key_Escape:
            self._leave()
        elif e.key() in (Qt.Key_Up, Qt.Key_Down) and self.before:
            self.back = min(len(self.before), max(0, self.back + (1 if e.key() == Qt.Key_Up else -1)))
            self.edit.setText(self.before[-self.back] if self.back else "")

    def changeEvent(self, e) -> None:
        if e.type() == e.Type.ActivationChange and not self.isActiveWindow() and self.isVisible():
            self.appear.hide()


class Panel(Glass):
    """A floating glass window with a title."""

    def __init__(self, width: int, tint: str = SAPPHIRE) -> None:
        super().__init__(None, 22, tint)
        floating(self)
        self.setStyleSheet(STYLE)
        self.setFixedWidth(width + 2 * SHADOW)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(24, 20, 24, 20)
        self.box.setSpacing(12)
        self.title = QLabel(objectName="title", wordWrap=True)
        self.title.setTextFormat(Qt.PlainText)
        self.box.addWidget(self.title)
        self.appear = Appear(self, 18)

    def fit(self) -> None:
        self.box.activate()
        h = self.box.heightForWidth(self.width() - 2 * SHADOW)
        self.setFixedHeight(h + 2 * SHADOW if h > 0 else self.sizeHint().height())


class Confirm(Panel):
    """One question, its time limit as a thin line of light, two answers."""

    def __init__(self, ui: "Ui") -> None:
        super().__init__(470, WARN)
        self.ui = ui
        self.what = QLabel(wordWrap=True)
        self.what.setTextFormat(Qt.PlainText)
        self.hint = QLabel("Bấm nút, hoặc nói “đồng ý” / “không”.", objectName="small")
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(Button("Đồng ý", True, lambda: ui.host.answer(True)))
        row.addWidget(Button("Không", on=lambda: ui.host.answer(False)))
        row.addStretch()
        for w in (self.what, self.hint):
            self.box.addWidget(w)
        self.box.addSpacing(4)
        self.box.addLayout(row)
        self.box.addSpacing(6)
        self.left = 0.0
        self.clock = QVariantAnimation(self, startValue=1.0, endValue=0.0)
        self.clock.valueChanged.connect(self._tick)

    def _tick(self, v) -> None:
        self.left = float(v)
        self.update(0, self.height() - SHADOW - 20, self.width(), 20)

    def ask(self, reason: str) -> None:
        self.title.setText(f"{self.ui.assistant_name} cần bạn đồng ý")
        self.what.setText(reason[:900])
        self.fit()
        a = QGuiApplication.primaryScreen().availableGeometry()
        self.appear.show(QPoint(a.center().x() - self.width() // 2, a.top() + a.height() // 3 - self.height() // 2))
        self.raise_()
        self.clock.stop()
        self.clock.setDuration(self.ui.host.store.settings.confirm_timeout_s * 1000)
        self.clock.start()

    def done(self) -> None:
        self.clock.stop()
        self.appear.hide()

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width() - 2 * SHADOW - 48
        r = QRectF(SHADOW + 24, self.height() - SHADOW - 15, w, 3)
        p.setPen(Qt.NoPen)
        p.setBrush(color(PALE, 0.10))
        p.drawRoundedRect(r, 1.5, 1.5)
        p.setBrush(sunset(r))
        p.drawRoundedRect(QRectF(r.left(), r.top(), w * self.left, 3), 1.5, 1.5)


class Card(Panel):
    """Longer things Vesper shows instead of saying."""

    def __init__(self) -> None:
        super().__init__(580)
        self.body = QTextBrowser(openExternalLinks=True)
        self.raw = ""
        self.copy = Button("Chép", on=self._copy)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch()
        row.addWidget(self.copy)
        row.addWidget(Button("Đóng", True, self.appear.hide))
        self.box.addWidget(self.body)
        self.box.addLayout(row)
        self._press = None

    def _copy(self) -> None:
        QApplication.clipboard().setText(self.raw)
        self.copy.setText("Đã chép")
        QTimer.singleShot(1500, lambda: self.copy.setText("Chép"))

    def present(self, title: str, md: str) -> None:
        self.raw = md
        self.title.setText(title)
        doc = self.body.document()
        doc.setDefaultStyleSheet(f"a {{ color: {ICE}; }}")
        self.body.setMarkdown(md)
        doc.setDocumentMargin(0)
        doc.setIndentWidth(20)
        self._code_font(doc)
        a = QGuiApplication.primaryScreen().availableGeometry()
        doc.setTextWidth(520)
        self.body.setFixedHeight(int(min(max(60, doc.size().height() + 12), a.height() * 0.6)))
        self.fit()
        self.appear.show(QPoint(a.right() - self.width() + SHADOW - 20, a.bottom() - self.height() + SHADOW - 20))
        self.raise_()

    @staticmethod
    def _code_font(doc) -> None:
        """Markdown code comes out in Courier and tight; give it the editor face, Onyx's ice and room to breathe."""
        parts, blocks, inside = [], [], False
        block = doc.begin()
        while block.isValid():
            code = block.blockFormat().nonBreakableLines()
            blocks.append((block.position(), code, code and not inside))
            inside = code
            it = block.begin()
            while not it.atEnd():
                part = it.fragment()
                if code or part.charFormat().fontFixedPitch():
                    parts.append((part.position(), part.length()))
                it += 1
            block = block.next()
        c = QTextCursor(doc)
        for at, length in parts:
            c.setPosition(at)
            c.setPosition(at + length, QTextCursor.KeepAnchor)
            fmt = c.charFormat()
            fmt.setFontFixedPitch(False)
            fmt.setFontFamilies(["Cascadia Code", "Consolas"])
            fmt.setProperty(QTextFormat.FontPixelSize, 13)
            fmt.setForeground(QColor(PALE))
            c.setCharFormat(fmt)
        for at, code, first in blocks:
            c.setPosition(at)
            fmt = c.blockFormat()
            fmt.setTopMargin(10 if first or not code else 2)
            fmt.setBottomMargin(0)
            if code:
                fmt.setLeftMargin(12)
            c.setBlockFormat(fmt)

    def mousePressEvent(self, e) -> None:
        self._press = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e) -> None:
        if self._press is not None:
            self.appear.home = e.globalPosition().toPoint() - self._press
            self.move(self.appear.home)


class Ring(QWidget):
    """Shows where Vesper is about to click: light gathers to a point, then ripples out."""

    SIZE = 96

    def __init__(self) -> None:
        super().__init__()
        floating(self)
        self.setWindowFlag(Qt.WindowTransparentForInput, True)
        self.resize(self.SIZE, self.SIZE)
        self.t = 1.0
        self.timer = QTimer(self, interval=16, timeout=self._tick)

    def at(self, x: int, y: int) -> None:
        self.t = 0
        self.show()
        half = int(self.SIZE * self.devicePixelRatioF() / 2)
        # Physical pixels, whatever the display scale: position, no resize, no activation, topmost.
        user32.SetWindowPos(ctypes.c_void_p(int(self.winId())), ctypes.c_void_p(-1), x - half, y - half, 0, 0, 0x0011)
        self.timer.start()

    def _tick(self) -> None:
        self.t += 0.016 / 0.62
        if self.t >= 1:
            self.timer.stop()
            self.hide()
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c, t = QPointF(self.SIZE / 2, self.SIZE / 2), min(1.0, self.t)
        gather, out = 1 - (1 - min(1, t / 0.45)) ** 3, max(0.0, (t - 0.38) / 0.62)
        fade = 1 - max(0.0, (t - 0.6) / 0.4)
        g = QRadialGradient(c, 30)
        g.setColorAt(0, color(SAPPHIRE, 0.55 * fade * gather))
        g.setColorAt(1, color(SAPPHIRE, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawEllipse(c, 30, 30)
        p.setBrush(Qt.NoBrush)
        r = 40 - 27 * gather
        p.setPen(QPen(color(PALE, gather * fade), 2.4))
        p.drawEllipse(c, r, r)
        if out > 0:
            p.setPen(QPen(color(ICE, 0.75 * (1 - out) ** 1.5), 1.6))
            p.drawEllipse(c, 13 + 30 * out, 13 + 30 * out)


def icon(on: bool = False, letter: str = "V") -> QIcon:
    """The tray icon: a glass sapphire, brighter while the microphone is on."""
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    c = QPointF(32, 32)
    p.setPen(Qt.NoPen)
    g = QRadialGradient(QPointF(23, 19), 50)
    for at, col in ((0, "#ffffff" if on else PALE), (0.28, ICE if on else SAPPHIRE), (0.68, SAPPHIRE if on else DEEP), (1, "#10297a")):
        g.setColorAt(at, QColor(col))
    p.setBrush(g)
    p.drawEllipse(c, 29, 29)
    p.setPen(QPen(color("#ffffff", 0.55), 2))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(c, 28, 28)
    path = QPainterPath()
    f = font(38, QFont.Bold, True)
    m = QFontMetricsF(f)
    ch = (letter or "V")[:1].upper()
    path.addText(QPointF(32 - m.horizontalAdvance(ch) / 2, 32 + m.capHeight() / 2), f, ch)
    p.fillPath(path, QColor(INK if on else "#ffffff"))
    p.end()
    return QIcon(pm)


class Ui:
    def __init__(self, host: "Host", bridge: Bridge) -> None:
        self.host, self.bridge = host, bridge
        self.state, self.said, self.gone = "loading", "", False
        self.menu = QMenu()
        self.menu.setStyleSheet(STYLE)
        self.menu.setWindowFlags(self.menu.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.menu.setAttribute(Qt.WA_TranslucentBackground)
        screen = QGuiApplication.primaryScreen()
        self.orb = Orb(OrbWindow.ORB, screen.devicePixelRatio(), not animations_on())
        self.orb_window, self.handle = OrbWindow(), OrbHandle(self)
        self.caption, self.type_box, self.panel = Caption(self), TypeBox(self), ControlPanel(self)
        self.confirm, self.card, self.ring, self.glass = Confirm(self), Card(), Ring(), glass.Glass()
        self.vesper_cursor = CursorOverlay()
        self.vesper_cursor.set_label(self.assistant_name)
        self.windows = (self.orb_window, self.handle, self.caption, self.type_box, self.panel, self.confirm, self.card,
                        self.ring, self.menu, self.vesper_cursor)
        for w in self.windows:
            hide_from_capture(w)
        click_through(self.orb_window, True)
        self.place = QPoint(host.store.settings.orb_x, host.store.settings.orb_y)  # centre of the sphere
        self.put_orb()
        screen.availableGeometryChanged.connect(lambda _r: self.put_orb())
        self.orb.frame.connect(self._frame)

        ch = (self.assistant_name[:1] or "V").upper()
        self.icons = (icon(False, ch), icon(True, ch))
        self.tray = QSystemTrayIcon(self.icons[0])
        self.tray.setToolTip(f"{self.assistant_name}: mic tắt")
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(lambda r: self.panel.open() if r == QSystemTrayIcon.Trigger else None)
        self.menu.aboutToShow.connect(self._menu)
        self._menu()
        b = bridge
        b.state.connect(self._state)
        b.level.connect(self._level)
        b.mic.connect(self._mic)
        b.heard.connect(self._heard)
        b.later.connect(self._later)
        b.waiting.connect(self.orb_window.set_waiting)
        b.note.connect(self.orb_window.set_note)
        b.caption.connect(self._caption)
        b.card.connect(self.card.present)
        b.confirm.connect(self.confirm.ask)
        b.confirm_done.connect(self.confirm.done)
        b.point.connect(self.ring.at)
        b.cursor.connect(self._cursor)
        b.ink.connect(self.glass.put)
        b.ask_text.connect(self.type_box.open)
        b.refresh.connect(self._refresh_all)
        b.fullscreen.connect(self._fullscreen)
        b.hidden.connect(lambda _on: self._visible())
        b.quit.connect(self._quit)
        self.tray.show()
        self.orb_window.show()
        self.handle.show()
        self.orb.start()

    @property
    def assistant_name(self) -> str:
        return self.host.store.settings.assistant_name or "Vesper"

    def _refresh_all(self) -> None:
        name = self.assistant_name
        self.vesper_cursor.set_label(name)
        ch = (name[:1] or "V").upper()
        self.icons = (icon(False, ch), icon(True, ch))
        self.tray.setIcon(self.icons[self.host.ears.on])
        self.tray.setToolTip(f"{name}: đang nghe" if self.host.ears.on else f"{name}: mic tắt")
        self.panel.refresh()

    # -- the orb and its place -------------------------------------------
    def _frame(self, img: QImage) -> None:
        self.orb_window.set_picture(img)
        if self.panel.isVisible():
            self.panel.set_logo(img)

    def _level(self, v: float) -> None:
        self.orb.level = max(v, self.orb.level)

    def put_orb(self) -> None:
        """Bottom centre, or where the user left it, but always on a screen."""
        p = self.place
        screen = QGuiApplication.screenAt(p) if p.x() >= 0 or p.y() >= 0 else None
        a = (screen or QGuiApplication.primaryScreen()).availableGeometry()
        if screen is None:
            p = QPoint(a.center().x(), a.bottom() - 104)
        x = min(max(p.x(), a.left() + 44), a.right() - 44)
        y = min(max(p.y(), a.top() + 44), a.bottom() - 82 + 6)
        self.orb_window.move(x - OrbWindow.W // 2, y - OrbWindow.ORB // 2)
        self.handle.move(x - OrbHandle.SIZE // 2, y - OrbHandle.SIZE // 2)

    def move_orb(self, d: QPoint) -> None:
        self.place = self.orb_window.center() + d
        self.put_orb()
        if self.caption.isVisible():
            self.caption.appear.show(self.above_orb(self.caption.size()))

    def keep_place(self) -> None:
        self.place = self.orb_window.center()
        self.host.store.update({"orb_x": self.place.x(), "orb_y": self.place.y()}, by_user=True)

    def above_orb(self, size) -> QPoint:
        """Where a window of this size (shadow included) sits: centred over the orb, or under it near the top edge."""
        c = self.orb_window.center()
        a = (QGuiApplication.screenAt(c) or QGuiApplication.primaryScreen()).availableGeometry()
        x = min(max(c.x() - size.width() // 2, a.left() - SHADOW + 8), a.right() - size.width() + SHADOW - 8)
        y = c.y() - 62 - size.height() + SHADOW
        if y + SHADOW < a.top():
            y = c.y() + 92 - SHADOW
        return QPoint(x, y)

    # -- signals ---------------------------------------------------------
    def _state(self, s: str) -> None:
        self.state = s
        self.orb.set_state(s)
        self.orb_window.set_state(s)
        self.orb_window.show_badge(not self.host.ears.on and s in CALM)
        for w in (self.handle, self.caption, self.card):
            click_through(w, s == "acting")  # Vesper may need to click what is underneath
        if s in CALM:
            self.caption.linger()
        else:
            self.caption.timer.stop()
        self._visible()

    def _mic(self, on: bool) -> None:
        self.orb_window.set_mic(on)
        self.orb_window.show_badge(not on and self.state in CALM)
        self.tray.setIcon(self.icons[on])
        name = self.assistant_name
        self.tray.setToolTip(f"{name}: đang nghe" if on else f"{name}: mic tắt")
        self.panel.refresh()
        self._visible()

    def _heard(self, t: str) -> None:
        self.said = ""
        if not self._quietly():
            self.caption.put(t, "")

    def _later(self, t: str) -> None:
        if not self._quietly():
            self.caption.put(heard=f"Để lát nữa: {t}")

    def _caption(self, t: str, replace: bool) -> None:
        if replace and self.state in CALM:
            self.caption.heard.clear()
        self.said = t if replace else self.said + t
        if self._quietly():
            return
        self.caption.put(text=shown(self.said))
        if self.state in CALM:
            self.caption.linger()

    def _fullscreen(self, on: bool) -> None:
        self.gone = on
        self._visible()

    def _quietly(self) -> bool:
        """Hidden, and what Vesper says can be heard: then nothing of it is on the screen, unless something is wrong."""
        return self.host.hidden and self.host.store.settings.speak_mode == "all" and self.state != "problem"

    def _visible(self) -> None:
        """Out of the way of a game or a film, unless Vesper is listening or working."""
        show = not self.host.hidden and (not self.gone or self.host.ears.on or self.state not in ("idle", "problem"))
        if self._quietly() and self.caption.isVisible():
            self.caption.appear.hide()
        if show != self.orb_window.isVisible():
            self.orb_window.setVisible(show)
            self.handle.setVisible(show)
            self.orb.set_visible(show)

    def _cursor(self, x: int, y: int, state: str) -> None:
        if state == "hide" or not self.host.store.settings.virtual_cursor:
            self.vesper_cursor.at(x, y, "hide")
            return
        self.vesper_cursor.at(x, y, state)

    def _quit(self) -> None:
        self.vesper_cursor.at(0, 0, "hide")
        self.orb.stop()
        self.tray.hide()
        QApplication.quit()

    # -- menu ------------------------------------------------------------
    def _menu(self) -> None:
        m, h = self.menu, self.host
        name = self.assistant_name
        m.clear()

        def add(text: str, fn) -> None:
            a = QAction(text, m)
            a.triggered.connect(lambda _=False: fn())
            m.addAction(a)

        add("Tắt mic   (Ctrl phải)" if h.ears.on else "Bật mic   (Ctrl phải)", h.toggle_mic)
        add(f"Gõ cho {name}   (Ctrl+Alt+E)", self.type_box.open)
        m.addSeparator()
        add("Xong, tôi làm xong rồi   (Esc hai lần)" if h.recorder.on else "Nhìn tôi làm rồi làm theo", h.demo_toggle)
        add("Hiện lại quả cầu" if h.hidden else f"Ẩn quả cầu   (gọi {name} là hiện lại)", h.toggle_hidden)
        if h.ink.items:
            add(f"Xóa chữ và hình {name} viết trên màn hình", h.ink.clear)
        add("Bảng điều khiển…", self.panel.open)
        add("Lịch sử trò chuyện", lambda: self.panel.open(3))
        m.addSeparator()
        add("Dừng mọi việc   (Esc hai lần)", h.stop_all)
        add(f"Thoát {name}", h.quit)
