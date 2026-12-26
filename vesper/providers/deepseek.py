"""DeepSeek Chat Completions (OpenAI format), streamed with norm1000 coordinates."""

from __future__ import annotations

from typing import Any, Sequence

from .base import ImageFrame, Message, ProviderError
from .openai_compatible import OpenAICompatibleProvider


class DeepSeekProvider(OpenAICompatibleProvider):
    def __init__(self, model: str, api_key: str | None, base_url: str) -> None:
        super().__init__(model, api_key, base_url, vendor="deepseek", require_key=True)
        self.coordinate_space = "norm1000"

    def headers(self) -> dict[str, str]:
        if not self._key:
            raise ProviderError("no DeepSeek API key (set DEEPSEEK_API_KEY)")
        return super().headers()

    def payload(self, messages: list[Message], images: Sequence[ImageFrame], max_tokens: int) -> dict[str, Any]:
        p = super().payload(messages, images, max_tokens)
        p["thinking"] = {"type": "disabled"}
        return p
