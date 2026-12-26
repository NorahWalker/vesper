"""Two soft notes: rising when the microphone opens, falling when it closes."""

from __future__ import annotations

import wave
import winsound
from pathlib import Path

import numpy as np

RATE = 44100


def _notes(freqs: tuple[float, ...]) -> np.ndarray:
    gap, tail = int(RATE * 0.075), int(RATE * 0.30)
    out = np.zeros(gap * (len(freqs) - 1) + tail)
    t = np.arange(tail) / RATE
    env = np.minimum(1, t / 0.006) * np.exp(-t * 15)
    for i, f in enumerate(freqs):
        tone = np.sin(2 * np.pi * f * t) + 0.22 * np.sin(4 * np.pi * f * t) * np.exp(-t * 20)
        out[i * gap:i * gap + tail] += tone * env
    return out * 0.10


def play(on: bool, folder: Path) -> None:
    path = folder / f"chime-{'on' if on else 'off'}.wav"
    if not path.exists():
        folder.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes((_notes((659.3, 987.8) if on else (987.8, 659.3)) * 32767).astype("<i2").tobytes())
    winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
