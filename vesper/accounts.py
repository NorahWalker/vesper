"""Detect signed-in local agent CLIs on Windows without reading their credentials.

Ported from Freefall `src/freefall/accounts.py`:
- Codex (`codex login status`) -> usable directly via `chatgpt:default` (no API key).
- Claude (`claude auth status`) -> reports status; recommends Anthropic API key.
- Antigravity (`agy login --status`) -> reports status; recommends Gemini API key
  (matching original Freefall: no Antigravity ACP routing).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

TIMEOUT = 5.0
LIMIT = 64 * 1024
NO_WINDOW = 0x08000000

SIGNED_IN = "signed-in"
API_KEY_ONLY = "api-key-only"
SIGNED_OUT = "signed-out"
UNKNOWN = "unknown"
TIMED_OUT = "timed-out"
MISSING = "missing"


def _classify_codex(code: int, text: str) -> str:
    t = text.lower()
    if code != 0 or "not logged in" in t:
        return SIGNED_OUT
    if "chatgpt" in t:
        return SIGNED_IN
    if "api key" in t:
        return API_KEY_ONLY
    return UNKNOWN


def _classify_claude(code: int, text: str) -> str:
    if code != 0:
        return SIGNED_OUT
    start, end = text.find("{"), text.rfind("}")
    try:
        data = json.loads(text[start:end + 1]) if start >= 0 < end else None
    except ValueError:
        return UNKNOWN
    logged_in = data.get("loggedIn") if isinstance(data, dict) else None
    if not isinstance(logged_in, bool):
        return UNKNOWN
    return SIGNED_IN if logged_in else SIGNED_OUT


def _classify_exit(code: int, _text: str) -> str:
    return SIGNED_IN if code == 0 else SIGNED_OUT


@dataclass(frozen=True)
class AgentCLI:
    id: str
    binary: str
    args: tuple[str, ...]
    account: str
    route: str
    classify: Callable[[int, str], str]


CLIS = (
    AgentCLI("codex", "codex", ("login", "status"), "ChatGPT", "provider chatgpt:default (no API key)", _classify_codex),
    AgentCLI("claude", "claude", ("auth", "status"), "Claude", "an Anthropic API key", _classify_claude),
    AgentCLI("antigravity", "agy", ("login", "--status"), "Antigravity", "a Gemini API key", _classify_exit),
)


def _find_cli(binary: str, env: dict[str, str] | None = None) -> str | None:
    if binary == "codex":
        from .providers.chatgpt import find_codex
        return find_codex(env=env)
    return shutil.which(binary, path=(env or os.environ).get("PATH"))


def _clean_env(env: dict[str, str]) -> dict[str, str]:
    drop = {"OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY", "DEEPSEEK_API_KEY"}
    return {k: v for k, v in env.items() if k.upper() not in drop}


def check(cli: AgentCLI, env: dict[str, str] | None = None, timeout: float = TIMEOUT) -> str:
    raw_env = dict(os.environ if env is None else env)
    exe = _find_cli(cli.binary, raw_env)
    if not exe:
        return MISSING
    try:
        p = subprocess.Popen(
            [exe, *cli.args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=_clean_env(raw_env),
            cwd=str(Path.home()),
            creationflags=NO_WINDOW,
        )
    except OSError:
        return MISSING
    try:
        out, _ = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        return TIMED_OUT
    return cli.classify(p.returncode, out[:LIMIT].decode("utf-8", "replace"))


def detect(clis: tuple[AgentCLI, ...] = CLIS, env: dict[str, str] | None = None, timeout: float = TIMEOUT) -> dict[str, str]:
    out: dict[str, str] = {}
    threads = [
        threading.Thread(target=lambda c=c: out.__setitem__(c.id, check(c, env, timeout)), daemon=True)
        for c in clis
    ]
    for t in threads:
        t.start()
    end = time.monotonic() + timeout + 2.0
    for t in threads:
        t.join(max(0.0, end - time.monotonic()))
    return {c.id: out.get(c.id, TIMED_OUT) for c in clis}
