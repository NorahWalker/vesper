"""The control panel: how Vesper listens, talks and thinks, and what was said."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QScrollArea, QSlider,
                               QStackedWidget, QVBoxLayout, QWidget)

from . import providers
from .brain import OVERHEARD
from .theme import (ICE, MUTED, SAPPHIRE, SHADOW, STYLE, TEXT, Appear, Button, Glass, Segments, Switch, color,
                    floating, row, user32)
from .voice.tts import shown

if TYPE_CHECKING:
    from .ui import Ui


class Nav(QAbstractButton):
    def __init__(self, text: str, on) -> None:
        super().__init__()
        self.setText(text)
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setFixedHeight(42)
        self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(lambda *_: on())

    def enterEvent(self, _e) -> None:
        self.update()

    def leaveEvent(self, _e) -> None:
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.NoPen)
        if self.isChecked() or self.underMouse():
            p.setBrush(color(SAPPHIRE, 0.20) if self.isChecked() else color("#ffffff", 0.05))
            p.drawRoundedRect(r, 11, 11)
        if self.isChecked():
            p.setBrush(QColor(ICE))
            p.drawRoundedRect(QRectF(0, r.center().y() - 9, 3, 18), 1.5, 1.5)
        f = QFont()
        f.setFamilies(["Segoe UI Variable Text", "Segoe UI"])
        f.setPixelSize(14)
        f.setWeight(QFont.DemiBold if self.isChecked() else QFont.Normal)
        p.setFont(f)
        p.setPen(QColor(TEXT if self.isChecked() else MUTED))
        p.drawText(r.adjusted(16, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, self.text())


class Close(QAbstractButton):
    def __init__(self, on) -> None:
        super().__init__()
        self.setFixedSize(34, 34)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Đóng")
        self.clicked.connect(lambda *_: on())

    def enterEvent(self, _e) -> None:
        self.update()

    def leaveEvent(self, _e) -> None:
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(color("#ffffff", 0.12 if self.underMouse() else 0.05))
        p.drawEllipse(self.rect().adjusted(1, 1, -1, -1))
        pen = p.pen()
        pen.setStyle(Qt.SolidLine)
        pen.setColor(QColor(TEXT if self.underMouse() else MUTED))
        pen.setWidthF(1.7)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawLine(QPointF(12.5, 12.5), QPointF(21.5, 21.5))
        p.drawLine(QPointF(21.5, 12.5), QPointF(12.5, 21.5))


def label(text: str, name: str = "") -> QLabel:
    w = QLabel(text, objectName=name, wordWrap=True)
    w.setTextFormat(Qt.PlainText)
    return w


def rule() -> QFrame:
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet("background: rgba(185,209,255,0.08);")
    return line


class ControlPanel(Glass):
    PAGES = ("Micro", "Trò chuyện", "Bộ não", "Lịch sử")

    def __init__(self, ui: "Ui") -> None:
        super().__init__(None, 24)
        self.ui, self.host = ui, ui.host
        floating(self, focus=True)
        self.setStyleSheet(STYLE)
        a = QGuiApplication.primaryScreen().availableGeometry()
        self.setFixedSize(min(920, a.width() - 40) + 2 * SHADOW, min(712, a.height() - 40) + 2 * SHADOW)
        out = QHBoxLayout(self)
        out.setContentsMargins(20, 22, 12, 18)
        out.setSpacing(22)

        side = QVBoxLayout()
        side.setSpacing(4)
        self.logo = QLabel()
        self.logo.setFixedSize(176, 118)
        self.logo.setAlignment(Qt.AlignCenter)
        self.name = label("Vesper", "h1")
        self.name.setAlignment(Qt.AlignCenter)
        side.addWidget(self.logo)
        side.addWidget(self.name)
        side.addSpacing(16)
        self.nav = [Nav(t, lambda i=i: self._page(i)) for i, t in enumerate(self.PAGES)]
        for n in self.nav:
            side.addWidget(n)
        side.addStretch()
        keys = label("Ctrl phải   bật / tắt mic\nCtrl+Alt+E   gõ chữ\nEsc hai lần   dừng", "small")
        side.addWidget(keys)
        out.addLayout(side)

        main = QVBoxLayout()
        main.setSpacing(12)
        self.head = label("", "h1")
        top = QHBoxLayout()
        top.addWidget(self.head, 1)
        top.addWidget(Close(self.close_), 0, Qt.AlignTop)
        main.addLayout(top)
        self.stack = QStackedWidget()
        main.addWidget(self.stack, 1)
        out.addLayout(main, 1)
        self.at = 0
        self.mine = False  # a change made here: the control already shows it, and a redraw would cut its motion
        self._press: QPoint | None = None
        self.appear = Appear(self, 18, 300)

    # -- window ----------------------------------------------------------
    def open(self, page: int | None = None) -> None:
        self._page(self.at if page is None else page)
        a = QGuiApplication.primaryScreen().availableGeometry()
        home = self.pos() if self.isVisible() else QPoint(a.center().x() - self.width() // 2, a.center().y() - self.height() // 2)
        self.appear.show(home)
        self.raise_()
        self.activateWindow()
        user32.SetForegroundWindow(int(self.winId()))

    def close_(self) -> None:
        self.appear.hide()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key_Escape:
            self.close_()

    def mousePressEvent(self, e) -> None:
        self._press = e.globalPosition().toPoint() - self.pos()
        self.setFocus()

    def mouseMoveEvent(self, e) -> None:
        if self._press is not None:
            self.appear.home = e.globalPosition().toPoint() - self._press
            self.move(self.appear.home)

    def mouseReleaseEvent(self, _e) -> None:
        self._press = None

    def set_logo(self, img) -> None:
        self.logo.setPixmap(QPixmap.fromImage(img))

    # -- pages -----------------------------------------------------------
    def refresh(self) -> None:
        self.name.setText(self.host.store.settings.assistant_name)
        if self.isVisible() and not self.mine and not isinstance(self.focusWidget(), QLineEdit):
            self._page(self.at, keep=True)

    def _page(self, i: int, keep: bool = False) -> None:
        old = self.stack.currentWidget()
        where = old.verticalScrollBar().value() if keep and old else 0
        self.at = i
        self.nav[i].setChecked(True)
        self.head.setText(self.PAGES[i])
        self.name.setText(self.host.store.settings.assistant_name)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 2, 14, 8)
        lay.setSpacing(12)
        (self._mic, self._talk, self._brain, self._history)[i](lay)
        lay.addStretch()
        area = QScrollArea(widgetResizable=True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setFrameShape(QFrame.NoFrame)
        area.setWidget(body)
        area.viewport().setAutoFillBackground(False)
        self.stack.addWidget(area)
        self.stack.setCurrentWidget(area)
        if old:
            self.stack.removeWidget(old)
            old.deleteLater()
        if where:
            body.adjustSize()
            area.verticalScrollBar().setValue(where)

    def _set(self, key: str):
        def change(v) -> None:
            self.mine = True
            try:
                self.host.store.update({key: v}, by_user=True)
            finally:
                self.mine = False

        return change

    def _line(self, lay: QVBoxLayout, title: str, note: str, control: QWidget) -> None:
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(label(title))
        if note:
            text.addWidget(label(note, "body"))
        h = QHBoxLayout()
        h.setSpacing(18)
        h.addLayout(text, 1)
        h.addWidget(control, 0, Qt.AlignVCenter)
        lay.addLayout(h)
        lay.addWidget(rule())

    def _mic(self, lay: QVBoxLayout) -> None:
        s = self.host.store.settings
        self._line(lay, "Micro", "Bấm Ctrl phải ở bất cứ đâu để bật hoặc tắt.",
                   Switch(self.host.ears.on, lambda v: self.host.mic(v)))
        self._line(lay, "Chỉ trả lời khi được gọi tên", "Bật khi trong phòng có người khác đang nói chuyện.",
                   Switch(s.need_name, self._set("need_name")))
        self._line(lay, "Tự hiểu câu nào nói với mình", "Trợ lý im lặng khi bạn nói chuyện với người khác, đọc thành tiếng hay nói một mình.",
                   Switch(s.tell_apart, self._set("tell_apart")))
        self._line(lay, "Nghe cả khi đang nói", "Bạn nói thêm việc gì, trợ lý nhớ và làm sau. Muốn ngắt thì nói “dừng” hoặc “khoan”.",
                   Switch(s.barge_in, self._set("barge_in")))
        self._line(lay, "Tiếng chuông khi bật, tắt mic", "", Switch(s.chimes, self._set("chimes")))
        self._line(lay, "Tự tắt mic khi im lặng", "", Segments([(5, "5 phút"), (10, "10 phút"), (30, "30 phút"), (0, "Không")],
                                                                    s.mic_auto_off_min, self._set("mic_auto_off_min")))
        self._line(lay, "Tai dự phòng", "Chỉ dùng khi card đồ họa không còn chỗ cho tai chính. Áp dụng ở lần mở sau.",
                   Segments([("turbo", "Nhanh"), ("large-v3", "Kỹ hơn")], s.stt_model, self._set("stt_model")))

    def _talk(self, lay: QVBoxLayout) -> None:
        s = self.host.store.settings
        self._line(lay, "Khi nào nói", "", Segments([("all", "Luôn nói"), ("important", "Khi cần"), ("silent", "Chỉ hiện chữ")],
                                                      s.speak_mode, self._set("speak_mode")))
        self._line(lay, "Nhịp nói", "", Segments([("slow", "Chậm rãi"), ("normal", "Tự nhiên"), ("fast", "Nhanh")], s.pace, self._set("pace")))
        bar = QSlider(Qt.Horizontal, minimum=20, maximum=150, value=round(s.voice_volume * 100))
        now = label("", "body")
        now.setFixedWidth(46)
        now.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        now.setText(f"{bar.value()}%")
        bar.valueChanged.connect(lambda v: now.setText(f"{v}%"))
        bar.sliderReleased.connect(lambda: self._set("voice_volume")(bar.value() / 100))
        title = label("Âm lượng giọng nói")
        title.setFixedWidth(150)
        lay.addLayout(row(title, bar, now, stretch=False, spacing=14))
        lay.addWidget(rule())
        self._line(lay, "Khi bạn nhờ", "", Segments([("act", "Làm giúp luôn"), ("guide", "Chỉ hướng dẫn")], s.mode, self._set("mode")))
        self._line(lay, "Chế độ chuột/phím (Windows)",
                   "Song song: giữ con trỏ của bạn | Chạy nền: UIA & PostMessage | Trực tiếp: điều khiển chuột thật.",
                   Segments([("coexist", "Song song"), ("background", "Chạy nền"), ("drive", "Trực tiếp")],
                            s.input_mode, self._set("input_mode")))
        self._line(lay, "Con trỏ chuột riêng", "Hiện con trỏ Midnight Sapphire riêng khi trợ lý di chuyển và bấm.",
                   Switch(s.virtual_cursor, self._set("virtual_cursor")))
        self._line(lay, "Không dừng khi bạn di chuột", "Bạn vẫn di chuyển chuột của mình bình thường mà không ngắt việc đang làm.",
                   Switch(s.coexist_mouse, self._set("coexist_mouse")))
        lay.addWidget(label("Tên gọi", "h2"))
        g = QGridLayout()
        g.setSpacing(10)
        for n, (title, key) in enumerate((("Tên trợ lý", "assistant_name"), ("Gọi bạn là", "pet_name"))):
            e = QLineEdit(getattr(s, key), objectName="field")
            e.editingFinished.connect(lambda e=e, key=key: e.text().strip() and e.text().strip() != getattr(
                self.host.store.settings, key) and self._set(key)(e.text().strip()))
            box = QVBoxLayout()
            box.setSpacing(5)
            box.addWidget(label(title, "small"))
            box.addWidget(e)
            g.addLayout(box, n // 2, n % 2)
        lay.addLayout(g)
        lay.addWidget(label("Cách nói chuyện thì cứ bảo trực tiếp bằng lời, ví dụ “nói ngắn gọn hơn” hoặc “khi tôi đang gõ thì đừng nói”.", "body"))

    def _brain(self, lay: QVBoxLayout) -> None:
        s = self.host.store.settings
        active = getattr(self.host.brain, "resolved_spec", "") or f"{s.provider}:{s.model}"
        self._line(lay, "Nhà cung cấp AI (Freefall)", f"Đang dùng: {active}",
                   Segments([("auto", "Tự động"), ("chatgpt", "ChatGPT"), ("openrouter", "OpenRouter"),
                             ("openai", "OpenAI"), ("anthropic", "Claude"), ("gemini", "Gemini"),
                             ("deepseek", "DeepSeek"), ("ollama", "Ollama"), ("fake", "Demo")],
                            s.provider, self._switch_provider))
        if s.provider == "auto":
            lay.addWidget(label("Tự chọn theo thứ tự chuẩn Freefall: API key (OpenAI/OpenRouter/Claude/DeepSeek/Gemini/Vercel) → Codex CLI (`codex login`) → Ollama → Demo.", "body"))
        elif s.provider in ("chatgpt", "codex"):
            lay.addWidget(label("Dùng gói ChatGPT qua Codex CLI đã đăng nhập (`codex login`), không cần API key.", "body"))
        elif s.provider == "fake":
            lay.addWidget(label("Chế độ Demo ngoại tuyến (`fake:demo`), không cần mạng hay API key.", "body"))
        if s.provider not in ("fake",):
            env_name = providers.ENV_KEYS.get(s.provider, "")
            g = QGridLayout()
            g.setSpacing(10)
            fields = [
                ("Model chính", "model", providers.DEFAULT_MODELS.get(s.provider, "tự động"), False),
                ("Model việc khó (tùy chọn)", "hard_model", providers.DEFAULT_MODELS.get(s.provider, "tùy chọn"), False),
                ("API Key", "api_key", f"Hoặc biến môi trường {env_name}" if env_name else "Không bắt buộc", True),
                ("Base URL (tùy chọn)", "base_url", providers.DEFAULT_BASE_URLS.get(s.provider, ""), False),
            ]
            for n, (title, key, placeholder, secret) in enumerate(fields):
                e = QLineEdit(getattr(s, key), objectName="field", placeholderText=placeholder)
                if secret:
                    e.setEchoMode(QLineEdit.Password)
                e.editingFinished.connect(lambda e=e, key=key: e.text().strip() != getattr(
                    self.host.store.settings, key) and self._set(key)(e.text().strip()))
                box = QVBoxLayout()
                box.setSpacing(5)
                box.addWidget(label(title, "small"))
                box.addWidget(e)
                g.addLayout(box, n // 2, n % 2)
            lay.addLayout(g)
            lay.addWidget(rule())
        self._line(lay, "Tăng tốc độ ảnh màn hình (FrameRing)", "Giữ bộ đệm khung hình nhẹ khi micro đang bật.",
                   Switch(s.frame_ring, self._set("frame_ring")))
        self._line(lay, "Khởi động cùng Windows", "", Switch(self.host.autostart_on(), lambda _v: self.host.toggle_autostart()))
        lay.addLayout(row(Button("Mở thư mục dữ liệu", on=lambda: os.startfile(self.host.store.folder))))

    def _switch_provider(self, prov: str) -> None:
        s = self.host.store.settings
        changes: dict[str, str] = {"provider": prov}
        if prov != s.provider:
            changes["model"] = providers.DEFAULT_MODELS.get(prov, "") if prov != "auto" else ""
            changes["hard_model"] = ""
            changes["base_url"] = providers.DEFAULT_BASE_URLS.get(prov, "") if prov == "ollama" else ""
        self.host.store.update(changes, by_user=True)
        self._page(self.at)

    def _history(self, lay: QVBoxLayout) -> None:
        name = self.host.store.settings.assistant_name or "Vesper"
        said = [r for r in self.host.brain.recent if not r[0].startswith(OVERHEARD)][::-1]
        if not said:
            lay.addWidget(label(f"Chưa có gì. Bấm Ctrl phải rồi nói với {name} nhé.", "body"))
            return
        for you, reply in said:
            if you.startswith("["):
                you = f"({name} báo việc đang canh)"
            lay.addWidget(label(you, "body"))
            lay.addWidget(label("Đã làm xong, không nói gì." if reply == "(did it without speaking)" else shown(reply)))
            lay.addWidget(rule())
        lay.addLayout(row(Button("Xóa lịch sử", on=self._forget)))

    def _forget(self) -> None:
        self.host.brain.forget_recent()
        self._page(self.at)
