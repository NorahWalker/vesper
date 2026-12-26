"""Vesper's voice, in English.

Two engines, both on this computer: the natural voice (breeze.py) while the graphics card has room for it,
and a light one (Kokoro, on the processor) when a game or another program has filled the card.

Text arrives as a stream, is cut into speakable pieces, synthesized ahead of
playback and played without gaps. interrupt() silences her within ~20 ms.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from typing import Callable, Iterator

import numpy as np

from ..config import ROOT, Settings
from . import breeze

log = logging.getLogger("vesper.tts")
RATE = 48000
MODELS = ROOT / "models"
GAIN = 2.0  # brings the natural voice to the usual loudness of speech
HOLD_S = 0.35  # sound kept back at the start of a sentence, so that a slow moment is not heard

_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]+")
_VI_CHARS = re.compile(r"[ăâđêôơưàảãáạằẳẵắặầẩẫấậèẻẽéẹềểễếệìỉĩíịòỏõóọồổỗốộờởỡớợùủũúụừửữứựỳỷỹýỵ]", re.I)


def language_of(text: str) -> str:
    """'vi' when the text carries Vietnamese letters, else 'en'."""
    return "vi" if len(_VI_CHARS.findall(text)) >= max(1, len(text) // 60) else "en"


_SOUND = re.compile(r"[(\[*]+\s*(?:soft |small |quiet |little )?(laugh|chuckle|giggle|sigh)(?:s|es|ing)?(?: softly| quietly)?\s*[)\]*]+", re.I)
_HALF = re.compile(r"\s*[(\[*]+\s*[a-z ]{0,14}$", re.I)


def shown(text: str) -> str:
    """For the eye: without the marks for laughing and sighing, also when one is still being written."""
    return re.sub(r"[ \t]{2,}", " ", _HALF.sub("", _SOUND.sub("", text))).strip()


def speakable(text: str) -> str:
    """Drop what sounds silly aloud: markdown, links, emoji, code. (laugh) and (sigh) stay, for the voice to do."""
    text = _SOUND.sub(lambda m: " (sigh) " if m[1].lower() == "sigh" else " (laugh) ", text)
    text = re.sub(r"```.*?(```|$)", " ", text, flags=re.S)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://(?:www\.)?([^/\s]+)\S*", r"\1", text)
    text = re.sub(r"^\s*(?:[-*•]|#{1,6}|>|\d+[.)])\s+", "", text, flags=re.M)
    text = re.sub(r"[*_`#|~]+", "", text)
    text = _EMOJI.sub("", text)
    text = re.sub(r"\s*\n+\s*", ". ", text)
    text = re.sub(r"([.!?…:;,])\s*\.(?=\s|$)", r"\1", text)
    text = " ".join(text.split())
    return text if any(c.isalnum() for c in text) else ""  # nothing to say in “…”


class Chunker:
    """Cuts streamed text into pieces: a short first one, for a fast start."""

    END = re.compile(r"[.!?…]+[\"')\]]*(?=\s)|\n+")
    SOFT = re.compile(r"[,;:–—](?=\s)")

    def __init__(self, quick: bool = False) -> None:
        self.buf = ""
        self.first = True
        self.long, self.enough = (0, 18) if quick else (70, 30)

    def feed(self, text: str) -> list[str]:
        self.buf += text
        out = []
        while (cut := self._cut()) is not None:
            piece, self.buf = self.buf[:cut], self.buf[cut:]
            piece = speakable(piece)
            if re.search(r"\w", piece):
                out.append(piece)
                self.first = False
        return out

    def _cut(self) -> int | None:
        for m in self.END.finditer(self.buf):
            before = self.buf[:m.end()].strip()
            if re.search(r"(?:^|\s)(?:\d+|[A-Z]|Mr|Mrs|Ms|Dr|vs|TP|v\.v)\.$", before):
                continue  # "1." or "Dr." is not the end of a sentence
            if len(before) >= (2 if self.first else 12):
                return m.end()
        if self.first and len(self.buf) > self.long:  # half a sentence sounds unnatural, so only when it is a long one
            for m in self.SOFT.finditer(self.buf):
                if m.end() >= self.enough:
                    return m.end()
        if len(self.buf) > 220:
            soft = [m.end() for m in self.SOFT.finditer(self.buf[:220])]
            return soft[-1] if soft and soft[-1] > 60 else (self.buf.rfind(" ", 60, 220) + 1 or None)
        return None

    def flush(self) -> list[str]:
        piece, self.buf = speakable(self.buf), ""
        self.first = True
        return [piece] if re.search(r"\w", piece) else []


def resample(x: np.ndarray, src: int, dst: int) -> np.ndarray:
    if src == dst or not len(x):
        return x
    import soxr

    return soxr.resample(x, src, dst).astype(np.float32)


# -- engines -------------------------------------------------------------
class Light:
    """Kokoro on the processor: needs nothing from the graphics card."""

    VOICE, SPEED = "af_heart", {"slow": 0.85, "normal": 0.98, "fast": 1.12}

    def __init__(self) -> None:
        import onnxruntime as ort
        from kokoro_onnx import Kokoro

        so = ort.SessionOptions()
        so.log_severity_level = 3
        so.intra_op_num_threads = 8
        sess = ort.InferenceSession(str(MODELS / "kokoro" / "kokoro-v1.0.onnx"), so, providers=["CPUExecutionProvider"])
        self.k = Kokoro.from_session(sess, str(MODELS / "kokoro" / "voices-v1.0.bin"))
        self.lock = threading.Lock()

    def stream(self, text: str, pace: str, cancelled: Callable[[], bool]) -> Iterator[np.ndarray]:
        text = shown(text)
        if any(c.isalnum() for c in text):
            with self.lock:
                a, sr = self.k.create(text, voice=self.VOICE, speed=self.SPEED[pace], lang="en-us")
            if not cancelled():
                yield resample(a.astype(np.float32), sr, RATE)


class Natural:
    """Breeze, resampled for the sound card."""

    def __init__(self) -> None:
        self.program = breeze.Breeze()
        self.program.start()

    def stream(self, text: str, pace: str, cancelled: Callable[[], bool]) -> Iterator[np.ndarray]:
        import soxr

        to_card = soxr.ResampleStream(breeze.RATE, RATE, 1, dtype="float32")
        held, n = [], 0
        for a in self.program.pcm(text, pace, cancelled):
            a = to_card.resample_chunk(np.tanh(a * GAIN * 0.9) / 0.9)
            if held is None:
                yield a
                continue
            held.append(a)
            n += len(a)
            if n > RATE * HOLD_S:
                yield np.concatenate(held)
                held = None
        if held:
            yield np.concatenate(held)
        yield to_card.resample_chunk(np.zeros(0, np.float32), last=True)


# -- playback ------------------------------------------------------------
class Player:
    """A ring of audio blocks fed to the sound card by a callback."""

    def __init__(self, on_level: Callable[[float], None] = lambda v: None) -> None:
        self.lock = threading.Lock()
        self.blocks: list[np.ndarray] = []
        self.pos = 0
        self.level = on_level
        self.stream = None
        self.playing = False
        self.quieter = False  # the user may be talking over Vesper
        self._gain = 1.0

    def _callback(self, out, frames, _time, _status) -> None:
        out.fill(0)
        done = 0
        with self.lock:
            while done < frames and self.blocks:
                b = self.blocks[0]
                n = min(frames - done, len(b) - self.pos)
                out[done:done + n, 0] = b[self.pos:self.pos + n]
                done += n
                self.pos += n
                if self.pos >= len(b):
                    self.blocks.pop(0)
                    self.pos = 0
            self.playing = bool(self.blocks)
        goal = 0.22 if self.quieter else 1.0
        if done and (goal != 1.0 or self._gain != 1.0):
            out[:, 0] *= np.linspace(self._gain, goal, frames, dtype=np.float32)
            self._gain = goal
        self.level(float(np.sqrt(np.mean(out ** 2))) if done else 0.0)

    def open(self) -> None:
        import sounddevice as sd

        if self.stream and self.stream.active:
            return
        if self.stream:
            self.stream.close()
        # Shared mode through MME follows the Windows default device and resamples for us.
        self.stream = sd.OutputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=960, latency="low",
                                      callback=self._callback)
        self.stream.start()

    def put(self, x: np.ndarray) -> None:
        if len(x):
            with self.lock:
                self.blocks.append(x)
                self.playing = True

    def clear(self) -> None:
        with self.lock:
            if self.blocks:
                rest = self.blocks[0][self.pos:self.pos + 480]
                self.blocks = [rest * np.linspace(1, 0, len(rest), dtype=np.float32)] if len(rest) else []
                self.pos = 0

    def close(self) -> None:
        if self.stream:
            self.stream.close()
            self.stream = None


class Voice:
    """Queue of text in, sound out. Safe to call from any thread."""

    def __init__(self, settings: Callable[[], Settings], on_state: Callable[[bool], None] = lambda on: None,
                 on_level: Callable[[float], None] = lambda v: None, player: Player | None = None) -> None:
        self.settings = settings
        self.on_state = on_state
        self.player = player or Player(on_level)
        self.q: queue.Queue = queue.Queue()
        self.generation = 0
        self.natural: Natural | None = None
        self.light: Light | None = None
        self._light_lock = threading.Lock()
        self._closing = threading.Event()
        self.slow_until = 0.0  # the card is too busy for the natural voice to keep up
        self.reserve = 0  # MB of graphics memory that is about to be taken, by speech recognition while Vesper starts
        self.fullscreen = False  # a game, most likely: it gets more room on the card
        self.chunker = Chunker()
        self.speaking = False
        self.first_audio_at: float | None = None
        self.last_error = ""
        self._busy = False
        self.lately = ""  # what Vesper has been saying, to recognise its own echo
        threading.Thread(target=self._work, daemon=True, name="tts").start()
        threading.Thread(target=self._watch, daemon=True, name="tts-state").start()

    def close(self) -> None:
        self._closing.set()
        if self.natural:
            self.natural.program.stop()

    # -- text in ---------------------------------------------------------
    def feed(self, text: str) -> None:
        if self.chunker.first and not self.chunker.buf:
            self.chunker = Chunker(quick=self.natural is None)  # the light voice makes a whole piece before it starts
        for piece in self.chunker.feed(text):
            self.q.put((self.generation, piece))

    def flush(self) -> None:
        for piece in self.chunker.flush():
            self.q.put((self.generation, piece))

    def say(self, text: str) -> None:
        self.feed(text)
        self.flush()

    def interrupt(self) -> None:
        self.generation += 1
        self.chunker = Chunker()
        self.player.clear()
        self.player.quieter = False

    @property
    def busy(self) -> bool:
        return self._busy or self.player.playing or not self.q.empty()

    # -- engines ---------------------------------------------------------
    def warm_up(self) -> None:
        """Get a voice ready: the natural one if the card has room, else the light one."""
        try:
            if not self._start_natural():
                self._get_light()
        except Exception as e:  # noqa: BLE001 - reported to the user, never fatal
            self.last_error = str(e)
            log.exception("no voice")
        threading.Thread(target=self._mind_the_card, daemon=True, name="tts-card").start()

    def _get_light(self) -> Light:
        with self._light_lock:
            if self.light is None:
                t = time.perf_counter()
                self.light = Light()
                log.info("light voice ready in %.1fs", time.perf_counter() - t)
            return self.light

    def _start_natural(self) -> bool:
        free = breeze.free_mb()
        if not breeze.installed() or free is None or free < breeze.NEED_MB + self.reserve:
            log.info("the natural voice has to wait: %s MB of graphics memory free", free)
            return False
        t = time.perf_counter()
        try:
            self.natural = Natural()
        except Exception:  # noqa: BLE001 - the light voice speaks instead
            log.exception("the natural voice did not start")
            return False
        log.info("natural voice ready in %.1fs, %s MB of graphics memory left", time.perf_counter() - t, breeze.free_mb())
        return True

    def _drop_natural(self, why: str) -> None:
        log.info("natural voice off: %s", why)
        old, self.natural = self.natural, None
        if old:
            old.program.stop()

    def _mind_the_card(self) -> None:
        """Give the graphics memory back when others run out of it, and return when there is room again."""
        low, wait = 0, 0.0
        while not self._closing.wait(3):
            free = breeze.free_mb()
            if free is None:
                return
            room = breeze.GAME_MB if self.fullscreen else 0
            if self.natural:
                low = low + 1 if free < breeze.LOW_MB + room else 0
                if not self.natural.program.alive:
                    self._drop_natural("the program ended")
                    wait = time.monotonic() + 30
                elif low >= 2 and not self.busy:
                    self._get_light()
                    self._drop_natural(f"only {free} MB of graphics memory left for everything else")
                    low, wait = 0, time.monotonic() + 45
            elif free >= breeze.NEED_MB + room and time.monotonic() > wait and not self._start_natural():
                wait = time.monotonic() + 120

    def synth(self, text: str, cancelled=lambda: False) -> Iterator[np.ndarray]:
        s = self.settings()
        volume = s.voice_volume
        natural = self.natural if time.monotonic() > self.slow_until else None
        if natural:
            t, made = time.perf_counter(), 0
            try:
                for a in natural.stream(text, s.pace, cancelled):
                    made += len(a)
                    yield np.clip(a * volume, -1, 1)
                took = time.perf_counter() - t
                if made > RATE * 2 and took > made / RATE * 1.1 and not cancelled():
                    log.info("the natural voice cannot keep up (%.1fs for %.1fs of sound)", took, made / RATE)
                    self.slow_until = time.monotonic() + 90
                return
            except Exception as e:  # noqa: BLE001 - fall back to the light voice
                self.last_error = str(e)
                log.warning("natural voice: %s", e)
                if made:
                    return
        for a in self._get_light().stream(text, s.pace, cancelled):
            yield np.clip(a * volume, -1, 1)

    # -- workers ---------------------------------------------------------
    def _work(self) -> None:
        while True:
            self._busy = False
            gen, text = self.q.get()
            if gen != self.generation:
                continue
            self._busy = True
            if self.natural:  # whatever has piled up meanwhile is said in one breath: it sounds more like talking
                while self.q.queue and self.q.queue[0][0] == gen and len(text) + len(self.q.queue[0][1]) < 420:
                    text += " " + self.q.get()[1]
            self.lately = (self.lately + " " + text)[-600:]
            try:
                self.player.open()
                for a in self.synth(text, lambda g=gen: g != self.generation):
                    if gen != self.generation:
                        break
                    if self.first_audio_at is None:
                        self.first_audio_at = time.perf_counter()
                    self.player.put(a)
                if gen == self.generation:
                    self.player.put(np.zeros(int(RATE * 0.11), np.float32))
            except Exception as e:  # noqa: BLE001 - e.g. the headset was unplugged
                self.last_error = str(e)
                log.exception("could not speak")
                self.player.close()

    def _watch(self) -> None:
        while True:
            now = self.busy
            if now != self.speaking:
                self.speaking = now
                self.on_state(now)
            time.sleep(0.03)
