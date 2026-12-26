"""Speech to text, made for Vietnamese with English words in it. Everything runs on this computer.

Two pairs of ears listen to every sentence:
- the wide ones (Qwen3-ASR 1.7B, graphics card, 2.9 GB) know English words and names;
- the Vietnamese ones (Gipformer 1.5, processor) are stronger on accents and dialects, and know when each word was said.
Where they disagree, the mind gets both. When a game needs the graphics memory, Whisper takes over from the wide ones.

Measured on 100 sentences of Vietnamese tech talk, words wrong: Whisper turbo 36 %, Gipformer 28 %, Qwen3-ASR 27-28 %,
the better of the last two 20 %.
"""

from __future__ import annotations

import concurrent.futures
import http.client
import io
import json
import logging
import re
import threading
import time
import uuid
import wave
from dataclasses import dataclass, field
from typing import Callable

import numpy as np
from rapidfuzz import fuzz

from ..config import ROOT, Settings
from ..win.windows import fold
from . import engine
from .tts import language_of

log = logging.getLogger("vesper.hearing")
RATE = 16000
EARS = ROOT / "models" / "ears"
WIDE_MB = 3500  # what must be free to start the wide ears: the 2.9 GB they take, and some air
LOW_MB = 250  # less than this left for others while the voice has already given way: give it back


@dataclass
class Said:
    text: str = ""
    lang: str = "vi"
    other: str = ""  # what the second pair of ears made of it, when that differs
    words: list[tuple[str, float]] = field(default_factory=list)  # each word and when it began, in seconds; Vietnamese only
    each: tuple[str, ...] = ()  # what either pair of ears wrote, also when it was not used: one of them may have heard "dừng"


# -- the Vietnamese ears ---------------------------------------------------
def _mel(bins: int = 80, n: int = 512, low: float = 20.0, high: float = 7600.0) -> np.ndarray:
    def m(f):
        return 1127.0 * np.log(1 + f / 700.0)

    f = m(np.arange(n // 2) * RATE / n)
    step = (m(high) - m(low)) / (bins + 1)
    out = np.zeros((bins, n // 2 + 1), np.float32)
    for b in range(bins):
        left, mid, right = (m(low) + step * (b + i) for i in range(3))
        out[b, :n // 2] = np.where((f > left) & (f < right), np.where(f <= mid, (f - left) / (mid - left), (right - f) / (right - mid)), 0)
    return out


_BANKS = _mel().T
_WINDOW = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)) ** 0.85


def fbank(x: np.ndarray) -> np.ndarray:
    """The sound features this family of models was trained on (Kaldi's, 25 ms every 10 ms)."""
    frames = (len(x) + 80) // 160
    pad = np.concatenate([x[:400][::-1], x, x[-400:][::-1]])
    y = pad[(280 + np.arange(frames) * 160)[:, None] + np.arange(400)].astype(np.float64)
    y -= y.mean(1, keepdims=True)
    y = np.concatenate([y[:, :1] * 0.03, y[:, 1:] - 0.97 * y[:, :-1]], 1) * _WINDOW
    return np.log(np.maximum(np.abs(np.fft.rfft(y, 512)) ** 2 @ _BANKS, 1.1920929e-07)).astype(np.float32)


class Viet:
    """Gipformer 1.5, a transducer: about 50 ms for a sentence, on the processor."""

    folder = EARS / "gipformer"

    def __init__(self) -> None:
        import onnxruntime as ort

        opt = ort.SessionOptions()
        opt.intra_op_num_threads = 6
        self.enc, self.dec, self.join = (ort.InferenceSession(str(self.folder / f"{n}.int8.onnx"), opt, providers=["CPUExecutionProvider"])
                                         for n in ("encoder", "decoder", "joiner"))
        lines = (self.folder / "tokens.txt").read_text(encoding="utf-8").splitlines()
        self.tokens = {int(i): t for t, i in (ln.rsplit(" ", 1) for ln in lines if ln.strip())}
        self(np.zeros(RATE, np.float32))

    @classmethod
    def installed(cls) -> bool:
        return (cls.folder / "encoder.int8.onnx").exists()

    def __call__(self, x: np.ndarray) -> list[tuple[str, float]]:
        """Words, each with the second it began."""
        if len(x) < 800:
            return []
        f = fbank(x)
        sound, n = self.enc.run(None, {"x": f[None], "x_lens": np.array([len(f)], np.int64)})
        n = int(n[0])
        last = [0, 0]
        state = self.dec.run(None, {"y": np.array([last], np.int64)})[0]
        out: list[tuple[str, float]] = []
        for i in range(n):
            y = int(self.join.run(None, {"encoder_out": sound[:, i], "decoder_out": state})[0].argmax())
            t = self.tokens.get(y, "")
            if y == 0 or t.startswith("<"):
                continue
            last = [last[1], y]
            state = self.dec.run(None, {"y": np.array([last], np.int64)})[0]
            if t.startswith("▁") or not out:
                out.append((t.lstrip("▁").lower(), i * len(x) / RATE / n))
            else:
                out[-1] = (out[-1][0] + t.lower(), out[-1][1])
        return [w for w in out if w[0]]


# -- the wide ears -----------------------------------------------------------
class Wide(engine.Engine):
    """Qwen3-ASR 1.7B: knows English words inside Vietnamese, and 28 more languages."""

    name = "ears"
    path = EARS / "qwen3-asr-1.7b-q8_0.gguf"

    @classmethod
    def installed(cls) -> bool:
        return engine.EXE.exists() and cls.path.exists()

    def model(self) -> dict:
        return {"family": "qwen3_asr", "path": self.path.as_posix(), "task": "asr", "mode": "offline"}

    def first_use(self) -> None:
        for seconds in (1, 4):
            self(np.random.default_rng(0).normal(0, 0.003, RATE * seconds).astype(np.float32))

    def __call__(self, x: np.ndarray, language: str = "") -> str:
        b = io.BytesIO()
        with wave.open(b, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
        mark = uuid.uuid4().hex
        fields = {"model": "vesper", **({"language": language} if language else {})}
        body = b"".join(f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items())
        body += (f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\nContent-Type: audio/wav\r\n\r\n').encode() + \
            b.getvalue() + f"\r\n--{mark}--\r\n".encode()
        with self.lock:
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=12)
            try:
                c.request("POST", "/v1/audio/transcriptions", body, {"Content-Type": f"multipart/form-data; boundary={mark}"})
                r = c.getresponse()
                got = r.read()
                if r.status != 200:
                    raise RuntimeError(f"ears program: {got[:300]!r}")
                return str(json.loads(got).get("text", "")).strip()
            finally:
                c.close()


# -- Whisper, when the card has no room for the wide ears ----------------------
def unsure(text: str, logprob: float) -> bool:
    """A cough or a hum comes out as a short phrase Whisper itself doubts. Measured on this PC: real short
    commands score above -0.45 (nearly all above -0.2), invented ones around -0.4 to -1."""
    return len(text.split()) <= 4 and logprob < -0.55


class Whisper:
    def __init__(self, settings: Callable[[], Settings]) -> None:
        self.settings = settings
        self.model = None

    def load(self) -> None:
        from .cuda import enable

        enable()
        from faster_whisper import WhisperModel

        name = self.settings().stt_model
        for device, kind in (("cuda", "int8_float16"), ("cpu", "int8")):
            for offline in (True, False):  # a cached model must also load without internet
                try:
                    self.model = WhisperModel(name, device=device, compute_type=kind, local_files_only=offline, cpu_threads=8)
                    # The first run compiles GPU kernels, which can take seconds: do it now.
                    self._run(np.random.default_rng(0).normal(0, 0.003, RATE).astype(np.float32), "vi")
                    return
                except Exception as e:  # noqa: BLE001
                    log.warning("whisper %s on %s (offline=%s): %s", name, device, offline, e)
                    self.model = None
        raise RuntimeError("Whisper could not start on the graphics card or the processor")

    def _run(self, x: np.ndarray, lang: str | None):
        # Names only: a whole command in here comes back as something the user "said".
        segs, info = self.model.transcribe(
            x, language=lang, beam_size=1, temperature=0, without_timestamps=True, condition_on_previous_text=False,
            hotwords=", ".join(self.settings().vocabulary[:40]) or None, max_new_tokens=160)
        segs = list(segs)
        text = "".join(s.text for s in segs).strip()
        if text and unsure(text, min(s.avg_logprob for s in segs)):
            log.info("too unclear to act on")
            text = ""
        return text, info

    def __call__(self, x: np.ndarray) -> str:
        text, info = self._run(x, None)
        if info.language not in ("vi", "en"):
            p = dict(info.all_language_probs or [])
            text, _ = self._run(x, "vi" if p.get("vi", 0) >= p.get("en", 0) else "en")
        return text


# -- together --------------------------------------------------------------------
# What speech recognition writes when it hears nothing; YouTube subtitles taught it to.
_GHOSTS = re.compile(
    r"(?:các bạn )?hãy (subscribe|đăng ký|like và share).*(kênh|channel|video).*|cảm ơn (các bạn|quý vị)( đã)?( theo dõi| xem| lắng nghe).*"
    r"|.*ghiền mì gõ.*|hẹn gặp lại.*(video|bạn).*|thanks? (you )?for watching.*|please subscribe.*|you|bye\.?|\W*", re.I)
_FOREIGN = re.compile(r"[Ѐ-ӿ؀-ۿऀ-෿฀-๿぀-ヿ㐀-鿿가-힯]")


def is_ghost(text: str) -> bool:
    t = text.strip()
    if _GHOSTS.fullmatch(t.strip(" .!")):
        return True
    words = t.lower().split()
    return len(words) >= 8 and len(set(words)) <= max(2, len(words) // 6)


def alike(a: str, b: str) -> float:
    a, b = (" ".join(re.sub(r"[^\w ]+", " ", fold(t)).split()) for t in (a, b))
    return fuzz.ratio(a, b)


def combine(main: str, words: list[tuple[str, float]], both: bool = True) -> Said:
    """One answer from two pairs of ears. `both`: the Vietnamese ones did listen."""
    viet = " ".join(w for w, _ in words)
    if is_ghost(main):
        main = ""
    if both and main and not words and len(main.split()) <= 4:
        return Said()  # one of them heard nothing at all: a chair, a cough
    if not main:
        if len(words) < 2:
            return Said()
        main, viet = viet[:1].upper() + viet[1:], ""
    lang = language_of(main)
    if lang == "vi":
        return Said(main, "vi", viet if viet and alike(main, viet) < 97 else "", words)
    close = alike(main, viet) if viet else 0  # Vietnamese ears write nonsense for English: only of use when it nearly fits
    return Said(main, "en", viet if 70 <= close < 97 else "", words if close >= 70 else [])


class Hearing:
    """`transcribe` for the microphone, with whichever ears there is room for."""

    def __init__(self, settings: Callable[[], Settings]) -> None:
        self.settings = settings
        self.viet: Viet | None = None
        self.wide: Wide | None = None
        self.whisper: Whisper | None = None
        self.voice_gave_way: Callable[[], bool] = lambda: True
        self.fullscreen = False
        self.pool = concurrent.futures.ThreadPoolExecutor(2, "hearing")
        self._swap = threading.Lock()
        self._closing = threading.Event()

    @property
    def ready(self) -> bool:
        return bool(self.viet or self.wide or self.whisper)

    @property
    def wants_card(self) -> bool:
        return Wide.installed() and self.wide is None

    def load(self) -> None:
        t = time.perf_counter()
        job = self.pool.submit(self._load_viet)
        if not self._start_wide():
            self._start_whisper()
        job.result()
        if not self.ready:
            raise RuntimeError("no speech recognition could start")
        log.info("ears ready in %.1fs: %s%s, %s MB of graphics memory left", time.perf_counter() - t, "Qwen3-ASR" if self.wide else "Whisper",
                 " and Gipformer" if self.viet else "", engine.free_mb())
        if Wide.installed():
            threading.Thread(target=self._mind_the_card, daemon=True, name="ears-card").start()

    def _load_viet(self) -> None:
        if Viet.installed():
            try:
                self.viet = Viet()
            except Exception as e:  # noqa: BLE001 - the other ears still work
                log.warning("Vietnamese ears: %s", e)

    def _start_wide(self) -> bool:
        free = engine.free_mb()
        if not Wide.installed() or free is None or free < WIDE_MB:
            return False
        w = Wide()
        try:
            w.start()
        except Exception as e:  # noqa: BLE001 - Whisper takes over
            log.warning("wide ears: %s", e)
            w.stop()
            return False
        self.wide, old = w, self.whisper
        if old:
            self.whisper = None  # its memory goes back when nothing uses it any more
        return True

    def _start_whisper(self) -> None:
        w = Whisper(self.settings)
        try:
            w.load()
            self.whisper = w
        except Exception as e:  # noqa: BLE001
            log.warning("whisper: %s", e)

    def _mind_the_card(self) -> None:
        """Give the memory back when others run out of it, after the voice has, and come back when there is room."""
        low, wait = 0, 0.0
        while not self._closing.wait(3):
            free = engine.free_mb()
            if free is None:
                return
            if self.wide:
                low = low + 1 if free < LOW_MB and self.voice_gave_way() else 0
                if low < 3 and self.wide.alive:
                    continue
                log.info("the wide ears stop: %s", f"only {free} MB left for others" if self.wide.alive else "the program ended")
                with self._swap:
                    old, self.wide = self.wide, None
                    old.stop()
                self._start_whisper()
                low, wait = 0, time.monotonic() + 60
            elif free > WIDE_MB + 500 and time.monotonic() > wait:
                with self._swap:
                    ok = self._start_wide()
                log.info("the wide ears %s", "are back" if ok else "could not start")
                wait = time.monotonic() + 120

    def close(self) -> None:
        self._closing.set()
        if self.wide:
            self.wide.stop()

    # -- listening ---------------------------------------------------------
    def transcribe(self, x: np.ndarray) -> Said:
        second = self.pool.submit(self.viet, x) if self.viet else None
        main, wide, whisper = "", self.wide, self.whisper
        try:
            if wide:
                main = wide(x)
                if _FOREIGN.search(main):  # neither of the user's languages
                    main = wide(x, "Vietnamese")
            elif whisper:
                main = whisper(x)
        except Exception as e:  # noqa: BLE001 - the Vietnamese ears heard it too
            log.warning("main ears: %s", e)
            if second is None:
                raise
        words = []
        try:
            words = second.result() if second else []
        except Exception as e:  # noqa: BLE001 - what the main ears heard may be a stop
            log.warning("Vietnamese ears: %s", e)
            if not main:
                raise
            second = None
        said = combine(main, words, second is not None)
        if whisper and not wide and said.lang == "vi" and words and alike(main, " ".join(w for w, _ in words)) < 35:
            text = " ".join(w for w, _ in words)  # Whisper makes things up; these do not
            said = Said(text[:1].upper() + text[1:], "vi", main, words)
        said.each = tuple(t for t in (main, " ".join(w for w, _ in words)) if t)
        return said

    def partial_transcribe(self, x: np.ndarray) -> str:
        """Fast single-pass transcription while the user is still speaking."""
        try:
            if self.wide:
                text = self.wide(x)
                return "" if is_ghost(text) else text.strip()
            if self.viet:
                words = self.viet(x)
                return " ".join(w for w, _ in words).strip()
        except Exception:  # noqa: BLE001
            pass
        return ""

