"""Shared httpx pooling, TLS pre-warming, and zero-buffer SSE streaming."""

from __future__ import annotations

import asyncio
import ipaddress
import json
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Callable

import httpx

from ..redact import scrub
from .base import ProviderError, StreamTiming, parse_retry_after

DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=30.0, pool=10.0)
LOCAL_TIMEOUT = httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=10.0)
KEEPALIVE_S = 120.0
LIMITS = httpx.Limits(keepalive_expiry=KEEPALIVE_S)
WARM_TIMEOUT = httpx.Timeout(5.0)
USER_AGENT = "vesper/freefall-win"
ENDED_EARLY = "the reply ended early"

_clients: dict[str, tuple[asyncio.AbstractEventLoop, httpx.AsyncClient]] = {}


def is_loopback(host: str | None) -> bool:
    if not host:
        return False
    h = host.strip("[]").lower()
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def timeout_for(url: str) -> httpx.Timeout:
    try:
        host = httpx.URL(url).host
    except Exception:  # noqa: BLE001
        return DEFAULT_TIMEOUT
    return LOCAL_TIMEOUT if is_loopback(host) else DEFAULT_TIMEOUT


def _origin(url: str) -> str:
    t = httpx.URL(url)
    return f"{t.scheme}://{t.netloc.decode('ascii')}"


def client(base_url: str = "") -> httpx.AsyncClient:
    """Pooled AsyncClient per (base_url, event_loop) with 120s keepalive."""
    loop = asyncio.get_running_loop()
    entry = _clients.get(base_url)
    if entry is None or entry[0] is not loop or entry[1].is_closed:
        host = httpx.URL(base_url).host if base_url else None
        c = httpx.AsyncClient(
            timeout=timeout_for(base_url),
            headers={"user-agent": USER_AGENT},
            trust_env=not is_loopback(host),
            limits=LIMITS,
        )
        _clients[base_url] = (loop, c)
    else:
        c = entry[1]
    return c


async def warm(base_url: str) -> bool:
    """Pre-warm DNS/TCP/TLS with an anonymous HEAD / before the user speaks."""
    if not base_url:
        return False
    try:
        target = httpx.URL(base_url)
        if target.scheme != "https" or not target.host or is_loopback(target.host):
            return False
        resp = await client(base_url).head(_origin(base_url) + "/", timeout=WARM_TIMEOUT)
        await resp.aclose()
        return True
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001
        return False


async def aclose_all() -> None:
    loop = asyncio.get_running_loop()
    for key in [k for k, (owner, _) in _clients.items() if owner is loop]:
        await _clients.pop(key)[1].aclose()


def safe_error_text(body: bytes, limit: int = 400, secrets: tuple[str, ...] = ()) -> str:
    text = body.decode("utf-8", "replace")
    try:
        data = json.loads(text)
        err = data.get("error", data) if isinstance(data, dict) else data
        if isinstance(err, list) and err and isinstance(err[0], dict):
            err = err[0].get("error", err[0])
        if isinstance(err, dict):
            msg = str(err.get("message") or err.get("type") or err.get("status") or err)
            code = err.get("code") or err.get("status")
            text = f"{code}: {msg}" if code and str(code) not in msg else msg
    except ValueError:
        pass
    return scrub(text, secrets)[:limit]


@asynccontextmanager
async def network_errors(secrets: tuple[str, ...] = (), whole: Callable[[], bool] = lambda: False) -> AsyncIterator[None]:
    """A connection that fails is a ProviderError like every other failure, so that it is tried again and told in plain words.
    Once the reply is `whole`, nothing is missing."""
    try:
        yield
    except httpx.HTTPError as e:
        if whole():
            return
        raise ProviderError(f"network error: {type(e).__name__}: {e}", secrets=secrets) from e


async def sse_json(
    url: str,
    *,
    headers: dict[str, str],
    payload: dict[str, Any],
    timing: StreamTiming,
    base_url: str,
    model_spec: str,
    last: Callable[[dict[str, Any]], bool] | None = None,
    finished: Callable[[dict[str, Any]], bool] | None = None,
    secrets: tuple[str, ...] = (),
) -> AsyncIterator[dict[str, Any]]:
    """POST JSON and yield parsed SSE data events immediately as lines arrive.

    `last`: nothing is read after this event. `finished`: the reply is whole with this event, though more may follow.
    A body that ends without one of these or [DONE] was cut off on its way, however properly the connection was closed.
    """
    whole = False
    async with network_errors(secrets, lambda: whole), client(base_url).stream("POST", url, headers=headers, json=payload) as resp:
        if resp.status_code >= 400:
            body = await resp.aread()
            ra = parse_retry_after(resp.headers.get("retry-after"))
            raise ProviderError(
                f"HTTP {resp.status_code} from {model_spec}: {safe_error_text(body, secrets=secrets)}",
                status=resp.status_code,
                retry_after=ra,
                secrets=secrets,
            )
        async for line in resp.aiter_lines():
            if not line or line.startswith(":"):
                continue
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if not raw:
                continue
            if raw == "[DONE]":
                timing.mark_done()
                return
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if isinstance(ev, dict):
                whole = whole or bool(finished and finished(ev))
                yield ev
                if last and last(ev):
                    timing.mark_done()
                    return
        if not whole:
            raise httpx.RemoteProtocolError(ENDED_EARLY)
    timing.mark_done()
