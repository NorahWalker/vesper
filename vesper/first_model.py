"""Automatic default Freefall model selection (ported from `freefall/first_model.py`)."""

from __future__ import annotations

import json
import urllib.request
from typing import Callable

CHATGPT_SPEC = "chatgpt:default"
DEMO_SPEC = "fake:demo"
LOCAL_DEFAULT = "qwen3-vl:4b-instruct"

STATIC_DEFAULTS = (
    ("openrouter", "anthropic/claude-haiku-5.5"),
    ("openai", "gpt-6-luna"),
    ("anthropic", "claude-haiku-5-5"),
    ("gemini", "gemini-2.5-flash"),
    ("deepseek", "deepseek-flash"),
    ("vercel", "google/gemini-2.5-flash"),
)

VISION_HINTS = (
    "qwen3-vl", "qwen2.5vl", "qwen3.5", "holo", "llava", "llama3.2-vision",
    "minicpm-v", "moondream", "gemma3", "granite3.2-vision", "mistral-small3", "-vl", "vision",
)


def default_model(vendor: str) -> str | None:
    return dict(STATIC_DEFAULTS).get(vendor)


def vision_model(pulled: list[str]) -> str | None:
    names = [n.strip() for n in pulled if n and n.strip()]
    if LOCAL_DEFAULT in names:
        return LOCAL_DEFAULT
    for name in names:
        if any(h in name.lower() for h in VISION_HINTS):
            return name
    return None


def ollama_vision_models(base_url: str = "http://127.0.0.1:11434") -> list[str]:
    """Quick local Ollama probe (returns pulled model names, or [] if unreachable)."""
    url = base_url.rstrip("/")
    if url.endswith("/v1"):
        url = url[:-3]
    try:
        with urllib.request.urlopen(f"{url}/api/tags", timeout=0.8) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        return [str(m.get("name", "")) for m in data.get("models") or [] if isinstance(m, dict) and m.get("name")]
    except Exception:  # noqa: BLE001
        return []


def pick(
    has_key: Callable[[str], bool],
    chatgpt_signed_in: Callable[[], bool],
    ollama_models: Callable[[], list[str]],
) -> str:
    """Pick the best available Freefall provider spec on this PC."""
    for vendor in ("openai", "openrouter"):
        if has_key(vendor):
            return f"{vendor}:{default_model(vendor)}"
    if chatgpt_signed_in():
        return CHATGPT_SPEC
    for vendor in ("anthropic", "deepseek", "gemini", "vercel"):
        if has_key(vendor):
            return f"{vendor}:{default_model(vendor)}"
    if vision := vision_model(ollama_models()):
        return f"ollama:{vision}"
    return DEMO_SPEC
