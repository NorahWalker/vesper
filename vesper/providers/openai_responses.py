"""Stream text commands from the OpenAI Responses SSE endpoint."""

from __future__ import annotations

import json
from typing import AsyncIterator, Sequence

import httpx

from ._http import ENDED_EARLY, client, network_errors, safe_error_text
from .base import ImageFrame, Message, ProviderError, StreamTiming, parse_retry_after


def image_part(frame: ImageFrame) -> dict[str, str]:
    return {"type": "input_image", "image_url": f"data:{frame.mime};base64,{frame.b64()}"}


def inputs(messages: list[Message], images: Sequence[ImageFrame]) -> list[dict]:
    items: list[dict] = [{"role": m.role, "content": m.content} for m in messages]
    if images:
        if not items or items[-1]["role"] != "user":
            items.append({"role": "user", "content": ""})
        text = items[-1]["content"]
        parts: list[dict] = [{"type": "input_text", "text": text}] if text else []
        items[-1]["content"] = parts + [image_part(f) for f in images]
    return items


class OpenAIResponses:
    supports_images = True
    coordinate_space = "pixels"

    def __init__(self, model: str = "gpt-6-luna", *, api_key: str = "", base_url: str = "https://api.openai.com/v1") -> None:
        self.model = model
        self.name = f"openai:{model}"
        self._key = api_key
        self.base_url = base_url.rstrip("/")
        self.timing = StreamTiming()

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[ImageFrame] = (),
        max_tokens: int = 900,
    ) -> AsyncIterator[str]:
        self.timing = StreamTiming()
        if not self._key:
            raise ProviderError("no OpenAI API key (set OPENAI_API_KEY)")
        body = {
            "model": self.model,
            "input": inputs(messages, images),
            "stream": True,
            "store": False,
            "max_output_tokens": max_tokens,
        }
        secrets = (self._key,)
        c = client(self.base_url)
        host = httpx.URL(self.base_url).host or "api.openai.com"
        async with network_errors(secrets), c.stream(
            "POST",
            f"{self.base_url}/responses",
            headers={"Authorization": f"Bearer {self._key}", "content-type": "application/json"},
            json=body,
        ) as resp:
            if not resp.is_success:
                reason = safe_error_text(await resp.aread(), limit=200, secrets=secrets)
                raise ProviderError(
                    f"HTTP {resp.status_code} from {host}" + (f": {reason}" if reason else ""),
                    status=resp.status_code,
                    retry_after=parse_retry_after(resp.headers.get("retry-after")),
                    secrets=secrets,
                )
            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data:
                    continue
                if data == "[DONE]":
                    self.timing.mark_done()
                    return
                try:
                    event = json.loads(data)
                except ValueError:
                    continue
                if not isinstance(event, dict):
                    continue
                kind = event.get("type")
                if kind == "response.output_text.delta":
                    delta = event.get("delta")
                    if isinstance(delta, str) and delta:
                        self.timing.mark_token()
                        yield delta
                elif kind == "response.completed":
                    done = event.get("response") or {}
                    usage = done.get("usage") or {}
                    if isinstance(usage, dict):
                        self.timing.input_tokens = usage.get("input_tokens")
                        self.timing.output_tokens = usage.get("output_tokens")
                    if done.get("status") == "incomplete":  # some gateways put the token limit this way
                        self.timing.truncated = True
                    self.timing.mark_done()
                    return
                elif kind in ("error", "response.failed", "response.incomplete", "response.refusal.done"):
                    err = event.get("error") or (event.get("response") or {}).get("error") or {}
                    msg = err.get("message") if isinstance(err, dict) else str(err or kind)
                    raise ProviderError(f"OpenAI Responses error ({kind}): {msg}", secrets=secrets)
            raise httpx.RemoteProtocolError(ENDED_EARLY)
