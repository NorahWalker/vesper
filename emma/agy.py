"""Talks to Google's Antigravity CLI over ACP, the protocol it offers to other programs.

The CLI is the unmodified official one, signed in as the user. It does its own
thinking loop; Emma gives it words and pictures, and only her own tools.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Callable

from .config import ROOT

log = logging.getLogger("emma.agy")
NO_WINDOW = 0x08000000


class AgyError(RuntimeError):
    pass


def exe() -> Path:
    for p in (ROOT / "agy" / "agy.exe", Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe"):
        if p.exists():
            return p
    raise AgyError("Antigravity CLI (agy.exe) not found in the agy folder")


class Agy:
    def __init__(self, cwd: Path, home: str) -> None:
        self.cwd, self.home = cwd, home
        self.proc: asyncio.subprocess.Process | None = None
        self._n = 0
        self._waiting: dict[int, asyncio.Future] = {}
        self.on_update: dict[str, Callable[[dict[str, Any]], None]] = {}  # by session id
        self._reader: asyncio.Task | None = None
        self.refused = False

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    async def start(self) -> None:
        self.cwd.mkdir(parents=True, exist_ok=True)
        self.proc = await asyncio.create_subprocess_exec(
            str(exe()), "acp", "--gemini-dir", self.home, "--include-default-customizations=false", "--disable-telemetry",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            cwd=str(self.cwd), limit=1 << 26, creationflags=NO_WINDOW)
        self._reader = asyncio.create_task(self._read(self.proc))
        got = await self.call("initialize", {"protocolVersion": 1, "clientCapabilities": {},
                                             "clientInfo": {"name": "emma", "version": "2.0"}}, 30)
        if not got.get("agentCapabilities", {}).get("promptCapabilities", {}).get("image"):
            raise AgyError("this Antigravity CLI cannot receive pictures")

    async def _read(self, proc) -> None:
        try:
            while line := await proc.stdout.readline():
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                if "method" not in m:
                    f = self._waiting.pop(m.get("id"), None)
                    if f and not f.done():
                        if "error" in m:
                            e = m["error"]
                            f.set_exception(AgyError(f"{e.get('message', '')} {json.dumps(e.get('data', ''))[:400]}".strip()))
                        else:
                            f.set_result(m.get("result") or {})
                elif "id" in m:
                    await self._asked(m)
                elif m["method"] == "session/update":
                    p = m.get("params", {})
                    fn = self.on_update.get(p.get("sessionId", ""))
                    if fn:
                        fn(p.get("update", {}))
        finally:
            for f in self._waiting.values():
                if not f.done():
                    f.set_exception(AgyError("the Antigravity process ended"))
            self._waiting.clear()

    async def _asked(self, m: dict[str, Any]) -> None:
        """The CLI asks before it uses a tool. Emma's own tools carry their own checks; every other tool is refused."""
        if m["method"] != "session/request_permission":
            return await self._write({"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": "not supported"}})
        p = m.get("params", {})
        mine = is_own_tool(p.get("toolCall", {})) or reads_own_picture(p.get("toolCall", {}), Path(self.home))
        self.refused = self.refused or not mine
        kinds = ("allow_always", "allow_once") if mine else ("reject_once", "reject_always")
        pick = next((o["optionId"] for k in kinds for o in p.get("options", []) if o.get("kind") == k), None)
        call = p.get("toolCall", {})
        log.info("permission %s: %s", "given" if mine and pick else "REFUSED", str(call.get("title"))[:120])
        if not mine:  # what kind of call it was, without what is in it
            args = call.get("rawInput") or call.get("args") or {}
            log.info("refused call: name %r, server %r, fields %s, arguments %s", call.get("name"), args.get("ServerName") if isinstance(args, dict) else None,
                     sorted(call), sorted(args) if isinstance(args, dict) else type(args).__name__)
        await self._write({"jsonrpc": "2.0", "id": m["id"], "result": {
            "outcome": {"outcome": "selected", "optionId": pick} if pick else {"outcome": "cancelled"}}})

    async def _write(self, msg: dict[str, Any]) -> None:
        if not self.alive:
            raise AgyError("the Antigravity process ended")
        self.proc.stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode())
        await self.proc.stdin.drain()

    async def call(self, method: str, params: dict[str, Any], timeout: float | None = 60) -> dict[str, Any]:
        self._n += 1
        n, f = self._n, asyncio.get_running_loop().create_future()
        self._waiting[n] = f
        await self._write({"jsonrpc": "2.0", "id": n, "method": method, "params": params})
        try:
            return await asyncio.wait_for(f, timeout)
        except asyncio.TimeoutError:
            raise AgyError(f"no answer from Antigravity to {method} (timeout)") from None
        finally:
            self._waiting.pop(n, None)

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        await self._write({"jsonrpc": "2.0", "method": method, "params": params})

    async def close(self) -> None:
        if self.alive:
            self.proc.stdin.close()
            try:
                await asyncio.wait_for(self.proc.wait(), 1.5)
            except asyncio.TimeoutError:
                self.proc.kill()
        self.proc = None


def is_own_tool(call: dict[str, Any]) -> bool:
    name = str(call.get("name", ""))
    args = call.get("rawInput") or call.get("args") or {}
    # The server that a conversation was given is sometimes called by its name in that conversation, "pc_6bf29b57".
    return name.startswith("mcp_pc_") or (name == "call_mcp_tool" and re.fullmatch(r"pc(_[0-9a-f]{8})?", str(args.get("ServerName"))) is not None)


def reads_own_picture(call: dict[str, Any], home: Path) -> bool:
    """The CLI stores the pictures that Emma's tools return as files; opening those is how the mind sees them. It keeps the descriptions
    of her tools there as well, and sometimes looks one up."""
    path = (call.get("rawInput") or call.get("args") or {}).get("Path")
    if call.get("name") != "read_file" or not isinstance(path, str):
        return False
    try:
        full, cli = Path(path).resolve(), (home / "antigravity-cli").resolve()
        if full.is_relative_to(cli / "brain"):
            return True
        return full.suffix == ".json" and full.parent.parent == cli / "mcp" and re.fullmatch(r"pc(_[0-9a-f]{8})?", full.parent.name) is not None
    except (OSError, ValueError):
        return False
