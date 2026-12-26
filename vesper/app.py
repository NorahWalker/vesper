"""Puts Vesper together: ears -> instant commands or the mind -> hands and voice."""

from __future__ import annotations

import asyncio
import concurrent.futures
import difflib
import logging
import os
import random
import re
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from PIL import Image
from rapidfuzz import fuzz

from . import addressed, demo, first_press, instant, prompt, redact, safety, tools
from .acts import Actor, BadStep, Run, Step, parse
from .brain import OVERHEARD, Brain
from .config import ROOT, Store
from .games.play import GameError, Gamer, Result, Spec, area, detect_play_region, find_board, screen_grabber
from .games.sight import learn_fonts
from .ink import Ink
from .live import Live
from .places import Places
from .voice import chime
from .voice.ears import Ears, Heard
from .voice.hearing import Hearing
from .voice.tts import Voice
from .win import windows
from .win.hook import InputMonitor
from .win.inputs import Hands, InputBlocked, Stopped, Takeover, cursor, key_down, parse_combo
from .win.pointer import Mark, Pointer, strip, under
from .win.ring import FrameRing
from .win.screen import Eyes, View, to_jpeg
from .win.windows import fold

log = logging.getLogger("vesper")

_GAME_TITLE = re.compile(r"2048|tetris|snake|pac-?man|sokoban|\bgames?\b|trò chơi", re.I)
FOLLOW_UP_S = 8.0  # when the name is needed: how long after a reply it is not
SAME_BREATH_S = 5.0  # words this soon after the last ones, with nothing said or done yet, belong to them
_NOD = re.compile(r"(u|uh|uhm|um|ok|oke|okay|da|vang|a|o|ha|yeah|yep|uh huh|hm+|roi|duoc|duoc roi|tot|good|nice|cool)( (roi|nhe|em|chi))?")

_OTHER_SCREEN = re.compile(r"\b(?:man hinh (?:phu|thu hai|hai|2|kia|con lai|ben (?:kia|canh|tren|duoi|trai|phai)|tren|duoi)|(?:second|other|secondary|upper|top|left|right) (?:screen|monitor|display)|"
                           r"(?:both|all) (?:screens|monitors|displays)|(?:ca )?hai man hinh)\b")

# Apps whose work is a picture: there the mind always gets to see it.
_VISUAL = {"adobe premiere pro.exe", "afterfx.exe", "photoshop.exe", "illustrator.exe", "capcut.exe", "resolve.exe", "blender.exe", "obs64.exe", "figma.exe",
           "canva.exe", "krita.exe", "mspaint.exe", "paintdotnet.exe", "unrealeditor.exe", "unity.exe", "vegas.exe", "fl64.exe", "cinema 4d.exe"}
_SIGHT = re.compile(r"\b(?:nhin|xem|thay|hinh|anh|icon|bieu tuong|mau|xanh|do|vang|tim|hong|trang|den|cam|goc|ben (?:trai|phai|tren|duoi|canh)|o (?:tren|duoi|giua)|phia|dau tien|cuoi cung|"
                    r"thu (?:hai|ba|tu|nam)|man hinh|giao dien|trong (?:the nao|ra sao|nhu)|dep|xau|keo|video|bieu do|loi|sai|nham|khong phai|cai gi|gi (?:vay|the|day)|"
                    r"look|see|watch|seeing|picture|image|photo|icon|colou?r|red|blue|green|yellow|orange|purple|pink|white|black|left|right|corner|top|bottom|middle|screen|drag|design|layout|"
                    r"first|second|third|last|next to|above|below|error|wrong|chart|graph|video|what is|whats)\b")


def _named(w: windows.Win, said: str) -> bool:
    """The user's words contain the name of this window's app or of what is open in it."""
    t = f" {fold(said)} "
    names = [fold(w.exe).removesuffix(".exe")] + [fold(p) for p in re.split(r" [-–—|·] ", w.title)]
    return any(len(n) >= 4 and (f" {n} " in t or len(n) >= 8 and fuzz.partial_ratio(n, t) >= 88) for n in names)


# Her own words for moments that do not go through the mind, never the same one twice in a row.
LINES = {
    "here": ("Yeah?", "I'm here.", "Mm-hm?", "Right here."),
    "deep": ("Okay, this one I actually have to think about. Hang on.", "Hm. Give me a minute with this one.",
             "Let me think that through properly."),
    "confirm": ("Hey, look at this for a second. Yes or no?", "This one I want your okay on.", "Quick check before I do this."),
    "quiet": ("Okay, zipping it.", "Going quiet."),
    "important": ("Got it. Only when it matters.",),
    "loud": ("Okay, I'm back.", "Talking again."),
    "watching": ("Okay, go ahead. I'm watching.", "Show me. I'm watching.", "Go on, I've got my eyes on it."),
    "watched": ("Got it.", "Okay, I've got that.", "Yep, saw all of it."),
    "played": ("Done.", "There, all done.", "Okay, that's all of them."),
    "hidden": ("Okay, I'm out of sight. Just call me.", "Gone. Say my name when you want me back.", "Hiding. I can still hear you."),
    "back": ("I'm right here.", "Here I am.", "Back."),
    "declined": ("Okay, leaving it.", "Alright, I won't.", "Okay, not doing that."),
    "opening": ("Opening it now.", "On it, opening that.", "Okay, it's coming up."),
}


@dataclass
class Ask:
    """One thing to do. They are done one after another, in the order they were said."""

    text: str
    lang: str = "vi"
    at: float = field(default_factory=time.perf_counter)
    end: float = 0.0  # when the user had finished saying it
    kind: str = "say"  # say | report (a background job has news) | play (repeat a recording)
    instead: bool = False  # the user changed their mind about what was being done
    play: dict = field(default_factory=dict)
    other: str = ""  # what the second pair of ears understood
    marks: list[Mark] = field(default_factory=list)  # what the user pointed at while saying it
    view: View | None = None  # a look at the screen that was already taken for it
    hint: str = ""  # what is already known about it
    sure: bool = True  # it is meant for Vesper; otherwise the mind decides that first
    called: bool = True  # by name, or typed
    early_keys: set[str] = field(default_factory=set)  # instant actions already executed mid-speech


def _doing(s: Step) -> str:
    """A few words beside the orb about the step she is on."""
    words = {"click": "bấm", "move": "đưa chuột", "drag": "kéo", "scroll": "cuộn", "type": "gõ chữ", "paste": "dán", "press": f"phím {s.text}", "open": f"mở {Path(s.text).name or s.text}",
             "focus": f"sang {s.text}", "wait": "chờ", "settle": "chờ", "ink": "viết lên màn hình", "every": f"lặp {s.count} lần"}
    return words.get(s.verb, "")[:30]


class Host:
    """Everything the parts need from each other. Methods are safe from any thread."""

    stops = 0  # how often everything was stopped, for what is asked for but not in the queue yet

    def __init__(self, store: Store, bridge) -> None:
        self.store, self.ui = store, bridge
        self.hook = InputMonitor(on_double_esc=self._on_double_esc)
        self.hands = Hands(
            lambda: store.settings.input_mode == "coexist" and store.settings.coexist_mouse,
            bridge.cursor.emit,
            user_event_count=lambda: self.hook.user_key_count,
        )
        self.eyes = Eyes()
        self.ring = FrameRing(self.eyes)
        if store.settings.frame_ring:
            self.eyes.attach_ring(self.ring)
        self._last_brain_cfg = (
            store.settings.provider,
            store.settings.model,
            store.settings.hard_model,
            store.settings.api_key,
            store.settings.base_url,
        )
        self.apps = windows.AppIndex()
        self.focus_log = windows.FocusLog()
        self.pool = concurrent.futures.ThreadPoolExecutor(6, "vesper")
        self.actor = Actor(self.hands, self.eyes, self.apps, lambda: store.settings, self.confirm, bridge.point.emit)
        self.voice = Voice(lambda: store.settings, self._speaking, bridge.level.emit)
        self.hearing = Hearing(lambda: store.settings)
        self.hearing.voice_gave_way = lambda: self.voice.natural is None
        self.pointer = Pointer(self.eyes, lambda: self.voice.fullscreen)
        self.actor.marks = self.pointer.marks
        self.ink = Ink(bridge.ink.emit)  # what she has written on the glass over the screen
        self.actor.ink = self.ink
        self.inked = False  # that was the last thing she did, so "bigger" is about it
        self.keys_until = 0.0  # till then "left" and "up" are keys to press
        self.dictating = False  # what is said is typed
        self.following = ""  # what to do with the conversation she listens to
        self.talk: list[str] = []  # what was said there since she last worked on it
        self.places = Places()
        self.ears = Ears(lambda: store.settings, self.hearing, self.heard, bridge.level.emit, self.problem,
                         muted=lambda: self.voice.speaking or time.monotonic() - self.spoke_until < 0.35,
                         on_pause=self._look_early, on_barge=self._barge, on_start=self._on_speech_start,
                         patience=self.patience, on_partial=self._on_partial)
        self._early_done: list[str] = []
        self._early_keys: set[str] = set()
        self.live: Live | None = None  # the steps of the current request
        self.did = ""  # how the last request's steps went, for the mind's next one
        self.hidden = False  # the user sent the orb away; it comes back when Vesper is called
        self.jobs = tools.Jobs(self)
        self.brain = Brain(self)
        self.loop = asyncio.new_event_loop()
        self.said = ""  # the user's own words that authorize the current work
        self.last_reply, self.last_said, self.replied_at = "", "", 0.0
        self.overheard: deque[tuple[float, str]] = deque(maxlen=5)  # not said to Vesper, but it may matter in a moment
        self.todo: deque[Ask] = deque()  # said while Vesper was busy, waiting for their turn
        self.working = False
        self.playing = False
        self.current: Ask | None = None  # what the mind is on, while it has neither said nor done anything about it
        self.shelf = demo.Shelf(store.folder)
        self.recorder = demo.Recorder(self.eyes, self._mic_vk, lambda: self.demo_stop())
        self.player = demo.Player(self.hands, self.actor._front, self._mic_vk, lambda: store.settings.coexist_mouse, lambda: self.stopping)
        self.gamer = Gamer(self.hands, self.actor._front, self._mic_vk, under=windows.at, find_text=self._find_text,
                           coexist=lambda: store.settings.coexist_mouse, stopped=lambda: self.stopping)
        self.runs: demo.Player | Gamer = self.player  # which of the two is at work while `playing`
        self.demo_at = 0.0  # when a recording was last made or played, for "again"
        self.then: int | None = None  # repeat this often as soon as the user has finished showing
        self._demo_lock = threading.Lock()
        self._line = ""
        self.stopping = False
        self.ready = False
        self.spoke_until = 0.0
        self.follow_until = 0.0
        self.view_job: concurrent.futures.Future | None = None
        self.view_at = 0.0
        self.t_end = 0.0
        self._confirm_lock = threading.Lock()
        self._confirm: threading.Event | None = None
        self._answer = False
        self._quit = False
        store.on_change.append(self._changed)

    # -- life cycle ------------------------------------------------------
    def start(self) -> None:
        self.apps.start()
        self.places.start()
        self.hook.start()
        threading.Thread(target=self._run_loop, daemon=True, name="mind").start()
        threading.Thread(target=self._keys, daemon=True, name="keys").start()
        threading.Thread(target=self._load, daemon=True, name="loader").start()

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def spawn(self, coro) -> None:
        def done(f) -> None:
            if not f.cancelled() and f.exception():
                log.error("task failed", exc_info=f.exception())
        asyncio.run_coroutine_threadsafe(coro, self.loop).add_done_callback(done)

    def _load(self) -> None:
        """Start ears, voice and mind together; each reports its own problem."""
        self.ui.state.emit("loading")
        self.ui.caption.emit("Waking up…", True)
        t = time.perf_counter()

        def mind() -> None:
            asyncio.run_coroutine_threadsafe(self._start_brain(), self.loop).result(90)

        self.voice.reserve = 3000 if self.hearing.wants_card else 1300
        jobs = {"tai": self.pool.submit(self.hearing.load), "giọng nói": self.pool.submit(self.voice.warm_up),
                "bộ não (Freefall)": self.pool.submit(mind)}
        bad = []
        for name, j in jobs.items():
            try:
                j.result(180)
            except Exception as e:  # noqa: BLE001 - shown to the user
                log.exception("%s failed to start", name)
                bad.append(f"{name}: {e}")
            self.voice.reserve = 0  # speech recognition comes first in the list, so it has its share now
        if self.voice.last_error:
            bad.append(f"giọng nói: {self.voice.last_error}")
        self.ready = True
        log.info("ready in %.1fs", time.perf_counter() - t)
        if bad:
            self.problem("\n".join(bad))
        else:
            self.ui.caption.emit("Hey, I'm up. Tap Right Ctrl and talk to me.", True)
            self.rest()
        try:  # the digits of every font on this PC, for games with numbers; a few seconds, nobody waits for it
            log.info("knows the digits of %d fonts", learn_fonts())
        except Exception:  # noqa: BLE001 - the usual fonts are known without it
            log.exception("could not learn the fonts of this PC")

    async def _start_brain(self) -> None:
        await self.brain.start()
        await self.brain.warm_up()

    def quit(self) -> None:
        if self._quit:
            return
        self._quit = True
        self.stop_all()
        self.jobs.stop_all()
        self.ears.close()
        self.pointer.stop()
        if ring := getattr(self, "ring", None):
            ring.stop()
        if hook := getattr(self, "hook", None):
            hook.stop()
        self.hearing.close()
        self.voice.close()
        try:
            asyncio.run_coroutine_threadsafe(self.brain.close(), self.loop).result(4)
        except Exception as e:  # noqa: BLE001 - quitting anyway
            log.warning("closing the brain: %s", e)
        self.ui.quit.emit()

    def _on_double_esc(self) -> None:
        if self.recorder.on:
            self.demo_stop()
        else:
            self.stop_all()

    # -- small services --------------------------------------------------
    @property
    def occupied(self) -> bool:
        """In the middle of something: what the user says now waits for its turn."""
        return self.working or self.brain.busy

    def _mic_vk(self) -> int:
        return parse_combo(self.store.settings.mic_key)[0]

    def line(self, about: str) -> str:
        self._line = random.choice([x for x in LINES[about] if x != self._line] or LINES[about])
        return self._line

    def rest(self) -> None:
        """Nothing is being done: the orb shows only whether Vesper is listening."""
        if ring := getattr(self, "ring", None):
            ring.set_active(bool(self.ears.on or self.occupied) and getattr(self.store.settings, "frame_ring", True))
        self.ui.state.emit("watching" if self.recorder.on else "acting" if self.playing else
                           "thinking" if self.occupied and not self.stopping else "listening" if self.ears.on else "idle")

    def show_card(self, title: str, md: str) -> None:
        self.ui.card.emit(title, md)

    def problem(self, message: str) -> None:
        log.warning("problem: %s", message)
        self.ui.state.emit("problem")
        self.ui.caption.emit(message, True)

    def speak_now(self, text: str) -> None:
        if not self.stopping:
            self.ui.caption.emit(text + "\n", False)
            if self.store.settings.speak_mode == "all":
                self.voice.say(text)

    async def check_picture(self, img, claim: str) -> bool:
        return await self.brain.picture_shows(img, claim)

    def _speaking(self, on: bool) -> None:
        if on:
            self.ui.state.emit("speaking")
            return
        self.spoke_until = time.monotonic()
        self.follow_until = time.monotonic() + FOLLOW_UP_S
        self.rest()

    def _changed(self, s) -> None:
        cfg = (
            getattr(s, "provider", "antigravity"),
            getattr(s, "model", ""),
            getattr(s, "hard_model", ""),
            getattr(s, "api_key", ""),
            getattr(s, "base_url", ""),
        )
        if cfg != getattr(self, "_last_brain_cfg", cfg):
            self._last_brain_cfg = cfg
            self.spawn(self.brain.reconfigure())
        if ring := getattr(self, "ring", None):
            self.eyes.attach_ring(ring if getattr(s, "frame_ring", True) else None)
            ring.set_active(bool(self.ears.on or self.occupied) and getattr(s, "frame_ring", True))
        self.ui.refresh.emit()

    # -- asking for permission -------------------------------------------
    def confirm(self, reason: str) -> bool:
        """Blocks a worker thread until the user answers. No answer means no."""
        with self._confirm_lock:
            if self.stopping:
                return False
            ev = threading.Event()
            self._answer, self._confirm = False, ev
            self.brain.acted = True  # nobody is asked the same thing twice because the connection broke
            s = self.store.settings
            self.ui.confirm.emit(safety.in_vietnamese(reason))
            if s.speak_mode != "silent":
                self.voice.say(self.line("confirm"))
            ev.wait(s.confirm_timeout_s)
            self._confirm = None
            self.ui.confirm_done.emit()
            log.info("confirm %s: %s", "YES" if self._answer else "no", reason[:120].replace("\n", " "))
            return self._answer

    def answer(self, yes: bool) -> None:
        ev = self._confirm
        if ev:
            self._answer = yes
            ev.set()

    # -- stop ------------------------------------------------------------
    def stop_all(self) -> None:
        """Hands, voice and thinking stop now, and nothing waits any longer."""
        self.dictating, self.following = False, ""
        self.stops += 1
        self.todo.clear()
        self.stopping = True  # after the queue is empty: a request that `_work` took from it just before still sees this
        for j in list(self.jobs.items.values()):  # nor may anything happen by itself later
            if j.get("acts") and j["status"] == "running":
                self.loop.call_soon_threadsafe(self.jobs.stop, j["id"])
        self.ui.waiting.emit(0)
        self.hands.stop()
        self.answer(False)
        self.voice.interrupt()
        self.spawn(self.brain.interrupt())
        self.rest()

    # -- keys ------------------------------------------------------------
    def _keys(self) -> None:
        mic = parse_combo(self.store.settings.mic_key)[0]
        combo = parse_combo(self.store.settings.type_hotkey)
        modifiers = (mic, 0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5)
        others = [1, 2, 4] + [vk for vk in range(0x08, 0xDF) if vk not in modifiers]
        down = alone = combo_was = esc_was = False
        before: set[int] = set()  # held already when the key went down, such as W in a game: not a shortcut
        since = last_esc = tick = 0.0
        while not self._quit:
            time.sleep(0.008)
            now = time.monotonic()
            held = key_down(mic)
            if held and not down:
                down, since, alone, before = True, now, True, {v for v in others if key_down(v)}
            elif held and alone:
                now_down = {v for v in others if key_down(v)}
                alone = now_down <= before  # otherwise a shortcut such as Right Ctrl + C
                before &= now_down
            elif not held and down:
                down = False
                if alone and now - since < 0.8:
                    self.toggle_mic()
            c = all(key_down(v) for v in combo)
            if c and not combo_was:
                self.ui.ask_text.emit()
            combo_was = c
            esc = key_down(0x1B)
            if esc and not esc_was and now - self.hands.last_injected_esc > 0.15:
                if now - last_esc < 0.6:
                    log.info("Esc twice")
                    self.demo_stop() if self.recorder.on else self.stop_all()
                last_esc = now
            esc_was = esc
            if now - tick > 0.7:
                tick = now
                self.focus_log.poll()
                self.voice.fullscreen = self.hearing.fullscreen = full = windows.fullscreen_in_front()
                self.ui.fullscreen.emit(full)
                minutes = self.store.settings.mic_auto_off_min
                if self.ears.on and minutes and now - max(self.ears.last_voice, self.spoke_until) > minutes * 60 \
                        and not self.occupied and not self.recorder.on:
                    self.mic(False)
                    self.ui.caption.emit(f"Nothing for {minutes} minutes, so I turned the mic off.", True)

    def toggle_mic(self) -> None:
        self.mic(not self.ears.on)

    def mic(self, on: bool) -> None:
        """The microphone is open only while the user has it switched on."""
        if on and (not self.ready or not self.hearing.ready):
            self.ui.caption.emit("One sec, still waking up…" if not self.ready else
                                 "I can't hear yet, speech recognition isn't running. Press Ctrl+Alt+E and type to me.", True)
            return
        if on:
            if not self.ears.turn_on():
                return
            self.pointer.start()
            if (ring := getattr(self, "ring", None)) and getattr(self.store.settings, "frame_ring", True):
                ring.set_active(True)
        else:
            self.ears.turn_off()
            self.pointer.stop()
            if (ring := getattr(self, "ring", None)) and not self.occupied:
                ring.set_active(False)
        log.info("microphone %s", "on" if on else "off")
        if self.store.settings.chimes:
            chime.play(on, self.store.folder / "sounds")
        self.ui.mic.emit(on)
        if not self.occupied and not self.voice.busy:
            self.rest()

    def _barge(self) -> None:
        """Someone seems to talk over Vesper: lower the voice until the words are known, then go on."""
        self.voice.player.quieter = True

    def _look_early(self) -> None:
        """Look at the screens while the words are being recognised, so the mind does not wait for it."""
        if self.view_job and not self.view_job.done():
            return
        self.view_at, self.view_job = time.monotonic(), self.pool.submit(self.eyes.look)

    def patience(self, text: str) -> float:
        """How long the user has to be quiet after these words before Vesper acts on them."""
        _, rest = instant.strip_name(text, self.store.settings.assistant_name)
        if instant.unfinished(rest):
            return 1.1
        if not rest.strip():
            return 0.9  # only her name: what is wanted usually follows
        if instant.keys(rest) and self._keys_meant():
            return 0.2
        cmd = instant.match(rest, app_match=self.apps.match)
        if cmd:
            return 0.24 if cmd.action == "stop" else 0.32
        if instant.hides(rest) or instant.shows(rest) or instant.finished(rest) == "":
            return 0.32
        if self.playing and instant.pace(rest) or self.inked and instant.ink(rest):
            return 0.28
        if len(rest.split()) <= 5 and not instant.unfinished(rest):
            return 0.42
        return 0.55
        # The mind may start early: when the user goes on after all, what comes belongs to the same request (see Live.hold).
        return 0.55 if self.dictating else 0.4

    # -- hiding ----------------------------------------------------------
    def hide(self, on: bool) -> None:
        """Out of sight, still listening and working."""
        if on != self.hidden:
            log.info("the orb is %s", "hidden" if on else "back")
            self.hidden = on
            self.ui.hidden.emit(on)

    def toggle_hidden(self) -> None:
        """From the menu."""
        self.hide(not self.hidden)

    # -- what the user says ----------------------------------------------
    def typed(self, text: str) -> None:
        from .voice.tts import language_of

        self.t_end = time.perf_counter()
        self.spawn(self.handle(text, language_of(text)))

    def _on_speech_start(self) -> None:
        self._early_done.clear()
        self._early_keys.clear()
        self.pointer.refresh()

    def _open_early(self, name: str) -> None:
        self.actor._open(name)
        self.view_job = None  # force a fresh screenshot of the newly opened app

    def _scroll_early(self, notches: float) -> None:
        self.hands.begin()
        self.hands.scroll(notches)
        self.view_job = None

    def _halts(self, *heard: str, over: bool = True) -> bool:
        """Vesper has something to stop, and one of these says so. `heard`: the same words as each recogniser wrote them.
        `over`: the sentence is; before that a "thôi" may still become "thôi được, làm tiếp đi"."""
        if self.dictating and not self.occupied:  # words to type
            return False
        busy = self.occupied or self.todo or self.voice.busy or any(j.get("acts") and j["status"] == "running" for j in list(self.jobs.items.values()))
        name = self.store.settings.assistant_name
        return bool(busy) and any(instant.halts(t, name) or over and instant.only_halts(t, name) for t in heard)

    def _on_partial(self, text: str, each: tuple[str, ...] = ()) -> None:
        """Execute safe leading actions mid-sentence while the user is still talking."""
        s = self.store.settings
        if self._halts(text, *each, over=False):
            log.info("stopped in the middle of a sentence")
            self._early_keys.add("halt")
            self.stop_all()
            return
        if not text or self.dictating or self.recorder.on or s.mode == "guide" or self._confirm:
            return
        if s.tell_apart and not s.need_name and addressed.is_other_partial(text, s.assistant_name):
            return
        if s.need_name and not addressed.calls(text, s.assistant_name):
            return
        if getattr(self, "view_job", None) is None and hasattr(self, "_look_early"):
            self._look_early()
        early = instant.early_prefix(text, self.apps.match, s.assistant_name)
        if not early:
            return
        key = f"{early.action}:{sorted(early.args.items())}"
        if key in self._early_keys or "halt" in self._early_keys and early.action != "stop":
            return
        if early.action == "stop":
            self._early_keys.add(key)
            self.stop_all()
            return
        if early.action == "open":
            name = early.args["name"]
            self._early_keys.add(key)
            self._early_done.append(f"opened {name}")
            self.ui.note.emit(f"mở {name}")
            log.info("mid-speech early open: %s", name)
            self.pool.submit(self._open_early, name)
        elif early.action == "scroll":
            notches = early.args["notches"]
            self._early_keys.add(key)
            self._early_done.append("scrolled " + ("down" if notches > 0 else "up"))
            self.ui.note.emit("cuộn")
            log.info("mid-speech early scroll: %s", notches)
            self.pool.submit(self._scroll_early, notches)

    def heard(self, h: Heard) -> None:
        s = self.store.settings
        named, rest = instant.strip_name(h.text, s.assistant_name)
        halted = "halt" in self._early_keys
        if self._halts(h.text, h.other, *h.each):  # before anything else: also when it is not for her, or not said by name
            halted = True
            self.stop_all()
        if halted and self._nothing_else(h, rest):
            log.info("stopped, and nothing else was said for certain")
            self._early_done.clear()
            self._early_keys.clear()
            self.voice.player.quieter = False
            self.ui.heard.emit(h.text or next(iter(h.each), ""))
            return
        drop = ""
        if not h.text:
            drop = "no words"
        elif h.barge and self._is_echo(h.text):
            drop = "my own voice"
        elif not self._confirm and not named and not self.dictating and (_NOD.fullmatch(instant.normalize(h.text)) or _NOD.fullmatch(instant.flat(h.text))) and \
                (h.barge or self.occupied or not self.last_reply.rstrip().endswith("?")):
            drop = "only a nod"
        elif s.need_name and not named and not self._confirm and time.monotonic() > self.follow_until and not addressed.calls(h.text, s.assistant_name):
            drop = "not addressed to me"
        called = named or addressed.calls(h.text, s.assistant_name)
        sure = True
        if not drop and self.following and not called and not self._confirm and self._for_me(h.text, False)[1] != "a command she knows":
            self.talk.append(h.text[:600])
            self.voice.player.quieter = False
            self.spawn(self._go_along(len(self.talk)))
            return
        if not drop and s.tell_apart and not s.need_name and not self._confirm and not self.recorder.on and not self.dictating:
            who, why = self._for_me(h.text, called)
            sure = who != addressed.OTHER and who != addressed.UNSURE
            if who == addressed.OTHER:
                drop = why
                self.overheard.append((time.monotonic(), h.text[:200]))
        if drop:
            log.info("not acted on (%s), %.1fs audio", drop, h.seconds)
            self.voice.player.quieter = False
            if not self.occupied and not self.voice.busy:
                self.rest()
            return
        self.t_end = time.perf_counter() - h.took
        if not self.occupied and not self.recorder.on and sure:
            self.ui.state.emit("thinking")
        log.info("heard (%s, %.1fs audio, %.2fs to text): %d chars%s", h.lang, h.seconds, h.took, len(h.text), "" if sure else ", perhaps not for me")
        try:
            marks = self.pointer.find(h.text, h.words, h.span) if self.ears.on or self.pointer.rests else []
        except Exception:  # noqa: BLE001 - without it she still has the words
            log.exception("pointing")
            marks = []
        if marks:
            log.info("pointed at: %s", ", ".join(f"{m.name} {m.exe} {m.what[:40]}" for m in marks))
        early_done = list(self._early_done)
        early_keys = set(self._early_keys)
        self._early_done.clear()
        self._early_keys.clear()
        self.spawn(self.handle(h.text, h.lang, h.other, marks, sure, called, early_done=early_done, early_keys=early_keys, halted=halted))

    def _nothing_else(self, h: Heard, rest: str) -> bool:
        """Of the words that have just stopped her, none are to be acted on. When only the other recogniser heard the stop, the
        text may be the opposite of what was said: "đúng, gửi đi" for "đừng gửi đi"."""
        name = self.store.settings.assistant_name
        if self.recorder.on and instant.only_halts(h.text, name):
            return False  # that ends the recording
        if not instant.halts(h.text, name):
            return True
        if (cmd := instant.match(rest)) and cmd.action != "stop":
            return False  # "dừng nghe", "đừng nói nữa"
        return len(h.text.split()) <= 2 or any(instant.only_halts(t, name) for t in (h.text, *h.each))

    def _for_me(self, text: str, called: bool) -> tuple[str, str]:
        """Whether these words are meant for Vesper, as far as that can be told without the mind."""
        known = instant.match(text, app_match=self.apps.match) or instant.project(text) or instant.target(text) or instant.pointed(text) or \
            instant.hides(text) or instant.shows(text) or instant.game(text) or instant.dictate(text) or self.playing and instant.pace(text) or \
            self.ink.items and self.inked and instant.ink(text) or instant.keys(text) and self._keys_meant() or instant.demo(text, self.demo_at > self.replied_at)
        return addressed.judge(text, called, addressed.Heard(
            time.perf_counter() - self.replied_at if self.replied_at else 9999.0, self.last_reply.rstrip().endswith("?"), bool(known), self.occupied),
            self.store.settings.assistant_name)

    def _is_echo(self, text: str) -> bool:
        """These words are, in this order, ones Vesper is saying right now, heard through the speakers. "Stop" never
        counts as an echo: better that it stops for nothing than talks on when told not to."""
        cmd = instant.match(text)
        if cmd and cmd.action == "stop":
            return False
        words, mine = (re.findall(r"\w+", fold(t)) for t in (text, self.voice.lately))
        runs = difflib.SequenceMatcher(None, words, mine, autojunk=False).get_matching_blocks()
        return sum(b.size for b in runs if b.size >= min(2, len(words))) >= 0.7 * max(1, len(words))

    async def handle(self, text: str, lang: str, other: str = "", marks: list[Mark] | None = None, sure: bool = True, called: bool = True,
                     early_done: list[str] | None = None, early_keys: set[str] | None = None, halted: bool = False) -> None:
        """New words from the user. While Vesper is busy they wait for their turn; "stop" never waits.
        `sure`: they are meant for Vesper. `called`: by name, or typed. `halted`: they have stopped her already."""
        s = self.store.settings
        self.voice.player.quieter = False
        named, rest = instant.strip_name(text, s.assistant_name)
        cmd = instant.match(rest)
        if cmd and cmd.action == "stop" or self.recorder.on and instant.only_halts(text, s.assistant_name):
            self.ui.heard.emit(text)
            if self.recorder.on:
                await asyncio.to_thread(self.demo_stop)
            elif self.dictating and not self.occupied:
                self._dictation(False)
            else:
                self.stop_all()
            return
        if not halted and self._halts(text, other):
            halted = True
            self.stop_all()
            if instant.only_halts(text, s.assistant_name):
                self.ui.heard.emit(text)
                return
        if self.dictating and not named:
            if instant.dictated(rest):
                self._dictation(False)
            else:
                await asyncio.to_thread(self._type_out, text)
            return
        if instant.hides(rest, named):
            self.ui.heard.emit(text)
            self._reply_locally(self.line("hidden"))
            self.hide(True)
            return
        if self.playing and (by := instant.pace(rest)):
            self.ui.heard.emit(text)
            changed = self.runs.faster(by)
            self.ui.caption.emit(("Faster." if by > 0 else "Slower.") if changed else "That's as fast as I can go." if by > 0 else "Any slower and I'd fall asleep.", True)
            return
        if self.hidden and (named or addressed.calls(text, s.assistant_name) or instant.shows(rest)):
            self.hide(False)
            if instant.shows(rest):
                self._reply_locally(self.line("back"))
                return
        if self._confirm and not halted:  # a stop has answered it with no, whatever the other recogniser wrote
            yes = safety.is_yes(text, s.assistant_name)
            self.answer(yes)
            if yes or len(text.split()) <= 3:
                return
        if self.recorder.on:
            tail = instant.finished(rest)
            if tail is not None:
                times, stops = self.then, self.stops
                await asyncio.to_thread(self.demo_stop, not tail and times is None)
                if self.stops != stops:
                    return  # meanwhile the user has said stop
                if tail:
                    await self.handle(tail, lang)
                elif times is not None and self.shelf.last and self.shelf.last.events:
                    self.demo_play(times=times)
                    await self._work()
                return
        if named and not rest:
            if not self.occupied:
                self.ui.heard.emit(text)
                self._reply_locally(self.line("here"))
            return
        if self.todo and instant.drops_the_rest(rest):
            self.todo.clear()
            self.ui.waiting.emit(0)
            return
        other = instant.strip_name(other, s.assistant_name)[1]
        ask = Ask(rest, lang, end=self.t_end, instead=halted or sure and instant.changes_mind(rest), other=other, marks=marks or [], sure=sure, called=called,
                  early_keys=set(early_keys or ()))
        if early_done:
            ask.hint = "Already done mid-speech while the user was speaking: " + "; ".join(early_done) + \
                ". Do NOT repeat those steps; continue immediately with the remaining tasks."
        now = self.current
        if now and not now.sure and sure:
            log.info("this one is for me, so the talk before it can wait")
            self.overheard.append((time.monotonic(), now.text[:200]))
            await self._start_over(ask)
            return
        if now and not self.todo and not ask.instead and ask.at - now.at < SAME_BREATH_S:
            log.info("goes with what was just said")
            ask.text, ask.instead, ask.marks = f"{now.text} {rest}", now.instead, now.marks + ask.marks
            ask.other = f"{now.other or now.text} {other or rest}" if now.other or other else ""
            await self._start_over(ask)
            return
        if ask.instead:
            self.voice.interrupt()
        if not self.occupied:
            self.todo.append(ask)
            await self._work()
        elif cmd and cmd.action in ("speak_mode", "mic"):
            await self._instant(cmd, rest)
        elif ask.instead:
            await self._start_over(ask)
        elif not sure:
            if self.todo and not self.todo[-1].sure:
                self.todo[-1].text = f"{self.todo[-1].text} … {rest}"[-600:]
            else:
                self.todo.append(ask)
        else:
            self.todo.append(ask)
            log.info("kept for later, %d waiting", len(self.todo))
            self.ui.later.emit(rest)
            self.ui.waiting.emit(len(self.todo))

    async def _start_over(self, ask: Ask) -> None:
        """Drop what is being done and do this first."""
        self.todo.appendleft(ask)
        self.stopping = True  # until its turn: whatever the old work still tries is refused
        self.hands.stop()
        await self.brain.interrupt()

    async def _work(self) -> None:
        """Do what was asked, one thing after another, until nothing waits."""
        if self.working:
            return
        self.working, fine = True, True
        try:
            while self.todo:
                self.stopping = False  # only here: a request that is under way never forgets that it was stopped
                ask = self.todo.popleft()
                self.ui.waiting.emit(len(self.todo))
                try:
                    fine = await self._do(ask)
                except Exception as e:  # noqa: BLE001 - one request that breaks must not take the others with it
                    log.exception("request failed")
                    self.problem(f"Something broke on my side: {e}")
                    fine = False
        finally:
            self.working = False
        if fine and not self.voice.busy:
            self.rest()

    async def _do(self, ask: Ask) -> bool:
        """Returns False when a problem is on show."""
        if ask.kind == "play":
            return await self._play(**ask.play)
        if ask.kind == "game":
            return await self._game(ask.play)
        if ask.kind == "say":
            if not ask.sure:
                if time.perf_counter() - ask.at > 20:  # it had to wait; whatever it was, the moment has passed
                    log.info("not acted on (too long ago to be sure it was for her)")
                    self.overheard.append((time.monotonic(), ask.text[:200]))
                    return True
                ask.view = await self._view()
                if ask.view and addressed.read_aloud(ask.text, [e.name for v in (ask.view, *ask.view.others) for e in v.elements]):
                    log.info("not acted on (read from the screen)")
                    self.overheard.append((time.monotonic(), ask.text[:200]))
                    return True
                return await self._think(ask)
            self.ui.heard.emit(ask.text)
            if not self.recorder.on:
                win = await asyncio.to_thread(windows.foreground)
                if self.stopping:
                    return True
                cmd = instant.demo(ask.text, self.demo_at > self.replied_at) or \
                    instant.match(ask.text, win.exe if win else "", self.apps.match)
                if cmd and cmd.action in ("open", "scroll"):
                    key = f"{cmd.action}:{sorted(cmd.args.items())}"
                    if key in ask.early_keys:
                        log.info("already executed mid-speech: %s", cmd.action)
                        self.replied_at = time.perf_counter()
                        return True
                if cmd and (cmd.action != "again" or self.shelf.last) and await self._instant(cmd, ask.text):
                    return True
                if (g := instant.game(ask.text)) and await self._board_in_sight(g):
                    return True
                if (k := instant.keys(ask.text)) and self._keys_meant() and await self._called_out(k):
                    return True
                if instant.dictate(ask.text):
                    self._dictation(True)
                    return True
                if (i := instant.ink(ask.text)) and self._reink(*i, ask.text):
                    return True
                if await self._local(ask):
                    self.inked = False
                    return True
        return await self._think(ask)

    # -- quick things that need no mind ----------------------------------
    def _keys_meant(self) -> bool:
        """The user is calling out moves: Vesper has just pressed some for them, or a game is in front."""
        if time.monotonic() < self.keys_until:
            return True
        w = windows.foreground()
        return w is not None and _GAME_TITLE.search(w.title) is not None

    async def _called_out(self, keys: list[str]) -> bool:
        """"Left, down, left": each is pressed as soon as it is said."""
        def go() -> None:
            self.hands.begin()
            if self.stopping:  # begin() has just made the hands forget it
                raise Stopped
            for n, k in enumerate(keys):
                if n:
                    self.hands.pause(0.09)
                self.actor._one(Step("press", f"press {k}", text=k), None, "")
        try:
            await asyncio.to_thread(go)
        except (Stopped, Takeover):
            return True
        except (BadStep, InputBlocked, ValueError, OSError) as e:
            log.info("keys: %s", e)
            return False
        self.keys_until, self.inked = time.monotonic() + 30, False
        self.did, self.replied_at = "pressed what the user called out: " + " ".join(keys), time.perf_counter()
        log.info("%d called-out keys in %.0f ms after speech", len(keys), (time.perf_counter() - self.t_end) * 1000)
        return True

    def _reink(self, what: str, value, said: str) -> bool:
        """Change what she has just written on the glass."""
        everything = re.search(r"\b(?:screen|man hinh|everything|all|het|tat ca|drawings?|hinh ve|chu)\b", instant.normalize(said)) is not None
        if not self.ink.items or not self.inked and not (what == "clear" and everything):
            return False
        if what == "colour":
            self.ink.recolour(self.ink.last, value)
        elif what == "size":
            self.ink.resize(self.ink.last, value)
        else:
            self.ink.clear("" if everything else self.ink.last)
        self.did, self.replied_at = f"changed your ink on the screen: {what} {value or ''}".strip(), time.perf_counter()
        return True

    def _dictation(self, on: bool) -> None:
        self.dictating = on
        self.ui.note.emit("chép lời bạn" if on else "")
        self._reply_locally("Go ahead, I'll type. Say that's it when you're done." if on else "Okay, got it all down.")

    def _type_out(self, said: str) -> None:
        text = re.sub(r"[,.]?\s*\b(?:xuống dòng|new ?line|next line|new paragraph)\b[,.]?\s*", "\n", said, flags=re.I)
        try:
            self.hands.begin()
            self.actor._one(Step("type", "type", text=text + ("" if text.endswith("\n") else " ")), None, said)
        except (Stopped, Takeover):
            log.info("dictation: the user has the hands")
        except (BadStep, InputBlocked, ValueError, OSError) as e:
            self._dictation(False)
            self.problem(f"I can't type there: {e}")

    def do_now(self, steps: str, said: str, view: View | None) -> str:
        """Steps that were agreed on before, the moment they are due. Blocking."""
        if self.recorder.on:
            return "nothing was done: you are watching the user, and must not touch anything"
        end = time.monotonic() + 8  # two sets of steps at once would click into each other
        while (self.playing or self.live and self.live.worker and self.live.worker.is_alive()) and time.monotonic() < end:
            time.sleep(0.03)
        run = Run(self.actor, said, view)
        self.ui.state.emit("acting")
        try:
            for s in parse(steps):
                if not run.do(s):
                    break
        finally:
            run.end()
            self.rest()
        return run.report.text()

    # -- following a conversation ----------------------------------------
    def follow(self, what: str) -> bool:
        """Listen along and work on `what`, until told otherwise; "" ends it. Returns whether she was following one before."""
        was, self.following = bool(self.following), what.strip()
        self.talk.clear()
        self.ui.note.emit("nghe câu chuyện" if what else "")
        log.info("follows the conversation" if what else "no longer follows the conversation")
        return was

    async def _go_along(self, n: int) -> None:
        """After a stretch of talk, when there is a breath or enough of it, the mind does the next bit of its job."""
        end = time.monotonic() + 5
        await asyncio.sleep(0.5)
        while time.monotonic() < end and (self.ears.hearing_more or len(self.talk) != n) or self.occupied:
            if not self.following or len(self.talk) < n:
                return  # the last part has been taken along already
            await asyncio.sleep(0.1)
        if not self.following or len(self.talk) < n:
            return
        lines, self.talk = "\n".join(f"- {t}" for t in self.talk), []
        self.todo.append(Ask(f"[the conversation you are following; new since last time]\n{lines}\n[These are people talking to each other, not "
                             f"requests to you. Your job with it: {self.following}\nDo the next bit of that job now, without a word aloud. If nothing "
                             "said here adds to it, write nothing.]", kind="follow"))
        await self._work()

    def _reply_locally(self, text: str) -> None:
        self.ui.caption.emit(text, True)
        self.rest()
        if self.store.settings.speak_mode == "all":
            self.voice.say(text)

    # -- watch and repeat ------------------------------------------------
    def demo_start(self, then: int | None = None) -> None:
        """Watch what the user does from now on. `then`: how often to repeat it as soon as they are done."""
        if self.recorder.on:
            return
        front = windows.foreground()
        if front and front.exe.lower() in {n.lower() for n in self.store.settings.never_act_in}:
            raise demo.DemoError(f"{front.title or front.exe} has anti-cheat, and me playing there could get your account banned")
        self.recorder.start()
        self.then = then
        log.info("watching the user")
        self.ui.state.emit("watching")

    def demo_stop(self, tell: bool = True) -> demo.Demo | None:
        with self._demo_lock:
            if not self.recorder.on:
                return None
            d = self.recorder.stop()
        if d.events:
            self.shelf.keep(d)
        self.demo_at = time.perf_counter()
        log.info("watched: %s", d.summary())
        self.rest()
        if tell:
            self._reply_locally("Hm, I didn't see you do anything." if not d.events else
                                self.line("watched") + (" I left your password out." if d.secrets else "") + " How many times?")
        return d

    def demo_toggle(self) -> None:
        """From the menu."""
        try:
            if self.recorder.on:
                self.pool.submit(self.demo_stop)
            else:
                self.demo_start()
                self._reply_locally(self.line("watching") + " Press Escape twice when you're done.")
        except demo.DemoError as e:
            self._reply_locally(f"No, not here. {e}.")

    def demo_play(self, name: str = "", times: int = 1, speed: float = 1.0) -> demo.Demo:
        """Next in line, right after what is being done now."""
        play = self._recording(name, times, speed)
        self.todo.appendleft(Ask("", kind="play", play=play))
        return play["d"]

    def _recording(self, name: str = "", times: int = 1, speed: float = 1.0) -> dict:
        """What `_play` needs."""
        if self.store.settings.mode == "guide":
            raise demo.DemoError("guide mode is on, so nothing gets clicked")
        return {"d": self.shelf.get(name), "times": max(0, min(int(times), 10_000)), "speed": speed}

    async def _play(self, d: demo.Demo, times: int, speed: float) -> bool:
        risks = d.risks(times)
        if risks and not await asyncio.to_thread(
                self.confirm, f"làm lại thao tác của bạn {f'{times} lần' if times else 'tới khi bạn bảo dừng'}, trong đó có: " +
                "; ".join(safety.in_vietnamese(r) for r in risks)):
            return True
        now = 0

        def on_round(n: int) -> None:
            nonlocal now
            now = n
            self.ui.note.emit("" if times == 1 else f"lượt {n}/{times}" if times else f"lượt {n}")

        n = await self._by_itself(self.player, lambda: self.player.play(d, times, speed, on_round, self._undisturbed), lambda e: (
            f"[repeating the user's recording got stuck in round {now} of {times or 'many'}: {e}]\n[This is a report, not the user "
            "speaking. Look at the screen. If something small is in the way, such as a window behind another one, put it right and use "
            "demo play for the rounds that are left; otherwise tell the user in one sentence.]"))
        if n is not None:
            log.info("repeated %d times", n)
            if times:
                self._reply_locally(self.line("played"))
        return True

    def _undisturbed(self) -> bool:
        """Nothing else has been asked for meanwhile. Talk that is perhaps not for her does not count."""
        return not any(a.sure for a in self.todo)

    async def _by_itself(self, runner: demo.Player | Gamer, work: Callable[[], Any], stuck: Callable[[Exception], str]):
        """Let a loop work the mouse and keyboard on its own. None when it did not come to its end; `stuck` words the report for the mind."""
        self.playing, self.runs = True, runner
        self.ui.state.emit("acting")
        try:
            return await asyncio.to_thread(work)
        except Stopped:
            log.info("stopped while working by itself")
        except Takeover:
            log.info("the user took over")
            self.todo.clear()
            self.ui.waiting.emit(0)
            self._reply_locally("Okay, it's all yours.")
        except (demo.DemoError, GameError, BadStep, InputBlocked, ValueError, OSError) as e:
            log.info("got stuck: %s", e)
            if not self.stopping:
                self.todo.appendleft(Ask(stuck(e), kind="report"))
        finally:
            self.playing, self.demo_at = False, time.perf_counter()
            self.ui.note.emit("")
        return None

    # -- games -----------------------------------------------------------
    def game_play(self, spec: dict) -> None:
        """Next in line, right after what is being done now. Without a `box`, the window in front."""
        if self.store.settings.mode == "guide":
            raise GameError("guide mode is on, so nothing gets clicked")
        front = self.actor._front()  # raises for games with anti-cheat
        if not spec.get("box"):
            if spec["game"] != "2048":
                raise GameError("give x, y, w and h of the play area")
            at = find_board([(front.hwnd, area(front.rect, front.exe))])
            if not at:
                raise GameError("no 2048 board to be seen in the front window. Open one and bring it to the front first, with the whole board in view")
            spec["box"] = at[1]
        self.todo.appendleft(Ask("", kind="game", play=spec))

    async def _board_in_sight(self, spec: dict) -> bool:
        """Start 2048, reaction, targets, sequence, or numbers at once when open on screen."""
        if self.store.settings.mode == "guide":
            return False
        if spec.get("game") != "2048":
            def look_game() -> tuple[int, tuple] | None:
                windows.dpi_aware_thread()
                front = windows.foreground()
                blocked = {n.lower() for n in self.store.settings.never_act_in}
                if not front or front.minimized or front.exe.lower() in blocked:
                    return None
                box = area(front.rect, front.exe)
                if spec.get("game") in ("reaction", "targets"):
                    box = detect_play_region(box, screen_grabber())
                return front.hwnd, box

            found = await asyncio.to_thread(look_game)
            if self.stopping:
                return True
            if not found:
                return False
            return await self._game({**spec, "box": found[1]})  # not through the queue, where a stop would be forgotten

        def look() -> tuple[int, tuple] | None:
            windows.dpi_aware_thread()
            blocked = {n.lower() for n in self.store.settings.never_act_in}
            return find_board([(w.hwnd, area(w.rect, w.exe)) for w in windows.list_windows()[:8] if not w.minimized and w.exe.lower() not in blocked])
        if (found := await asyncio.to_thread(look)) is None:
            return False
        if self.stopping:
            return True
        if not await asyncio.to_thread(windows.focus, found[0]):
            return False
        return await self._game({**spec, "box": found[1]})

    async def _game(self, spec: dict) -> bool:
        told = 0.0

        def on_move(n: int) -> None:
            nonlocal told
            if time.perf_counter() - told > 0.2:
                told = time.perf_counter()
                self.ui.note.emit(f"{n} nước" if spec["game"] == "2048" else f"{n} lần bấm")

        def work() -> Result:
            windows.dpi_aware_thread()
            return self.gamer.play(Spec(**spec), self._undisturbed, on_move)

        got = await self._by_itself(self.gamer, work, lambda e: (
            f"[playing {spec['game']} by itself stopped: {e}]\n[This is a report, not the user speaking. Look at the screen. If something "
            "small is in the way, such as a message with a button to go on, deal with it and use play again; otherwise tell the user in one sentence.]"))
        if got:
            log.info("played %s: %d moves in %.1fs, %s", spec["game"], got.moves, got.seconds, got.notes)
            self.did = f"played {spec['game']} by yourself: {got.said}"
            if self._undisturbed():
                self._reply_locally(got.said)
        return True

    def _find_text(self, a, wanted: str) -> tuple[int, int] | None:
        """Where a button with this text is in a picture."""
        for text, (x0, y0, x1, y1) in self.eyes.reader.read(Image.fromarray(a.copy())):
            if fuzz.ratio(fold(text), fold(wanted)) >= 80:
                return (x0 + x1) // 2, (y0 + y1) // 2
        return None

    async def _instant(self, c: instant.Instant, said: str) -> bool:
        """Run a command that needs no model. False hands it to the mind instead."""
        s, a = self.store.settings, c.args
        if c.action in ("watch", "again"):
            try:
                if c.action == "watch":
                    self.demo_start(a.get("then"))
                    self._reply_locally(self.line("watching"))
                else:
                    return await self._play(**self._recording(times=a["times"]))  # not through the queue, where a stop would be forgotten
            except demo.DemoError as e:
                self._reply_locally(f"I can't do that one: {e}.")
            return True
        if c.action == "speak_mode":
            self.store.update({"speak_mode": a["value"]})
            self._reply_locally(self.line({"silent": "quiet", "important": "important", "all": "loud"}[a["value"]]))
            return True
        if c.action == "mic":
            self.mic(False)
            return True
        if c.action == "cursor":
            on = bool(a["value"])
            self.store.update({"virtual_cursor": on})
            if not on:
                self.ui.cursor.emit(0, 0, "hide")
            self._reply_locally("Cursor on." if on else "Cursor hidden.")
            return True
        if c.action == "repeat":
            if s.speak_mode == "silent":
                self.store.update({"speak_mode": "all"})
            if not self.last_reply:
                return False
            self.ui.caption.emit(self.last_reply, True)
            self.voice.say(self.last_reply)
            return True
        if s.mode == "guide":
            return False
        self.ui.state.emit("acting")

        def run() -> None:
            from .acts import Step

            if c.action == "open":
                self.actor._open(a["name"])
                return
            front = self.actor._front()
            self.hands.begin()
            if self.stopping:  # while the window in front was being looked up
                raise Stopped
            if c.action == "press":
                risk = safety.key_risk(a["keys"], front.exe, front.title, False, said)
                if risk and not self.confirm(risk):
                    return
                self.hands.press(a["keys"], a.get("times", 1))
            elif c.action == "scroll":
                self.hands.scroll(a["notches"])
            elif c.action == "click":
                view = self.eyes.look()
                x, y = cursor()
                here = view.holding(x, y) or view
                self.actor._one(Step("click", "click", count=a.get("count", 1), button=a.get("button", "left"),
                                     points=[(*here.from_screen(x, y), here.screen)]), view, said)
            elif c.action == "window":
                windows.user32.ShowWindow(front.hwnd, 6 if a["op"] == "minimize" else 3)

        try:
            await asyncio.to_thread(run)
            log.info("instant %s %s in %.0f ms after speech", c.action, a, (time.perf_counter() - self.t_end) * 1000)
            self.replied_at = time.perf_counter()
        except (Stopped, Takeover):
            pass
        except (InputBlocked, ValueError, OSError) as e:
            self.problem(str(e))
        return True

    async def _local(self, ask: Ask) -> bool:
        """"Open project X" and "click Export", when there is exactly one thing that can be meant. The mind is not needed for that,
        and it cannot miss. Anything less clear goes to the mind, with what was found."""
        if self.store.settings.mode == "guide":
            return False
        if ask.marks:
            return await self._by_pointing(ask)
        ways = [t for t in (ask.text, ask.other) if t]
        if len({instant.halts(t, self.store.settings.assistant_name) for t in ways}) > 1:
            return False  # "don't click Export" for one recogniser, "click Export" for the other
        close: dict[str, str] = {}
        wanted = [w for w in map(instant.project, ways) if w]
        for w in wanted:
            place, near_by = (next(iter(self.places.latest(1, w.projects, w.kind)), None), []) if not w.name else \
                await asyncio.to_thread(self.places.find, w.name, w.projects, w.kind)
            if self.stopping:
                return True
            if place:
                return await self._open_place(place)
            close.update((p.path, p.name) for p in near_by)
        if wanted:
            close.update((p.path, p.name) for p in self.places.latest(6, True))
            ask.hint = "no file name matches for certain. Files on this PC, those that sound closest first, then the latest projects: " + \
                "; ".join(f"{n} = {p}" for p, n in list(close.items())[:10]) + ". Open the right one with an open step and its full path, not by clicking " \
                "through a window; if none fits, ask which one."
            return False
        if self.last_reply.rstrip().endswith("?") and time.perf_counter() - self.replied_at < 30:
            return False  # perhaps an answer
        for t in filter(None, map(instant.target, ways)):
            ask.view = ask.view or await self._view()
            el = ask.view.named(t.args["name"]) if ask.view else None
            if el:
                return await self._click(el, t, ask)
        return False

    async def _by_pointing(self, ask: Ask) -> bool:
        """"Copy this icon and paste it into this timeline": the words say what to do and the pointer where, so nothing is left to think about."""
        marks = ask.marks
        steps = instant.pointed(ask.text)
        if not steps or sum(s.count("{}") for s in steps) != len(marks) or any(m.area for m in marks):
            return False
        left, lines = list(marks), []
        for i, s in enumerate(steps):
            if s == "click {}" and steps[i + 1:i + 2] == ["press ctrl+c"] and left[0].exe.lower() not in _VISUAL and \
                    left[0].what.split(" ")[0] not in ("image", "listitem", "treeitem", "dataitem"):
                return False  # selected text may be meant, and a click would undo the selection
            lines.append(re.sub(r"\{\}", lambda _: left.pop(0).name, s))
        ask.view = ask.view or await self._view()

        def go():
            r = Run(self.actor, ask.text, ask.view, lambda: self.stopping)
            try:
                for s in parse("\n".join(lines)):
                    if not r.do(s):
                        break
            finally:
                r.end()
            return r.report

        self.ui.state.emit("acting")
        rep = await asyncio.to_thread(go)
        log.info("%d of %d steps on pointed places in %.0f ms after speech", len(rep.done), len(lines), (time.perf_counter() - self.t_end) * 1000)
        if rep.declined:
            if not self.stopping:
                self._reply_locally(self.line("declined"))
        elif rep.problem and not rep.stopped:
            ask.view = None
            ask.hint = f"already done directly: {'; '.join(rep.done) or 'nothing'}. Then: {rep.problem}"
            return False
        self.did, self.replied_at = "did at once: " + "; ".join(lines), time.perf_counter()
        return True

    async def _open_place(self, place) -> bool:
        def run() -> None:
            name = Path(place.path).name
            for w in windows.list_windows():
                if self.stopping:
                    return
                if fold(name) in fold(w.title) and windows.focus(w.hwnd):
                    return
            if not self.stopping:
                self.actor._open(place.path)

        self.ui.state.emit("acting")
        try:
            await asyncio.to_thread(run)
        except (BadStep, OSError) as e:
            self.problem(f"I couldn't open it: {e}")
            return True
        if self.stopping:
            return True
        log.info("opened %s in %.0f ms after speech", place.path, (time.perf_counter() - self.t_end) * 1000)
        self._reply_locally(f"Opening {place.name}." if place.name.isascii() else self.line("opening"))
        self.did, self.replied_at = f"opened {place.path}", time.perf_counter()
        return True

    async def _click(self, el, t: instant.Instant, ask: Ask) -> bool:
        from .acts import Declined, Step

        def run() -> None:
            self.hands.begin()
            if self.stopping:  # while the screen was being looked at
                raise Stopped
            self.actor._one(Step("click", "click", el.id, count=t.args["count"], button=t.args["button"]), ask.view, ask.text)

        self.ui.state.emit("acting")
        try:
            await asyncio.to_thread(run)
            log.info("clicked %s by its name in %.0f ms after speech", el.kind, (time.perf_counter() - self.t_end) * 1000)
            self.did, self.replied_at = f"clicked {el.kind} {el.name[:60]!r}", time.perf_counter()
        except (Stopped, Takeover):
            pass
        except Declined:
            if not self.stopping:
                self._reply_locally(self.line("declined"))
        except (BadStep, InputBlocked, ValueError, OSError) as e:
            log.info("clicking by name did not work: %s", e)
            ask.view, ask.hint = None, f"a direct click on {el.name!r} did not work: {e}"
            return False
        return True

    async def _view(self) -> View | None:
        job, self.view_job = self.view_job, None
        try:
            if job is None or time.monotonic() - self.view_at > 4:
                return await asyncio.to_thread(self.eyes.look)
            return await asyncio.wrap_future(job)
        except Exception as e:  # noqa: BLE001 - e.g. the screen is locked
            log.warning("no screenshot: %s", e)
            return None

    async def _think(self, ask: Ask) -> bool:
        s, wake, text = self.store.settings, ask.kind != "say", ask.text
        if time.perf_counter() - ask.at > 0.5:
            self.view_job = None  # it waited its turn, and the screen has changed since
        if (ring := getattr(self, "ring", None)) and getattr(s, "frame_ring", True):
            ring.set_active(True)
        view = ask.view or await self._view()
        if view is not None and hasattr(self.actor, "prefetched_risk"):
            self.actor.prefetched_risk = first_press.prefetch_risk(text, view.elements)
        elif hasattr(self.actor, "prefetched_risk"):
            self.actor.prefetched_risk = {}
        wins = await asyncio.to_thread(windows.list_windows)
        note = [ask.hint] if ask.hint else []
        if self.did:
            note.append(f"your last steps: {self.did}")
        if near := [t for at, t in self.overheard if time.monotonic() - at < 90]:
            note.append(f"{OVERHEARD} just before: " + " | ".join(near))
        did, self.did = self.did, ""
        if ask.instead and self.last_said:
            note.append("The user changed their mind while or just after you worked on their last request; if it was still going, it "
                        "was stopped. Decide from their words whether to continue it, change it or drop it.")
        if self.todo:
            note.append("said for later (each reaches you in its turn, do none of it now): " +
                        " | ".join(a.text[:120] for a in self.todo if a.kind == "say"))
        if self.ink.items:
            note.append("your ink on the screen, not in the pictures: " + self.ink.told(
                lambda x, y: "{},{}".format(*v.from_screen(x, y)) + (f" s{v.screen}" if v is not view else "") if view and (v := view.holding(x, y)) else "?"))
        if self.following and not wake:
            note.append(f"you are following a conversation for the user; your job there: {self.following}. This was said to you directly.")
        if self.recorder.on:
            note.append("You are watching the user show you something right now. If these words only go along with what they are doing, "
                        "write nothing. If they mean they have finished, call demo stop. Touch nothing.")
        elif self.shelf.last:
            note.append(f"last recording of the user: {self.shelf.last.summary()}")
        running = [j for j in self.jobs.items.values() if j["status"] == "running"]
        if running:
            note.append("background jobs: " + "; ".join(f"#{j['id']} {j['title'][:60]}" for j in running))
        before = self.last_said, self.last_reply, self.replied_at
        if wake:
            allow = self.following if ask.kind == "follow" else ""
        else:
            # An answer to Vesper's own question belongs to the request before it.
            answer = self.last_reply.rstrip().endswith("?") and ask.at > self.replied_at and not safety.says_no(text)
            allow = f"{self.last_said}. {text}" if answer else text
            self.last_said = allow[-600:]
        quiet = time.perf_counter() - before[2] if before[2] else 9999.0
        room = "" if wake else "said to you" if ask.sure else "heard in the room, not sure it is for you: your name was not said; " + (
            f"you two last spoke {quiet:.0f} seconds ago" if quiet < 100 else f"you two last spoke {quiet / 60:.0f} minutes ago" if quiet < 9000 else "you two have not spoken yet")
        far = not ask.sure and quiet > 45 and not ask.marks  # probably not for her: no pictures, so that it is quickly decided
        shown = [] if far else await asyncio.to_thread(self._other_screens, f"{text} {ask.other}", view, wins, ask.marks)
        see = not far and self._needs_picture(f"{text} {ask.other}", view, bool(ask.marks or shown), wake)
        coord_space = getattr(self.brain, "coord_space", "pixels")
        full = prompt.turn(text, s, view, wins, self.focus_log.text(), "\n".join(note), ask.other, ask.marks,
                           self.actor.marks, shown, see, room, coord_space=coord_space)
        pictures = [to_jpeg(under(view.image, strip(ask.marks)))] + [v.jpeg() for v in shown] if view and see else []
        if ask.sure:
            self.ui.state.emit("thinking")
        turn = self.brain.turn_id
        spoke = ignored = False
        silent = not ask.sure  # until it turns out to be for her, nothing on the screen moves

        def over() -> bool:
            return self.stopping or self.brain.turn_id != turn

        def speak(piece: str) -> None:
            nonlocal spoke
            if over():
                return
            self.current = None
            if ask.kind == "follow":
                return
            mine()
            if any(c.isalnum() for c in piece):
                self.brain.acted = True  # said once, so the reply is not asked for again from its beginning
            self.ui.caption.emit(piece, False)
            if self.store.settings.speak_mode != "silent":
                spoke = True
                self.voice.feed(piece)
                if over():  # stopped from another thread just before the voice got this
                    self.voice.interrupt()

        def mine() -> None:
            nonlocal silent
            if silent:
                silent = False
                self.ui.heard.emit(text)
                self.ui.state.emit("thinking")

        def on_act(s: Step | None = None) -> None:
            self.current = None
            mine()
            if s:
                self.ui.note.emit(_doing(s))
            self.brain.acted = True
            if spoke:
                self.voice.flush()
            self.ui.state.emit("acting")

        def steps(seen: View | None) -> Live:
            return Live(self.actor, allow, seen, speak, on_act, over,
                        lambda: "you are watching the user. Touch nothing until they have finished; then call demo stop." if self.recorder.on else "",
                        lambda: self.current is ask and self.ears.on and self.ears.hearing_more,
                        coord_space=coord_space)

        said: list[str] = []
        self.live = steps(view)

        def on_text(piece: str) -> None:
            self.live.feed(piece)

        def on_tool(name: str) -> None:
            self.current = None
            mine()
            self.live.tool_called()
            if spoke:
                self.voice.flush()
            self.ui.state.emit("acting" if name.endswith(("_read", "call_mcp_tool")) else "thinking")

        async def after(complete: bool):
            """The mind has finished writing: wait for the steps, and let it see the result if it needs to."""
            nonlocal ignored
            live = self.live
            more = await asyncio.to_thread(live.finish, complete)
            ignored = ignored or live.ignored
            self.did = live.outcome or (did if live.ignored else "")
            if done := live.run.report.done:
                self.inked = done[-1].startswith("ink")
                if any(re.match(r"press (?:left|right|up|down)\b", d) for d in done):
                    self.keys_until = time.monotonic() + 30
            if live.spoken.strip():
                said.append(live.spoken.strip())
                self.voice.flush()
            if live.declined and not over():  # a stop answers a question with no, and wants no words about it
                self._reply_locally(self.line("declined"))
            self.live = steps(more.view if more else live.view)
            if more is None:
                return None
            if said:
                self.ui.caption.emit(" ", False)
            self.ui.state.emit("thinking")
            return prompt.again(more, coord_space=coord_space), more.pictures

        def begin() -> bool:
            """False: the user has said stop since this was asked."""
            if self.stopping:
                return False
            self.said = allow
            self.actor.typed_since_ask = False
            self.voice.first_audio_at = None
            return True

        def on_hard() -> None:
            mine()
            self.ui.state.emit("deep")
            self.speak_now(self.line("deep"))
            if self.store.settings.speak_mode == "all":
                self.brain.acted = True  # she has spoken

        self.current = None if wake else ask
        self.brain.doubtful = not ask.sure
        try:
            await self.brain.ask(text, full, pictures, on_text, on_tool, begin, on_hard, after)
            self.last_reply = " ".join(said)
            if self.brain.turn_id == turn:
                self.voice.flush()
            if ignored:
                log.info("not acted on (the mind: not for me)")
                self.last_said, self.last_reply = before[:2]
            elif not any(c.isalnum() for c in self.last_reply):
                self.ui.caption.emit("", True)  # Vesper chose to stay quiet
        except RuntimeError as e:
            if self.stopping:
                return False  # the user has said stop, so nothing is missing; what waits now was asked after that
            lost = sum(a.kind == "say" for a in self.todo)
            self.todo.clear()  # they would fail the same way
            self.ui.waiting.emit(0)
            if str(e).startswith("connection lost"):
                self.last_reply = " ".join(said)
                if self.store.settings.speak_mode != "silent":
                    self.voice.say(friendly(str(e)))  # she fell silent in the middle of it, and the user may not be looking
            self.problem(friendly(str(e)) + (f" I dropped the {lost} you had waiting, so say them again later." if lost else ""))
            return False
        finally:
            if self.live.began:  # `after` has not dealt with it: an error that nobody expected
                await asyncio.to_thread(self.live.drop)
                self.voice.flush()
            self.replied_at = before[2] if ignored or ask.kind == "follow" else time.perf_counter()
            self.live = None
            self.ui.note.emit("nghe câu chuyện" if self.following else "")
            unheard, self.current = self.current is not None and over(), None
        if unheard:  # as if it had not been asked yet
            self.last_said, self.last_reply, self.replied_at = before
        if self.voice.first_audio_at and ask.end:
            log.info("first sound %.2fs after the user finished", self.voice.first_audio_at - ask.end)
        await self.brain.after_turn()
        return True

    @staticmethod
    def _needs_picture(said: str, view: View | None, more: bool, report: bool = False) -> bool:
        """A picture makes the mind 0.6 s slower. Without one it has the names and places of everything on the screen, and may ask to look."""
        if view is None:
            return False
        exe = view.window.exe.lower() if view.window else ""
        return more or report or exe in _VISUAL or _SIGHT.search(fold(said)) is not None or sum(1 for e in view.elements if e.name) < 15

    @staticmethod
    def _other_screens(said: str, view: View | None, wins: list, marks: list[Mark]) -> list[View]:
        """The screens beside the one in use that this is about: pointed at, mentioned, or showing a window whose name was said."""
        out = []
        for v in view.others if view else ():
            here = [w for w in wins if not w.minimized and v.holding((w.rect[0] + w.rect[2]) // 2, (w.rect[1] + w.rect[3]) // 2) is v]
            if any(v.holding(m.x, m.y) is v for m in marks) or _OTHER_SCREEN.search(fold(said)) or any(_named(w, said) for w in here):
                v.add_words(0.6)
                out.append(v)
        return out

    def wake(self, report: str) -> None:
        """A background job has news."""
        async def later() -> None:
            while self.occupied or self.voice.busy or self.ears.recording or self.recorder.on:
                await asyncio.sleep(0.3)
            self.todo.append(Ask(report, kind="report"))
            await self._work()
        self.spawn(later())

    # -- start with Windows ----------------------------------------------
    @staticmethod
    def _autostart_link() -> Path:
        return Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup/Vesper.lnk"

    def autostart_on(self) -> bool:
        return self._autostart_link().exists()

    def toggle_autostart(self) -> None:
        link = self._autostart_link()
        if link.exists():
            link.unlink()
        else:
            make_shortcut(link)
        self.ui.refresh.emit()


def make_shortcut(link: Path) -> None:
    from win32com.client import Dispatch

    s = Dispatch("WScript.Shell").CreateShortcut(str(link))
    s.TargetPath = str(Path(sys.prefix) / "Scripts" / "pythonw.exe")
    s.Arguments = "-m vesper"
    s.WorkingDirectory = str(ROOT)
    s.Description = "Vesper"
    s.Save()


def friendly(error: str) -> str:
    error = redact.scrub(error)
    low = fold(error).removeprefix("connection lost: ")
    away = "I can't reach the AI provider. Check the internet (or local Ollama server) and tell me again."
    if lost := error.startswith("connection lost"):  # something of the answer has been said or done: not all of it again
        away = "The connection to the AI was lost, so I stopped there. Tell me what is still missing."
    if low.startswith(("network error", "http 407")):  # before the words below, which such an error may contain: "self-signed", "407 proxy authentication"
        if "certificate" in low or "ssl" in low:
            return "I can't get a secure connection to the AI provider. An antivirus, a company network or a wrong clock on this PC may be in the way."
        if "proxy" in low or low.startswith("http 407"):
            return "The proxy doesn't let me through to the AI provider. Check its address and login in Windows."
        return away
    if any(w in low for w in ("quota", "exhausted", "limit", "429")):
        return "I've hit the AI rate or quota limit, so I can't think for a while. Quick things like scrolling, opening apps and volume still work."
    if any(w in low for w in ("no gemini api key", "no openai api key", "no anthropic api key", "no openrouter api key",
                              "no deepseek api key", "no vercel ai gateway key", "no api key", "codex cli not found")):
        return error
    if any(w in low for w in ("login", "logged", "sign in", "signed", "authenticat", "401", "oauth")):
        return "AI authentication failed. Check your API key or `codex login` in Brain settings."
    if lost or any(w in low for w in ("network", "connect", "enotfound", "timeout", "socket", "unavailable", "no such host")):
        return away
    return f"Something went wrong on my side: {error[:200]}"
