"""Vercel AI Gateway adapter (OpenAI Chat Completions format)."""

from __future__ import annotations

from .base import ProviderError
from .openai_compatible import OpenAICompatibleProvider

BASE_URL = "https://ai-gateway.vercel.sh/v1"
KEY_ENV = "AI_GATEWAY_API_KEY"


class VercelProvider(OpenAICompatibleProvider):
    def __init__(self, model: str, api_key: str | None, base_url: str = BASE_URL) -> None:
        super().__init__(model, api_key, base_url or BASE_URL, vendor="vercel", require_key=True)

    def headers(self) -> dict[str, str]:
        if not self._key:
            raise ProviderError(f"no Vercel AI Gateway key (set {KEY_ENV})")
        return super().headers()
