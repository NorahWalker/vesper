"""Scrub API keys and secrets from error messages and logs."""

from __future__ import annotations

import os
import re
from typing import Iterable

MARK = "[redacted]"
MAX_SCAN = 64 * 1024
_MIN_SECRET_LEN = 8
_SECRET_SUFFIXES = ("_API_KEY", "_KEY", "_TOKEN", "_SECRET")

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=\-]{6,}", re.I), r"\1 " + MARK),
    (re.compile(r"([?&;](?:key|api[_-]?key|apikey|access[_-]?token|token|secret|sig|signature)=)[^&\s\"'<>]+", re.I), r"\1" + MARK),
    (re.compile(r"((?:x-goog-api-key|x-api-key|api[_-]?key|access[_-]?token|authorization)\"?\s*[:=]\s*\"?)"
                r"(?!Bearer\b|Basic\b)[^\s\"',;&}]{6,}", re.I), r"\1" + MARK),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"), MARK),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}"), MARK),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"), MARK),
)


def scrub(text: str, secrets: Iterable[str] = ()) -> str:
    """Replace configured secret values and common token patterns with [redacted]."""
    if not text:
        return text
    out = text[:MAX_SCAN]
    env_secrets = [
        v for k, v in os.environ.items()
        if any(k.upper().endswith(s) for s in _SECRET_SUFFIXES) and len(v) >= _MIN_SECRET_LEN
    ]
    all_secrets = sorted({s for s in (*secrets, *env_secrets) if s and len(s) >= _MIN_SECRET_LEN}, key=len, reverse=True)
    for secret in all_secrets:
        out = out.replace(secret, MARK)
    for rx, repl in _PATTERNS:
        out = rx.sub(repl, out)
    return out
