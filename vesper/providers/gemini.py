"""Google Gemini direct SSE streaming provider (`streamGenerateContent?alt=sse`)."""

from __future__ import annotations

import logging
import re
from typing import Any, AsyncIterator, Mapping, Sequence

from ..redact import scrub
from ._http import sse_json
from .base import ImageFrame, Message, ProviderError, StreamTiming

log = logging.getLogger(__name__)
ERROR_TEXT_LIMIT = 400
THINKING_HEADROOM = 2048
MAX_OUTPUT_CAP = 32768
_GENERIC_INVALID_ARGUMENT = "request contains an invalid argument"


def default_thinking(model: str) -> dict[str, Any] | None:
    """Lowest-latency thinking config for control loops."""
    m = re.search(r"gemini-(\d+)(?:\.(\d+))?", model)
    major = int(m.group(1)) if m else 2
    minor = int(m.group(2)) if m and m.group(2) is not None else 0
    if major >= 4:
        if any(tag in model for tag in ("live", "image", "tts", "embedding", "decision")):
            return None
        return {"thinkingLevel": "low"}
    if "flash" not in model:
        return None
    if major < 3:
        return {"thinkingBudget": 0}
    if major == 3 and minor >= 8:
        return {"thinkingLevel": "low"}
    return {"thinkingLevel": "minimal"}


def is_thinking_rejection(exc: Exception) -> bool:
    text = str(exc)
    if "HTTP 400" not in text:
        return False
    lower = re.sub(r"\s*\([^()]*\)\s*$", "", text.lower().rstrip())
    return "think" in lower or lower.rstrip().rstrip(".").endswith(_GENERIC_INVALID_ARGUMENT)


def output_budget(max_tokens: int, thinking: dict[str, Any] | None) -> int:
    if thinking and (thinking.get("thinkingBudget") == 0 or thinking.get("thinkingLevel") == "minimal"):
        return max_tokens
    return max(max_tokens, min(max_tokens + THINKING_HEADROOM, MAX_OUTPUT_CAP))


def build_payload(messages: list[Message], images: Sequence[ImageFrame], max_tokens: int,
                  thinking: dict[str, Any] | None) -> dict[str, Any]:
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    contents: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "system":
            continue
        role = "model" if m.role == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": m.content}]})
    if images:
        if not contents or contents[-1]["role"] != "user":
            contents.append({"role": "user", "parts": []})
        parts = [{"inline_data": {"mime_type": f.mime, "data": f.b64()}} for f in images]
        contents[-1]["parts"] = parts + contents[-1]["parts"]
    gen: dict[str, Any] = {"maxOutputTokens": output_budget(max_tokens, thinking), "temperature": 0.2}
    if thinking:
        gen["thinkingConfig"] = dict(thinking)
    payload: dict[str, Any] = {"contents": contents, "generationConfig": gen}
    if system:
        payload["system_instruction"] = {"parts": [{"text": system}]}
    return payload


def stream_error_text(err: Any, secrets: tuple[str, ...] = ()) -> str:
    if not isinstance(err, Mapping):
        return scrub(str(err), secrets)[:ERROR_TEXT_LIMIT]
    status = str(err.get("status") or err.get("code") or "unknown")
    message = str(err.get("message") or "").strip()
    text = f"{status}: {message}" if message and status not in message else (message or status)
    return scrub(text, secrets)[:ERROR_TEXT_LIMIT]


class GeminiProvider:
    coordinate_space = "norm1000"

    def __init__(self, model: str, api_key: str | None, base_url: str) -> None:
        self.model = model
        self.name = f"gemini:{model}"
        self._key = api_key or ""
        self.base_url = base_url.rstrip("/")
        self.timing = StreamTiming()
        self._thinking = default_thinking(model)
        self._thinking_disabled = False

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[ImageFrame] = (),
        max_tokens: int = 900,
    ) -> AsyncIterator[str]:
        if not self._key:
            raise ProviderError("no Gemini API key (set GEMINI_API_KEY or configure it in Brain settings)")
        self.timing = StreamTiming()
        thinking = None if self._thinking_disabled else self._thinking
        try:
            async for piece in self._stream_once(messages, images, max_tokens, thinking):
                yield piece
            return
        except ProviderError as exc:
            if thinking is None or not is_thinking_rejection(exc):
                raise
        self._thinking_disabled = True
        log.warning("gemini: %s rejected thinkingConfig; retrying without it", self.model)
        async for piece in self._stream_once(messages, images, max_tokens, None):
            yield piece

    async def _stream_once(
        self,
        messages: list[Message],
        images: Sequence[ImageFrame],
        max_tokens: int,
        thinking: dict[str, Any] | None,
    ) -> AsyncIterator[str]:
        url = f"{self.base_url}/models/{self.model}:streamGenerateContent?alt=sse"
        headers = {"x-goog-api-key": self._key, "content-type": "application/json"}
        payload = build_payload(messages, images, max_tokens, thinking)
        secrets = (self._key,)
        async for ev in sse_json(
            url,
            headers=headers,
            payload=payload,
            timing=self.timing,
            base_url=self.base_url,
            model_spec=self.name,
            finished=lambda e: any(c.get("finishReason") for c in e.get("candidates") or ()),
            secrets=secrets,
        ):
            if "error" in ev:
                raise ProviderError(f"Gemini error: {stream_error_text(ev['error'], secrets)}", secrets=secrets)
            if why := (ev.get("promptFeedback") or {}).get("blockReason"):  # there will be no reply
                raise ProviderError(f"Gemini error: the request was blocked ({why})", secrets=secrets)
            usage = ev.get("usageMetadata")
            if isinstance(usage, dict):
                self.timing.input_tokens = usage.get("promptTokenCount")
                self.timing.output_tokens = usage.get("candidatesTokenCount")
            for cand in ev.get("candidates") or ():
                why = cand.get("finishReason")
                if why and why != "STOP":  # after any other reason the last line may be only half there
                    self.timing.truncated = True
                parts = (cand.get("content") or {}).get("parts") or ()
                for part in parts:
                    if part.get("thought"):
                        continue
                    text = part.get("text")
                    if isinstance(text, str) and text:
                        self.timing.mark_token()
                        yield text
