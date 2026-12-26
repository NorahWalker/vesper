"""The microphone: finds sentences in what it hears and has them turned into text (hearing.py). Audio never leaves this computer."""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from ..config import Settings
from .hearing import Said

log = logging.getLogger("vesper.ears")
RATE = 16000
BLOCK = 320  # 20 ms


@dataclass
class Heard:
    text: str
    lang: str
    seconds: float  # audio length
    took: float  # time from the end of speech to text
    barge: bool = False  # said while Vesper was speaking
    other: str = ""  # what the second pair of ears understood, when that differs
    words: list[tuple[str, float]] = field(default_factory=list)  # each word and the moment it began (time.monotonic)
    span: tuple[float, float] = (0.0, 0.0)  # when the talking began and ended
    each: tuple[str, ...] = ()  # what either pair of ears wrote, also when it was not used


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x)))) if len(x) else 0.0


class Ears:
    """The microphone, switched on and off by the user. While on, it finds sentences by the silence after them."""

    PRE_ROLL = 15  # blocks kept from before speech is noticed, so the first syllable is not lost
    SPEC_SILENCE = 8  # blocks of quiet (160 ms) that start an early transcription
    END_SILENCE = 30  # blocks of quiet (600 ms) that end a sentence, unless `patience` knows better from the words

    def __init__(self, settings: Callable[[], Settings], hearing, on_heard: Callable[[Heard], None],
                 on_level: Callable[[float], None] = lambda v: None, on_problem: Callable[[str], None] = lambda m: None,
                 muted: Callable[[], bool] = lambda: False, on_pause: Callable[[], None] = lambda: None,
                 on_barge: Callable[[], None] = lambda: None, on_start: Callable[[], None] = lambda: None,
                 patience: Callable[[str], float] = lambda text: 0.6,
                 on_partial: Callable[..., None] = lambda text, each=(): None) -> None:
        self.on_start = on_start  # the user begins to talk
        self.patience = patience  # the seconds of quiet after these words that mean the user has finished
        self.on_partial = on_partial  # partial words while the user is still speaking, and what each pair of ears wrote
        self.on_pause = on_pause  # the user stopped talking, perhaps for good: a chance to prepare
        self.on_barge = on_barge  # the user seems to be talking over Vesper
        self.settings, self.hearing = settings, hearing
        self.on_heard, self.on_level, self.on_problem, self.muted = on_heard, on_level, on_problem, muted
        self.lock = threading.RLock()
        self.pre: deque[np.ndarray] = deque(maxlen=self.PRE_ROLL)
        self.rec: list[np.ndarray] = []
        self.on = False
        self.recording = self.barge = False
        self.noise = 0.004
        self.echo = 0.02  # how loud Vesper's own voice comes back into the microphone
        self.floor = 0.008
        self.quiet = self.voiced = 0
        self.spec: _Speculation | None = None
        self.stream = None
        self.src_rate = RATE
        self._loud_run = 0
        self._writing = 0  # sentences that are over but not yet text
        self._utt_id = 0
        self._partial_busy = False
        self._last_partial_voiced = 0
        self.last_voice = self.began = time.monotonic()

    # -- device ----------------------------------------------------------
    def _device(self):
        import sounddevice as sd

        want = self.settings().mic.lower().strip()
        if want:
            for i, d in enumerate(sd.query_devices()):
                if d["max_input_channels"] and want in d["name"].lower():
                    return i
            self.on_problem(f"microphone {want!r} not found, using the default one")
        return None

    def open(self) -> None:
        import sounddevice as sd

        with self.lock:
            if self.stream and self.stream.active:
                return
            self.close()
            self.stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=BLOCK,
                                         device=self._device(), callback=self._callback, latency="low")
            self.stream.start()

    def close(self) -> None:
        with self.lock:
            if self.stream:
                self.stream.close()
                self.stream = None
            self.pre.clear()

    # -- on and off ------------------------------------------------------
    def turn_on(self) -> bool:
        try:
            self.open()
        except Exception as e:  # noqa: BLE001 - PortAudio errors have no common base
            self.on_problem(f"cannot open the microphone: {e}")
            return False
        with self.lock:
            self.on, self.recording, self._loud_run = True, False, 0
            self.last_voice = time.monotonic()
        return True

    def turn_off(self) -> None:
        """What was being said is still handled; then the device is closed."""
        with self.lock:
            self.on = False
            if self.recording:
                self._finish()
        threading.Thread(target=self.close, daemon=True, name="mic-close").start()

    # -- audio -----------------------------------------------------------
    def _callback(self, data, _frames, _time, _status) -> None:
        self.on_audio(data[:, 0].copy())

    def on_audio(self, x: np.ndarray) -> None:
        level = rms(x)
        with self.lock:
            if not self.on:
                return
            if not self.recording:
                self.pre.append(x)
                if self.muted():
                    self._over_voice(level)
                    return
                loud = level > max(0.008, self.noise * 3.2)
                self.noise = 0.97 * self.noise + 0.03 * min(level, 0.03)
                self.on_level(level)
                self._loud_run = self._loud_run + 1 if loud else 0
                if self._loud_run >= 4:
                    self._begin(max(0.008, self.noise * 2.2), False)
                return
            self.rec.append(x)
            self.on_level(level)
            if level > self.floor:
                self.quiet = 0
                self.voiced += 1
                self.last_voice = time.monotonic()
                self.spec = None  # more speech: the early text is out of date
                if not self.barge and self.voiced >= 16 and self.voiced - self._last_partial_voiced >= 18 and not self._partial_busy:
                    self._last_partial_voiced = self.voiced
                    self._partial_busy = True
                    threading.Thread(target=self._run_partial, args=(self._utt_id, self._audio()), daemon=True, name="stt-mid").start()
            else:
                self.quiet += 1
                if self.quiet == self.SPEC_SILENCE and self.voiced >= 5:
                    self.spec = _Speculation(self.hearing, self._audio(), self.patience, self.on_partial)
                    self.on_pause()
            if self.quiet >= self._enough() or len(self.rec) > 50 * 28:
                self._finish()

    @property
    def hearing_more(self) -> bool:
        """The user is saying something, or has just said it and it is not text yet."""
        return self.recording and not self.barge or self._writing > 0

    def _enough(self) -> int:
        """Blocks of quiet to wait for. A finished command is acted on at once; after "and then" there is time to think."""
        wait = self.spec.wait if self.spec else None
        return self.END_SILENCE if wait is None else max(self.SPEC_SILENCE + 1, round(wait * RATE / BLOCK))

    def _over_voice(self, level: float) -> None:
        """Vesper is speaking. Only a voice clearly louder than its own echo counts."""
        limit = max(0.025, self.echo * 3.2)
        self.echo += (min(level, 0.2) - self.echo) * 0.01
        self._loud_run = self._loud_run + 1 if level > limit and self.settings().barge_in else max(0, self._loud_run - 2)
        if self._loud_run >= 9:
            self._begin(limit / 2, True)
            self.on_barge()

    def _audio(self) -> np.ndarray:
        return np.concatenate(self.rec) if self.rec else np.zeros(0, np.float32)

    def _run_partial(self, utt_id: int, audio: np.ndarray) -> None:
        try:
            if hasattr(self.hearing, "partial_transcribe"):
                text = self.hearing.partial_transcribe(audio)
                if text and utt_id == self._utt_id and self.recording:
                    self.on_partial(text)
        finally:
            self._partial_busy = False

    def _begin(self, floor: float, barge: bool) -> None:
        self._utt_id += 1
        self._last_partial_voiced = 0
        self.recording, self.barge, self.floor = True, barge, floor
        self.rec = list(self.pre)
        self.quiet, self.voiced = 0, self._loud_run
        self.spec, self.last_voice = None, time.monotonic()
        self.began = self.last_voice - len(self.rec) * BLOCK / RATE
        self.on_start()

    def _finish(self) -> None:
        self._utt_id += 1
        audio, spec, voiced, barge = self._audio(), self.spec, self.voiced, self.barge
        began, quiet = self.began, self.quiet
        self.recording, self.rec, self.spec, self._loud_run = False, [], None, 0
        ended = time.perf_counter()
        if voiced < 5 or len(audio) < RATE * 0.25:
            self.on_heard(Heard("", "", len(audio) / RATE, 0, barge))
            return

        self._writing += 1

        def work() -> None:
            try:
                s = spec.result() if spec else self.hearing.transcribe(audio)
            except Exception as e:  # noqa: BLE001
                log.exception("transcription failed")
                self.on_problem(f"speech recognition failed: {e}")
                self._writing -= 1
                return
            seconds = len(audio) / RATE
            self.on_heard(Heard(s.text, s.lang, seconds, time.perf_counter() - ended, barge, s.other, [(w, began + t) for w, t in s.words],
                                (began + (self.PRE_ROLL - 4) * BLOCK / RATE, began + seconds - quiet * BLOCK / RATE), s.each))
            self._writing -= 1

        threading.Thread(target=work, daemon=True, name="stt").start()


class _Speculation:
    """Transcribes while the user is quiet but may still go on."""

    def __init__(self, hearing, audio: np.ndarray, patience: Callable[[str], float],
                 on_partial: Callable[..., None] = lambda text, each=(): None) -> None:
        self.out: Said | None = None
        self.wait: float | None = None  # seconds of quiet that are enough after these words
        self.error: Exception | None = None

        def run() -> None:
            try:
                out = hearing.transcribe(audio)
                if out.text:
                    self.wait = patience(out.text)
                if out.text or out.each:
                    on_partial(out.text, out.each)
                self.out = out
            except Exception as e:  # noqa: BLE001 - re-raised in result()
                self.error = e

        self.t = threading.Thread(target=run, daemon=True, name="stt-early")
        self.t.start()

    def result(self) -> Said:
        self.t.join(30)
        if self.error:
            raise self.error
        if self.out is None:
            raise TimeoutError("speech recognition took too long")
        return self.out


os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
