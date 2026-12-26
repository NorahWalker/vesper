"""Offline zero-key demo provider (`fake:demo`) ported from Freefall."""

from __future__ import annotations

import asyncio
from typing import AsyncIterator, Sequence

from .base import ImageFrame, Message, StreamTiming

DEFAULT_SCRIPT = "Vesper is running in offline Demo mode. Configure an API key, Codex CLI, or Ollama in Control Panel.\n> done\n"


class FakeProvider:
    coordinate_space = "pixels"
    base_url = ""

    def __init__(self, model: str = "demo", script: str | list[str] | None = None, delay_s: float = 0.0) -> None:
        self.model = model or "demo"
        self.name = f"fake:{self.model}"
        self.scripts = [script] if isinstance(script, str) else list(script or [DEFAULT_SCRIPT])
        self.delay_s = delay_s
        self.calls = 0
        self.timing = StreamTiming()

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[ImageFrame] = (),
        max_tokens: int = 900,
    ) -> AsyncIterator[str]:
        self.timing = StreamTiming()
        idx = min(self.calls, len(self.scripts) - 1)
        self.calls += 1
        text = self.scripts[idx]
        for i in range(0, len(text), 12):
            if self.delay_s:
                await asyncio.sleep(self.delay_s)
            self.timing.mark_token()
            yield text[i:i + 12]
        self.timing.mark_done()
