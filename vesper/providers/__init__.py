"""Authentic Freefall provider registry (`vendor:model` -> Provider instance)."""

from __future__ import annotations

import os

from .anthropic import AnthropicProvider
from .base import Provider
from .chatgpt import ChatGPTProvider
from .deepseek import DeepSeekProvider
from .fake import FakeProvider
from .gemini import GeminiProvider
from .openai_compatible import OpenAICompatibleProvider, OpenRouterProvider
from .openai_responses import OpenAIResponses
from .vercel import VercelProvider

VENDORS: dict[str, str] = {
    "openai": "openai_responses",
    "openai-responses": "openai_responses",
    "chatgpt": "chatgpt",
    "codex": "chatgpt",
    "anthropic": "anthropic",
    "claude": "anthropic",
    "gemini": "gemini",
    "google": "gemini",
    "openrouter": "openrouter",
    "deepseek": "deepseek",
    "vercel": "vercel",
    "openai-compatible": "openai_compatible",
    "ollama": "openai_compatible",
    "lmstudio": "openai_compatible",
    "vllm": "openai_compatible",
    "fake": "fake",
}

PROVIDERS = ("auto", *dict.fromkeys(VENDORS))

DEFAULT_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "openai-responses": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "claude": "https://api.anthropic.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "google": "https://generativelanguage.googleapis.com/v1beta",
    "openrouter": "https://openrouter.ai/api/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "vercel": "https://ai-gateway.vercel.sh/v1",
    "ollama": "http://127.0.0.1:11434/v1",
    "lmstudio": "http://127.0.0.1:1234/v1",
    "vllm": "http://127.0.0.1:8000/v1",
    "openai-compatible": "http://127.0.0.1:8000/v1",
}

DEFAULT_KEY_ENVS: dict[str, tuple[str, ...]] = {
    "openai": ("OPENAI_API_KEY",),
    "openai-responses": ("OPENAI_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY"),
    "claude": ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY"),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "google": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "openrouter": ("OPENROUTER_API_KEY",),
    "deepseek": ("DEEPSEEK_API_KEY",),
    "vercel": ("AI_GATEWAY_API_KEY",),
    "openai-compatible": ("OPENAI_COMPATIBLE_API_KEY",),
    "ollama": ("OLLAMA_API_KEY",),
}

# Keep single-key display label for UI hints
ENV_KEYS = {k: v[0] for k, v in DEFAULT_KEY_ENVS.items()}

DEFAULT_MODELS = {
    "openrouter": "anthropic/claude-haiku-5.5",
    "openai": "gpt-6-luna",
    "openai-responses": "gpt-6-luna",
    "chatgpt": "default",
    "codex": "default",
    "anthropic": "claude-haiku-5-5",
    "claude": "claude-haiku-5-5",
    "gemini": "gemini-2.5-flash",
    "google": "gemini-2.5-flash",
    "deepseek": "deepseek-flash",
    "vercel": "google/gemini-2.5-flash",
    "ollama": "qwen3-vl:4b-instruct",
    "lmstudio": "qwen3-vl:4b-instruct",
    "vllm": "qwen3-vl:4b-instruct",
    "openai-compatible": "qwen3-vl:4b-instruct",
    "fake": "demo",
}


def resolve_api_key(vendor: str, configured_key: str = "") -> str:
    if configured_key.strip():
        return configured_key.strip()
    for env in DEFAULT_KEY_ENVS.get(vendor, ()):
        val = os.environ.get(env, "").strip()
        if val:
            return val
    return ""


def split_spec(spec: str) -> tuple[str, str]:
    s = (spec or "").strip()
    if ":" in s:
        v, m = s.split(":", 1)
        return v.strip().lower(), m.strip()
    return s.lower(), ""


def parse_spec(provider: str, model: str = "") -> tuple[str, str]:
    """Resolve `(provider, model)` allowing inline `vendor:model` overrides."""
    m = (model or "").strip()
    if ":" in m:
        prefix, rest = split_spec(m)
        if prefix in VENDORS:
            return prefix, rest or DEFAULT_MODELS.get(prefix, "")
    p = (provider or "auto").strip().lower()
    if ":" in p:
        prefix, rest = split_spec(p)
        if prefix in VENDORS:
            return prefix, m or rest or DEFAULT_MODELS.get(prefix, "")
    return p, m or DEFAULT_MODELS.get(p, "")


def get_provider(spec_or_provider: str, model: str = "", api_key: str = "", base_url: str = "") -> Provider:
    prov, mod = parse_spec(spec_or_provider, model)
    if prov not in VENDORS:
        raise ValueError(f"unknown provider vendor {prov!r}; known: {', '.join(sorted(VENDORS))}")
    key = resolve_api_key(prov, api_key)
    url = (base_url or "").strip() or DEFAULT_BASE_URLS.get(prov, "")
    if prov in ("openai", "openai-responses"):
        return OpenAIResponses(mod, api_key=key, base_url=url)
    if prov in ("chatgpt", "codex"):
        return ChatGPTProvider(mod)
    if prov in ("gemini", "google"):
        return GeminiProvider(mod, key, url)
    if prov in ("anthropic", "claude"):
        return AnthropicProvider(mod, key, url)
    if prov == "openrouter":
        return OpenRouterProvider(mod, key, url)
    if prov == "deepseek":
        return DeepSeekProvider(mod, key, url)
    if prov == "vercel":
        return VercelProvider(mod, key, url)
    if prov in ("ollama", "lmstudio", "vllm", "openai-compatible"):
        return OpenAICompatibleProvider(mod, key or prov, url, vendor=prov, require_key=(prov == "openai-compatible" and bool(key)))
    if prov == "fake":
        return FakeProvider(mod or "demo")
    raise ValueError(f"unknown provider: {prov!r}")


# Backwards-friendly alias
create = get_provider
