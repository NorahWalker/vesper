"""Provider contract shared by every direct model adapter."""

from __future__ import annotations

import base64
import re
import time
from dataclasses import dataclass, field
from typing import AsyncIterator, Protocol, Sequence, runtime_checkable

from ..redact import scrub

COORDINATE_SPACES = ("pixels", "norm1000")
BLIP_STATUS = frozenset({429, 500, 502, 503, 504})
BLIP_WAIT_S = 1.0
BLIP_MAX_WAIT_S = 5.0
_HTTP_STATUS = re.compile(r"\bHTTP (\d{3})\b")


@dataclass(frozen=True)
class Message:
    role: str  # "system" | "user" | "assistant"
    content: str


@dataclass(frozen=True)
class ImageFrame:
    data: bytes
    mime: str = "image/jpeg"

    def b64(self) -> str:
        return base64.b64encode(self.data).decode("ascii")


class Delta(str):
    """Text delta carrying its byte/char offset and attempt number."""

    offset: int
    attempt: int

    def __new__(cls, text: str, offset: int, attempt: int = 0) -> "Delta":
        d = super().__new__(cls, text)
        d.offset = offset
        d.attempt = attempt
        return d


@dataclass
class StreamTiming:
    started: float = field(default_factory=time.perf_counter)
    first_token: float | None = None
    done: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    truncated: bool = False

    def mark_token(self) -> None:
        if self.first_token is None:
            self.first_token = time.perf_counter()

    def mark_done(self) -> None:
        self.done = time.perf_counter()


class ProviderError(RuntimeError):
    def __init__(self, *args: object, status: int | None = None, retry_after: float | None = None,
                 secrets: Sequence[str] = ()) -> None:
        super().__init__(*(scrub(a, secrets) if isinstance(a, str) else a for a in args))
        self.status = status
        self.retry_after = retry_after


@runtime_checkable
class Provider(Protocol):
    name: str
    base_url: str
    coordinate_space: str
    timing: StreamTiming

    def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[ImageFrame] = (),
        max_tokens: int = 900,
    ) -> AsyncIterator[str]: ...


def parse_retry_after(value: str | None) -> float | None:
    try:
        s = float((value or "").strip())
    except ValueError:
        return None
    return s if s >= 0 else None


def model_space(model: str) -> str:
    """Coordinate convention by model family (Gemini / Qwen3-VL / Holo3 -> norm1000)."""
    m = model.lower().rsplit("/", 1)[-1]
    if "gemini" in m or re.match(r"(?:qwen3-vl|qwen3\.5|holo-?3(?:\.\d+)?)(?:$|[:-])", m):
        return "norm1000"
    return "pixels"


def blip_delay(exc: BaseException) -> float | None:
    """Seconds to wait before one retry on transient provider/network blips, else None."""
    import httpx

    status = getattr(exc, "status", None) if isinstance(exc, ProviderError) else None
    if status is None and (m := _HTTP_STATUS.search(str(exc))):
        status = int(m.group(1))
    retry_after = getattr(exc, "retry_after", None) if isinstance(exc, ProviderError) else None
    if status in BLIP_STATUS:
        if retry_after is not None:
            return min(retry_after, BLIP_MAX_WAIT_S)
        return BLIP_WAIT_S
    cause = exc.__cause__ if isinstance(exc, ProviderError) else exc
    if isinstance(cause, (httpx.TimeoutException, httpx.ConnectError, httpx.ReadError, httpx.RemoteProtocolError)):
        return BLIP_WAIT_S
    return None
