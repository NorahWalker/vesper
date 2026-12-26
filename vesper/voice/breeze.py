"""Vesper's natural voice: Breeze TTS 2, run by audio.cpp as a program of its own on this computer.

It needs about 4 GB of graphics memory, so it is started when there is room and stopped when a game or
another program needs the space. Nothing leaves this computer: it listens on 127.0.0.1 only.
"""

from __future__ import annotations

import http.client
import json
import logging
import time
from pathlib import Path
from typing import Callable, Iterator

import numpy as np

from ..config import ROOT
from .engine import EXE, Engine, free_mb  # noqa: F401 - free_mb is looked up here

log = logging.getLogger("vesper.breeze")
MODEL = ROOT / "models" / "breeze" / "breeze-tts-2-q4_k.gguf"
HERE = Path(__file__).parent
RATE = 24000
NEED_MB = 4600  # what must be free to start: the 4 GB it takes, and some air for everything else
LOW_MB = 300  # less than this left for others: give the memory back
GAME_MB = 1500  # this much more is kept free while something fills the whole screen
MANNER = {"slow": "Speak slowly and softly, with long, easy pauses, like someone talking quietly late in the evening.",
          "normal": "Speak like a real person chatting with someone she is close to: warm, relaxed, spontaneous.",
          "fast": "Speak briskly and lightly, a little faster than usual, warm and spontaneous."}


def installed() -> bool:
    return EXE.exists() and MODEL.exists()


class Breeze(Engine):
    name = "voice"

    def __init__(self) -> None:
        super().__init__()
        self.said = (HERE / "voice.txt").read_text(encoding="utf-8").strip()

    def model(self) -> dict:
        return {"family": "breeze_tts", "path": MODEL.as_posix(), "task": "tts", "mode": "streaming",
                "session_options": {"breeze_tts.reference_cache_slots": 1},
                "default_voice_preset": {"voice_ref": (HERE / "voice.wav").as_posix(), "reference_text": self.said}}

    def first_use(self) -> None:
        for _ in self.pcm("Okay, I'm here.", "normal", lambda: False):  # reads the reference voice, once
            pass

    # -- speaking --------------------------------------------------------
    def pcm(self, text: str, pace: str, cancelled: Callable[[], bool]) -> Iterator[np.ndarray]:
        """Pieces of 24 kHz sound as they are made. Leaving early makes the program stop as well."""
        body = {"model": "vesper", "input": text, "stream": True, "stream_format": "audio", "response_format": "pcm",
                "options": {"instruct": MANNER[pace], "temperature": "0.9", "seed": str(time.perf_counter_ns() % 1_000_000),
                            "stream_frames_per_event": "8"}}
        with self.lock:
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
            try:
                c.request("POST", "/v1/audio/speech", json.dumps(body), {"Content-Type": "application/json"})
                r = c.getresponse()
                if r.status != 200:
                    raise RuntimeError(f"voice program: {r.read()[:300]!r}")
                left = b""
                while not cancelled():
                    got = r.read1(1 << 16)
                    if not got:
                        return
                    got = left + got
                    left = got[len(got) & ~1:]
                    if len(got) > 1:
                        yield np.frombuffer(got[:len(got) & ~1], np.int16).astype(np.float32) / 32768
            finally:
                c.close()
