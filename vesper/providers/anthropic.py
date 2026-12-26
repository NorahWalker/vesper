"""Anthropic Claude Messages API direct SSE streaming adapter."""

from __future__ import annotations

import re
from typing import Any, AsyncIterator, Sequence

from ._http import sse_json
from .base import ImageFrame, Message, ProviderError, StreamTiming

API_VERSION = "2023-06-01"
THINKING_HEADROOM = 2048
MAX_OUTPUT_CAP = 128000
WHOLE = {"end_turn", "stop_sequence", "tool_use"}  # after any other stop_reason the last line may be only half there
CLAUDE_GENERATION = re.compile(r"claude-(?:[a-z]+-)?(\d+)")


def output_budget(model: str, max_tokens: int) -> int:
    if "claude" not in model.lower():
        return max_tokens
    m = CLAUDE_GENERATION.search(model.lower())
    if m and int(m.group(1)) < 5:
        return max_tokens
    return max(max_tokens, min(max_tokens + THINKING_HEADROOM, MAX_OUTPUT_CAP))


def build_payload(model: str, messages: list[Message], images: Sequence[ImageFrame], max_tokens: int) -> dict[str, Any]:
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    convo: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "system":
            continue
        convo.append({"role": m.role, "content": [{"type": "text", "text": m.content}]})
    if images:
        if not convo or convo[-1]["role"] != "user":
            convo.append({"role": "user", "content": []})
        blocks = [
            {"type": "image", "source": {"type": "base64", "media_type": f.mime, "data": f.b64()}}
            for f in images
        ]
        convo[-1]["content"] = blocks + convo[-1]["content"]
    payload: dict[str, Any] = {
        "model": model,
        "max_tokens": output_budget(model, max_tokens),
        "messages": convo,
        "stream": True,
    }
    if system:
        payload["system"] = system
    return payload


class AnthropicProvider:
    coordinate_space = "pixels"

    def __init__(self, model: str, api_key: str | None, base_url: str) -> None:
        self.model = model
        self.name = f"anthropic:{model}"
        self._key = api_key or ""
        self.base_url = base_url.rstrip("/")
        self.timing = StreamTiming()

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[ImageFrame] = (),
        max_tokens: int = 900,
    ) -> AsyncIterator[str]:
        if not self._key:
            raise ProviderError("no Anthropic API key (set ANTHROPIC_API_KEY or configure it in Brain settings)")
        self.timing = StreamTiming()
        headers = {
            "x-api-key": self._key,
            "anthropic-version": API_VERSION,
            "content-type": "application/json",
        }
        payload = build_payload(self.model, messages, images, max_tokens)
        secrets = (self._key,)
        async for ev in sse_json(
            f"{self.base_url}/messages",
            headers=headers,
            payload=payload,
            timing=self.timing,
            base_url=self.base_url,
            model_spec=self.name,
            last=lambda e: e.get("type") == "message_stop",
            secrets=secrets,
        ):
            kind = ev.get("type")
            if kind == "content_block_delta":
                delta = ev.get("delta") or {}
                if delta.get("type") == "text_delta":
                    text = delta.get("text")
                    if isinstance(text, str) and text:
                        self.timing.mark_token()
                        yield text
            elif kind == "message_start":
                usage = (ev.get("message") or {}).get("usage") or {}
                self.timing.input_tokens = usage.get("input_tokens")
            elif kind == "message_delta":
                self.timing.output_tokens = (ev.get("usage") or {}).get("output_tokens")
                why = (ev.get("delta") or {}).get("stop_reason")
                if why and why not in WHOLE:
                    self.timing.truncated = True
            elif kind == "error":
                err_type = (ev.get("error") or {}).get("type", "unknown")
                raise ProviderError(f"Anthropic error: {err_type}", secrets=secrets)
            elif kind == "message_stop":
                self.timing.mark_done()
                return
