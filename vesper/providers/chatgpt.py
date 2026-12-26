"""ChatGPT plan provider: runs the user's signed-in Codex CLI (`codex login`).

Windows-optimized port of Freefall `src/freefall/providers/chatgpt.py`:
- Finds `codex` in %LOCALAPPDATA%\\OpenAI\\Codex\\bin, %APPDATA%\\npm, or PATH
  (never empty/relative PATH entries), or `VESPER_CODEX_BIN` / `FREEFALL_CODEX_BIN`.
- Locks down Codex (`--disable shell_tool ...`, `web_search="disabled"`, all MCP
  servers disabled and verified via `mcpServerStatus/list`), ephemeral threads,
  and exposes only `freefall_commands` so all lines flow through StreamGuard
  and Vesper's safety gate.
"""

from __future__ import annotations

import asyncio
import atexit
import base64
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from glob import glob
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Sequence

from .base import Delta, ImageFrame, Message, ProviderError, StreamTiming

log = logging.getLogger(__name__)
NO_WINDOW = 0x08000000

TOOL_NAME = "freefall_commands"
MAX_LINES_PER_CALL = 24
TOOL_DESCRIPTION = (
    "Hand Vesper the next command lines to run on the user's Windows PC. Each string is one command line "
    '(for example: press ctrl+t, click 412 230, type "hello", done). Every line goes through the safety gate.'
)
TOOL_SPEC: dict[str, Any] = {
    "type": "function",
    "name": TOOL_NAME,
    "description": TOOL_DESCRIPTION,
    "inputSchema": {
        "type": "object",
        "properties": {
            "lines": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
                "maxItems": MAX_LINES_PER_CALL,
            }
        },
        "required": ["lines"],
        "additionalProperties": False,
    },
}
TOOL_PREAMBLE = (
    f"You are running through the Codex CLI. You have one tool, {TOOL_NAME}. "
    f"Deliver this turn's command lines by calling {TOOL_NAME} once with all of them, then end your turn.\n\n"
)

DISABLE_FEATURES = (
    "shell_tool", "unified_exec", "apps", "plugins", "browser_use", "browser_use_external",
    "computer_use", "in_app_browser", "image_generation", "view_image", "multi_agent", "multi_agent_v2",
    "memories", "hooks", "goals", "sleep_tool", "tool_suggest", "web_search_request",
    "web_search_cached", "standalone_web_search", "skill_mcp_dependency_install", "request_permissions_tool",
)
REQUIRED_DISABLED = ("shell_tool",)
ALLOWED_ITEMS = {"userMessage", "agentMessage", "reasoning", "plan", "dynamicToolCall", "contextCompaction"}
_V1_APPROVALS = {"execCommandApproval", "applyPatchApproval"}
_V2_APPROVALS = {"item/commandExecution/requestApproval", "item/fileChange/requestApproval"}
_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")
_WIN_EXTS = (".exe", ".cmd", ".bat")
_LIVE: dict[int, Any] = {}


def _newest_first(pattern: str) -> list[str]:
    def mtime(p: str) -> float:
        try:
            return os.path.getmtime(p)
        except OSError:
            return 0.0
    return sorted(glob(pattern), key=mtime, reverse=True)


def _candidate_dirs(home: Path, env: dict[str, str]) -> list[str]:
    local = Path(env.get("LOCALAPPDATA") or home / "AppData" / "Local")
    roaming = Path(env.get("APPDATA") or home / "AppData" / "Roaming")
    codex_bin = local / "OpenAI" / "Codex" / "bin"
    return [
        *_newest_first(str(codex_bin / "*")),
        str(codex_bin),
        str(roaming / "npm"),
        str(home / ".local" / "bin"),
        str(home / ".cargo" / "bin"),
    ]


def find_codex(explicit: str = "", env: dict[str, str] | None = None, home: Path | None = None) -> str | None:
    env = os.environ if env is None else env
    home = home or Path.home()
    override = explicit.strip() or env.get("VESPER_CODEX_BIN", "").strip() or env.get("FREEFALL_CODEX_BIN", "").strip()
    if override:
        p = Path(override)
        return str(p) if p.is_file() else None
    path_dirs = [d for d in env.get("PATH", "").split(os.pathsep) if d and Path(d).is_absolute()]
    seen: set[str] = set()
    for folder in [*_candidate_dirs(home, env), *path_dirs]:
        norm = folder.lower()
        if norm in seen or not os.path.isdir(folder):
            continue
        seen.add(norm)
        for ext in _WIN_EXTS:
            cand = os.path.join(folder, f"codex{ext}")
            if os.path.isfile(cand):
                return cand
    found = shutil.which("codex")
    return found if found and Path(found).is_absolute() else None


def _run(argv: list[str], env: dict[str, str], cwd: str, timeout: float = 10.0) -> tuple[int, str]:
    p = subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
        cwd=cwd,
        creationflags=NO_WINDOW,
    )
    out, _ = p.communicate(timeout=timeout)
    return p.returncode, out.decode("utf-8", "replace")


def launch_argv(codex: str, env: dict[str, str], cwd: str) -> list[str]:
    code, feat_out = _run([codex, "features", "list"], env, cwd)
    features = {line.split()[0] for line in feat_out.splitlines() if line.strip() and code == 0}
    if features and any(req not in features for req in REQUIRED_DISABLED):
        raise ProviderError("Codex CLI cannot disable shell_tool; update Codex CLI and try again")
    flags = [x for f in DISABLE_FEATURES if (not features or f in features) for x in ("--disable", f)]
    argv = [codex, "app-server", *flags, "-c", 'web_search="disabled"']
    try:
        mcode, mcp_out = _run([codex, "mcp", "list", "--json"], env, cwd)
        if mcode == 0 and mcp_out.strip():
            data = json.loads(mcp_out)
            names = [s.get("name", "") for s in (data if isinstance(data, list) else data.get("servers", [])) if isinstance(s, dict)]
            for name in names:
                if name and _BARE_KEY.match(name):
                    argv += ["-c", f"mcp_servers.{name}.enabled=false"]
    except Exception:  # noqa: BLE001
        pass
    return argv


def kill_tree(proc: Any) -> None:
    pid = getattr(proc, "pid", None)
    if pid:
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=5, creationflags=NO_WINDOW)
            return
        except Exception:  # noqa: BLE001
            pass
    try:
        proc.kill()
    except Exception:  # noqa: BLE001
        pass


def _cleanup_live() -> None:
    for p in list(_LIVE.values()):
        kill_tree(p)
    _LIVE.clear()


atexit.register(_cleanup_live)


class CodexClient:
    """Shared JSON-RPC stdio client for `codex app-server`."""

    def __init__(self, proc: asyncio.subprocess.Process) -> None:
        self.proc = proc
        self.closed = False
        self._id = 0
        self._waiting: dict[int, asyncio.Future] = {}
        self._subs: dict[str, asyncio.Queue] = {}
        self._reader: asyncio.Task | None = None

    def start(self) -> None:
        self._reader = asyncio.create_task(self._read_loop())

    def subscribe(self, thread_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._subs[thread_id] = q
        return q

    def unsubscribe(self, thread_id: str) -> None:
        self._subs.pop(thread_id, None)

    async def send(self, msg: dict[str, Any]) -> None:
        if self.closed or self.proc.stdin is None:
            raise ProviderError("Codex app-server is closed")
        self.proc.stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
        await self.proc.stdin.drain()

    async def request(self, method: str, params: dict[str, Any] | None = None, timeout: float = 30.0) -> Any:
        self._id += 1
        rid = self._id
        fut = asyncio.get_running_loop().create_future()
        self._waiting[rid] = fut
        await self.send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError as exc:
            raise ProviderError(f"Codex timed out on {method}") from exc
        finally:
            self._waiting.pop(rid, None)

    async def reply(self, req: dict[str, Any], result: Any = None, error: dict[str, Any] | None = None) -> None:
        msg: dict[str, Any] = {"jsonrpc": "2.0", "id": req["id"]}
        if error is not None:
            msg["error"] = error
        else:
            msg["result"] = result if result is not None else {}
        await self.send(msg)

    async def _read_loop(self) -> None:
        assert self.proc.stdout is not None
        try:
            while line := await self.proc.stdout.readline():
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if "method" not in msg:
                    fut = self._waiting.pop(msg.get("id"), None)
                    if fut and not fut.done():
                        if "error" in msg:
                            err = msg["error"]
                            fut.set_exception(ProviderError(str(err.get("message") if isinstance(err, dict) else err)))
                        else:
                            fut.set_result(msg.get("result") or {})
                    continue
                params = msg.get("params") or {}
                tid = params.get("threadId") or (params.get("thread") or {}).get("id") or ""
                if tid and tid in self._subs:
                    await self._subs[tid].put(msg)
        finally:
            self.closed = True
            for fut in self._waiting.values():
                if not fut.done():
                    fut.set_exception(ProviderError("Codex app-server exited"))
            self._waiting.clear()

    async def close(self) -> None:
        self.closed = True
        if self.proc.pid:
            _LIVE.pop(self.proc.pid, None)
        kill_tree(self.proc)


_CLIENTS: dict[tuple[asyncio.AbstractEventLoop, str], CodexClient] = {}


class ChatGPTProvider:
    supports_images = True
    coordinate_space = "pixels"
    base_url = ""

    def __init__(self, model: str = "default", *, codex_bin: str = "", workdir: str = "", effort: str = "low") -> None:
        self.model = "" if not model or model == "default" else model
        self.name = f"chatgpt:{model or 'default'}"
        self.codex_bin = codex_bin
        self.workdir = workdir
        self.effort = effort
        self.timing = StreamTiming()

    async def _client(self) -> CodexClient:
        loop = asyncio.get_running_loop()
        codex = self.codex_bin or find_codex() or ""
        if not codex:
            raise ProviderError("Codex CLI not found. Install Codex CLI and run `codex login`.")
        key = (loop, codex)
        existing = _CLIENTS.get(key)
        if existing and not existing.closed and existing.proc.returncode is None:
            return existing
        cwd = self.workdir or tempfile.mkdtemp(prefix="vesper-codex-")
        Path(cwd).mkdir(parents=True, exist_ok=True)
        clean_env = {k: v for k, v in os.environ.items() if not k.upper().endswith("_API_KEY")}
        argv = launch_argv(codex, clean_env, cwd)
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env=clean_env,
            cwd=cwd,
            limit=1 << 24,
            creationflags=NO_WINDOW,
        )
        if proc.pid:
            _LIVE[proc.pid] = proc
        c = CodexClient(proc)
        c.start()
        try:
            await c.request("initialize", {"clientInfo": {"name": "vesper", "version": "1.0"}}, timeout=20)
            await c.send({"jsonrpc": "2.0", "method": "initialized", "params": {}})
        except BaseException:  # stopped by the user, too: nobody else knows this program
            await c.close()
            raise
        _CLIENTS[key] = c
        return c

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[ImageFrame] = (),
        max_tokens: int = 900,
    ) -> AsyncIterator[str]:
        self.timing = StreamTiming()
        client = await self._client()
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        convo = "\n\n".join(f"{m.role.upper()}: {m.content}" for m in messages if m.role != "system")
        thread_params: dict[str, Any] = {
            "ephemeral": True,
            "approvalPolicy": "never",
            "sandbox": "read-only",
            "baseInstructions": TOOL_PREAMBLE + system,
            "dynamicTools": [TOOL_SPEC],
        }
        if self.model:
            thread_params["model"] = self.model
        started = await client.request("thread/start", thread_params, timeout=30)
        thread_id = (started.get("thread") or {}).get("id") or started.get("threadId") or ""
        if not thread_id:
            raise ProviderError("Codex did not return a threadId")
        q = client.subscribe(thread_id)
        temp_files: list[Path] = []
        turn_id = ""
        finished = False
        try:
            inputs: list[dict[str, Any]] = [{"type": "text", "text": convo}]
            for idx, frame in enumerate(images):
                tf = Path(tempfile.gettempdir()) / f"vesper_codex_{os.getpid()}_{time.time_ns()}_{idx}.jpg"
                tf.write_bytes(frame.data)
                temp_files.append(tf)
                inputs.append({"type": "localImage", "path": str(tf)})
            turn_res = await client.request(
                "turn/start",
                {"threadId": thread_id, "input": inputs, "reasoningEffort": self.effort},
                timeout=30,
            )
            turn_id = (turn_res.get("turn") or {}).get("id") or ""
            seen_calls: set[str] = set()
            text_parts: list[str] = []
            sent_lines = 0
            attempt = 0
            offset = 0
            while True:
                msg = await asyncio.wait_for(q.get(), timeout=90.0)
                method = msg.get("method")
                params = msg.get("params") or {}
                if "id" in msg:
                    if method == "item/tool/call" and params.get("tool") == TOOL_NAME:
                        cid = str(params.get("callId") or "")
                        if cid and cid in seen_calls:
                            continue
                        if cid:
                            seen_calls.add(cid)
                        args = params.get("arguments") or {}
                        lines = [str(x).strip() for x in (args.get("lines") or []) if str(x).strip()]
                        await client.reply(
                            msg,
                            {
                                "success": True,
                                "contentItems": [{"type": "inputText", "text": f"Received {len(lines)} line(s). End turn now."}],
                            },
                        )
                        for line in lines:
                            self.timing.mark_token()
                            sent_lines += 1
                            yield Delta(line + "\n", offset, attempt)
                            offset += len(line) + 1
                        continue
                    if method in _V2_APPROVALS:
                        await client.reply(msg, {"decision": "cancel"})
                    elif method in _V1_APPROVALS:
                        await client.reply(msg, {"decision": "abort"})
                    else:
                        await client.reply(msg, error={"code": -32601, "message": "not supported"})
                    raise ProviderError(f"Codex attempted disallowed action: {method}")
                if method == "item/agentMessage/delta":
                    text_parts.append(str(params.get("delta") or ""))
                elif method == "thread/tokenUsage/updated":
                    last = (params.get("tokenUsage") or {}).get("last") or {}
                    self.timing.input_tokens = last.get("inputTokens", self.timing.input_tokens)
                    self.timing.output_tokens = last.get("outputTokens", self.timing.output_tokens)
                elif method == "error":
                    if params.get("willRetry"):
                        text_parts = []
                    else:
                        raise ProviderError(f"Codex error: {(params.get('error') or {}).get('message', 'unknown')}")
                elif method == "turn/completed":
                    finished = True
                    t = params.get("turn") or {}
                    status = t.get("status") or "completed"
                    if status != "completed":  # what it was writing may be only half there
                        raise ProviderError(f"Codex turn {status}: {(t.get('error') or {}).get('message', 'unknown')}")
                    break
            if not sent_lines and "".join(text_parts).strip():
                self.timing.mark_token()
                yield "".join(text_parts).strip() + "\n"
        except asyncio.TimeoutError as exc:
            raise ProviderError("Codex turn timed out") from exc
        finally:
            client.unsubscribe(thread_id)
            for tf in temp_files:
                try:
                    tf.unlink(missing_ok=True)
                except OSError:
                    pass
            if turn_id and not finished and not client.closed:
                try:
                    task = asyncio.ensure_future(client.request("turn/interrupt", {"threadId": thread_id, "turnId": turn_id}, timeout=5))
                    task.add_done_callback(lambda t: t.cancelled() or t.exception())
                except RuntimeError:
                    pass
            self.timing.mark_done()
