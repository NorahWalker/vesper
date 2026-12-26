"""A whole Vesper at a pretend desk: the real Host, Brain, Live, Actor, Hands and speech queue.

Only the outside is made up: the model says what the test wrote, the screen is one empty picture, keys and clicks land in
a list, and speech is text. No microphone, no network, no window, no real input. `Desk.say` goes the whole way of spoken words:
sound into the real Ears and Hearing, where only the two recognisers are scripted, and from there into Host.heard.
"""

from __future__ import annotations

import asyncio
import re
import threading
import time
from types import SimpleNamespace as N

import httpx
import numpy as np
import pytest
from PIL import Image

from vesper import app, demo, providers
from vesper.config import Store
from vesper.providers import _http, openai_responses
from vesper.providers.base import StreamTiming
from vesper.win import inputs, windows
from vesper.voice.ears import BLOCK, RATE
from vesper.win.screen import Element, View

SILENCE = object()  # the model never says another word
KEYS = {0x10: "shift", 0x11: "ctrl", 0x0D: "enter", 0x41: "a", 0x42: "b", 0x12: "alt", 0x5B: "win", 0xE8: "nothing"}
PLACES = {0x2A: "left shift", 0x36: "right shift"}  # a replay says where the key is, not what it is
BUTTONS = {0x0002: "+left", 0x0004: "-left", 0x0008: "+right", 0x0010: "-right"}
WINDOW = windows.Win(7, "Untitled - Notepad", "notepad.exe", 4242, (0, 0, 800, 600), False)


class Scripted:
    """The model. One reply per request: pieces of text, an error to raise, or SILENCE."""

    name, base_url, coordinate_space = "scripted:model", "", "pixels"

    def __init__(self, *replies) -> None:
        self.replies, self.asked, self.let_go = list(replies), [], 0
        self.timing = StreamTiming()

    async def stream(self, messages, *, images=(), max_tokens=900):
        self.timing = StreamTiming()
        self.asked.append("\n".join(m.content for m in messages))
        try:
            for piece in self.replies.pop(0) if self.replies else ["Sure.\n"]:
                if piece is SILENCE:
                    await asyncio.Event().wait()
                if isinstance(piece, Exception):
                    raise piece
                yield piece
                await asyncio.sleep(0)
        except (asyncio.CancelledError, GeneratorExit):
            self.let_go += 1
            raise


class Wire(httpx.AsyncByteStream):
    """The body of an answer from the internet: text pieces as Claude streams them, then an error, SILENCE or a proper end."""

    def __init__(self, *pieces) -> None:
        self.pieces, self.closed = pieces, False

    async def __aiter__(self):
        for p in self.pieces:
            if p is SILENCE:
                await asyncio.Event().wait()
            if isinstance(p, Exception):
                raise p
            yield b"data: " + p.encode() + b"\n\n"

    async def aclose(self) -> None:
        self.closed = True


def pretend_internet(monkeypatch, *answers) -> list:
    """The real providers talk to this. An answer is a Wire, or an error that comes instead of one. Returns the requests that were made."""
    left, made = list(answers), []

    def reply(request):
        made.append(request)
        a = left.pop(0)
        if isinstance(a, Exception):
            raise a
        return httpx.Response(200, stream=a)

    def client(base_url=""):
        return httpx.AsyncClient(transport=httpx.MockTransport(reply))
    monkeypatch.setattr(_http, "client", client)
    monkeypatch.setattr(openai_responses, "client", client)
    return made


class Desk:
    def __init__(self, monkeypatch, folder, model) -> None:
        self.model, self.sent, self.said, self.shown = model, [], [], []
        self.looking, self.may_look = threading.Event(), threading.Event()
        self.may_look.set()
        self.elements: list[Element] = []
        self._outside(monkeypatch)
        ui = type("Ui", (), {"__getattr__": lambda s, name: N(emit=lambda *a: self.shown.append((name, *a)))})()
        store = Store(folder)
        store.settings.provider, store.settings.frame_ring = "fake", False
        self.host = h = app.Host(store, ui)
        h.loop = asyncio.get_running_loop()
        h.voice.player = N(playing=False, quieter=False, open=lambda: None, put=lambda a: None, clear=lambda: None, close=lambda: None)
        h.eyes.look = self.look
        h.eyes.uia = N(focused_password=lambda: False)
        h.eyes.thumb = lambda size=(160, 90): Image.new("L", size)
        h.eyes.settle = lambda *a, **k: None
        h.eyes.still_there = lambda view, rect: True

    def _outside(self, monkeypatch) -> None:
        def speak(voice, text, cancelled=lambda: False):
            self.said.append(text)
            return iter(())
        monkeypatch.delenv("VESPER_PROVIDER", raising=False)
        monkeypatch.delenv("FREEFALL_PROVIDER", raising=False)
        monkeypatch.setattr(providers, "get_provider", lambda *a, **k: self.model)
        monkeypatch.setattr(app.Voice, "synth", speak)
        monkeypatch.setattr(app.Voice, "_watch", lambda voice: None)
        monkeypatch.setattr(inputs, "_send", self._send)
        monkeypatch.setattr(demo, "_send", self._send)  # a replay has its own way out
        monkeypatch.setattr(inputs, "cursor", lambda: (5, 5))
        monkeypatch.setattr(inputs, "virtual_screen", lambda: (0, 0, 800, 600))
        for name, value in dict(foreground=WINDOW, list_windows=[WINDOW], at=7, is_elevated=False, focus=True).items():
            monkeypatch.setattr(windows, name, lambda *a, v=value: v)

    def _send(self, *items) -> None:
        for i in items:
            if i.type == 1:
                key = f"text {chr(i.ki.wScan)}" if i.ki.dwFlags & 4 else PLACES[i.ki.wScan] if i.ki.dwFlags & 8 else KEYS.get(i.ki.wVk, hex(i.ki.wVk))
                self.sent.append(("-" if i.ki.dwFlags & 2 else "+") + key)
            elif name := BUTTONS.get(i.mi.dwFlags):
                self.sent.append(name)

    def look(self, with_elements: bool = True) -> View:
        """Blocks while the test keeps `may_look` clear, as a slow app does."""
        self.looking.set()
        assert self.may_look.wait(5)
        return View(Image.new("RGB", (800, 600)), (0, 0), 1.0, WINDOW, list(self.elements))

    # -- what tests do ---------------------------------------------------
    def hear(self, text: str) -> asyncio.Task:
        return asyncio.ensure_future(self.host.handle(text, "vi"))

    async def say(self, main: str, second: str | None = None, *, seconds: float = 1.4, over: bool = True) -> None:
        """Spoken into the microphone. `main`: what the first recogniser writes; `second`: the Vietnamese one, which knows no
        punctuation. While it is being said each has only the first part of it. `over`: False when the user goes on talking."""
        h, ears = self.host, self.host.ears
        second = " ".join(re.sub(r"[^\w\s]", " ", main).lower().split()) if second is None else second
        blocks, rng = int(seconds * RATE / BLOCK), np.random.default_rng(1)

        def part(text: str, x) -> list[str]:
            words = text.split()
            return words[:max(1, round(len(words) * min(1.0, len(x) / (0.9 * blocks * BLOCK))))]
        h.hearing.wide = lambda x, language=None: " ".join(part(main, x))
        h.hearing.viet = second if callable(second) else lambda x: [(w, i * 0.2) for i, w in enumerate(part(second, x) if second else [])]

        def talk() -> None:
            ears.on = True  # and never opened: no device
            for loud, n in ((True, blocks), (False, 80 if over else 0)):
                for _ in range(n):
                    if not loud and not ears.recording:
                        break
                    ears.on_audio((rng.normal(0, 1, BLOCK) * (0.3 if loud else 0.0005)).astype(np.float32))
                    time.sleep(0.003)
        await asyncio.to_thread(talk)
        if over:
            await until(lambda: not ears.recording and not ears._writing, what="the words are text")
            await asyncio.sleep(0.02)

    async def stop(self) -> None:
        """As Esc twice does it: from a thread of its own."""
        await asyncio.to_thread(self.host.stop_all)

    @property
    def idle(self) -> bool:
        return not self.host.occupied and not self.host.brain.lock.locked()

    @property
    def held(self) -> list[str]:
        """Keys and buttons that are down right now."""
        down: list[str] = []
        for s in self.sent:
            down.append(s[1:]) if s[0] == "+" else down.remove(s[1:]) if s[1:] in down else None
        return down


async def until(true, seconds: float = 2.0, what: str = "") -> None:
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, f"did not happen within {seconds:.0f}s: {what}"
        await asyncio.sleep(0.005)


async def quiet() -> None:
    """Long enough for anything that is still on its way to arrive."""
    await asyncio.sleep(0.15)


def steps_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name == "steps"]


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 12))


@pytest.fixture
def desk(monkeypatch, tmp_path):
    """desk(model) inside a running loop gives a Desk."""
    made: list[Desk] = []

    def make(*replies, model=None) -> Desk:
        made.append(Desk(monkeypatch, tmp_path, model or Scripted(*replies)))
        return made[-1]
    yield make
    for d in made:
        d.may_look.set()
        d.host.voice.close()
        d.host.pool.shutdown(wait=False)
        d.host.hearing.pool.shutdown(wait=False)
