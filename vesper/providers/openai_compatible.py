"""OpenAI-compatible, OpenRouter, DeepSeek, and Ollama/LM Studio SSE adapters."""

from __future__ import annotations

import logging
from typing import Any, AsyncIterator, Sequence

from ._http import sse_json
from .base import ImageFrame, Message, ProviderError, StreamTiming, model_space

log = logging.getLogger(__name__)
REASONING_HEADROOM = 2048
# The ways servers say that the model came to its end. After any other finish_reason the last line may be only half there.
WHOLE = {"stop", "stop_sequence", "eos", "eos_token", "end_turn", "tool_calls", "function_call"}
MANDATORY_REASONING = {"effort": "low", "exclude": True}


class OpenAICompatibleProvider:
    def __init__(
        self,
        model: str,
        api_key: str | None,
        base_url: str,
        vendor: str = "openai",
        require_key: bool = True,
    ) -> None:
        self.model = model
        self.vendor = vendor
        self.name = f"{vendor}:{model}"
        self._key = api_key or ""
        self.base_url = base_url.rstrip("/")
        self.require_key = require_key
        self.coordinate_space = model_space(model)
        self.timing = StreamTiming()

    def headers(self) -> dict[str, str]:
        if self.require_key and not self._key:
            raise ProviderError(f"no API key for {self.vendor}")
        h = {"content-type": "application/json"}
        if self._key:
            h["authorization"] = f"Bearer {self._key}"
        return h

    def payload(self, messages: list[Message], images: Sequence[ImageFrame], max_tokens: int) -> dict[str, Any]:
        convo: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "system":
                convo.append({"role": "system", "content": m.content})
            elif m.role == "assistant":
                convo.append({"role": "assistant", "content": m.content})
            else:
                convo.append({"role": "user", "content": [{"type": "text", "text": m.content}]})
        if images:
            if not convo or convo[-1]["role"] != "user":
                convo.append({"role": "user", "content": []})
            if isinstance(convo[-1]["content"], str):
                convo[-1]["content"] = [{"type": "text", "text": convo[-1]["content"]}]
            img_blocks = [
                {"type": "image_url", "image_url": {"url": f"data:{f.mime};base64,{f.b64()}"}}
                for f in images
            ]
            convo[-1]["content"] = img_blocks + convo[-1]["content"]
        return {
            "model": self.model,
            "messages": convo,
            "max_tokens": max_tokens,
            "temperature": 0.2,
            "stream": True,
            "stream_options": {"include_usage": True},
        }

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[ImageFrame] = (),
        max_tokens: int = 900,
    ) -> AsyncIterator[str]:
        self.timing = StreamTiming()
        headers = self.headers()
        payload = self.payload(messages, images, max_tokens)
        secrets = (self._key,) if self._key else ()
        async for ev in sse_json(
            f"{self.base_url}/chat/completions",
            headers=headers,
            payload=payload,
            timing=self.timing,
            base_url=self.base_url,
            model_spec=self.name,
            finished=lambda e: any(c.get("finish_reason") for c in e.get("choices") or ()),
            secrets=secrets,
        ):
            if "error" in ev:
                raise ProviderError(f"{self.vendor} error: {ev['error']}", secrets=secrets)
            usage = ev.get("usage")
            if isinstance(usage, dict):
                self.timing.input_tokens = usage.get("prompt_tokens")
                self.timing.output_tokens = usage.get("completion_tokens")
            for choice in ev.get("choices") or ():
                why = choice.get("finish_reason")
                if why and str(why).lower() not in WHOLE:
                    self.timing.truncated = True
                delta = choice.get("delta") or {}
                text = delta.get("content")
                if isinstance(text, str) and text:
                    self.timing.mark_token()
                    yield text


def reasoning_mandatory(exc: ProviderError) -> bool:
    text = str(exc)
    return text.startswith("HTTP 400 from ") and "reasoning is mandatory" in text.lower()


class OpenRouterProvider(OpenAICompatibleProvider):
    reasoning_required = False

    def __init__(self, model: str, api_key: str | None, base_url: str) -> None:
        super().__init__(model, api_key, base_url, vendor="openrouter", require_key=True)

    def headers(self) -> dict[str, str]:
        h = super().headers()
        h["x-title"] = "Vesper"
        return h

    def payload(self, messages: list[Message], images: Sequence[ImageFrame], max_tokens: int) -> dict[str, Any]:
        if self.reasoning_required:
            p = super().payload(messages, images, max_tokens + REASONING_HEADROOM)
            p["reasoning"] = dict(MANDATORY_REASONING)
        else:
            p = super().payload(messages, images, max_tokens)
            p["reasoning"] = {"enabled": False}
        p["usage"] = {"include": True}
        return p

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[ImageFrame] = (),
        max_tokens: int = 900,
    ) -> AsyncIterator[str]:
        try:
            async for text in super().stream(messages, images=images, max_tokens=max_tokens):
                yield text
            return
        except ProviderError as exc:
            if self.reasoning_required or not reasoning_mandatory(exc):
                raise
        self.reasoning_required = True
        log.warning("openrouter: %s refused reasoning off; retrying with low effort", self.model)
        async for text in super().stream(messages, images=images, max_tokens=max_tokens):
            yield text
