"""Emma's hands and eyes, offered to her mind over MCP on this computer only.

A small streamable-HTTP MCP server: one address on 127.0.0.1, one random
password per run, plain JSON answers. Nothing else can call it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Awaitable, Callable

log = logging.getLogger("emma.toolserver")


@dataclass
class Tool:
    name: str
    description: str
    schema: dict[str, Any]
    run: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


def tool(name: str, description: str, schema: dict[str, Any]):
    return lambda fn: Tool(name, description, schema, fn)


def check_args(schema: dict[str, Any], args: Any) -> str:
    """The few JSON Schema rules Emma's tools use. Returns a problem, or an empty string."""
    kinds = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "object": dict, "array": list}
    if not isinstance(args, dict):
        return "arguments must be an object"
    for k in schema.get("required", []):
        if k not in args:
            return f"missing {k}"
    for k, v in args.items():
        rule = schema["properties"].get(k)
        if rule is None:
            return f"unknown argument {k}"
        want = rule.get("type")
        if want and (not isinstance(v, kinds[want]) or (isinstance(v, bool) and want in ("integer", "number"))):
            return f"{k} must be {want}"
        if "enum" in rule and v not in rule["enum"]:
            return f"{k} must be one of {rule['enum']}"
    return ""


class ToolServer:
    def __init__(self, loop: asyncio.AbstractEventLoop, tools: list[Tool], refuse: Callable[[], str] = lambda: "",
                 on_call: Callable[[str], None] = lambda n: None) -> None:
        self.loop, self.tools, self.refuse, self.on_call = loop, {t.name: t for t in tools}, refuse, on_call
        self.token = secrets.token_urlsafe(32)
        self.listed = threading.Event()  # set once the mind has read the list of tools
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a) -> None:
                pass

            def _send(self, code: int, body: Any = None) -> None:
                data = b"" if body is None else json.dumps(body).encode()
                self.send_response(code)
                if data:
                    self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _allowed(self) -> bool:
                host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
                sent = self.headers.get("Authorization") or ""
                return host == "127.0.0.1" and not self.headers.get("Origin") and \
                    secrets.compare_digest(sent.encode(), f"Bearer {outer.token}".encode())

            def do_GET(self) -> None:
                self.close_connection = True
                self._send(405 if self._allowed() else 401)

            do_DELETE = do_GET

            def do_POST(self) -> None:
                size = int(self.headers.get("Content-Length") or 0)
                if not self._allowed() or not 0 < size < 4_000_000:
                    self.close_connection = True
                    if 0 < size < 4_000_000:
                        self.rfile.read(size)  # hanging up on unread data would cut off the answer
                    return self._send(401)
                try:
                    msg = json.loads(self.rfile.read(size))
                except ValueError:
                    return self._send(400)
                if not isinstance(msg, dict) or "id" not in msg:
                    return self._send(202)
                try:
                    result = outer.answer(msg.get("method", ""), msg.get("params") or {})
                except KeyError as e:
                    return self._send(200, {"jsonrpc": "2.0", "id": msg["id"],
                                            "error": {"code": -32601, "message": f"unknown: {e}"}})
                self._send(200, {"jsonrpc": "2.0", "id": msg["id"], "result": result})

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.http.server_port}/mcp"
        threading.Thread(target=self.http.serve_forever, daemon=True, name="tools").start()

    def answer(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "initialize":
            return {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                    "serverInfo": {"name": "pc", "version": "1.0.0"}}
        if method == "ping":
            return {}
        if method == "tools/list":
            self.listed.set()
            return {"tools": [{"name": t.name, "description": t.description, "inputSchema": t.schema}
                              for t in self.tools.values()]}
        if method == "tools/call":
            t = self.tools[params["name"]]
            args = params.get("arguments") or {}
            if isinstance(args, dict):
                args = {k: v for k, v in args.items() if k not in ("toolSummary", "toolAction")}  # added by the CLI
            problem = self.refuse() or check_args(t.schema, args)
            log.info("tool %s %s %s", t.name, f"REFUSED ({problem})" if problem else "ok",
                     str(args.get("steps", ""))[:300].replace("\n", " | "))
            if problem:
                return {"content": [{"type": "text", "text": problem}], "isError": True}
            self.on_call(t.name)
            try:
                return asyncio.run_coroutine_threadsafe(t.run(args), self.loop).result(900)
            except Exception as e:  # noqa: BLE001 - the mind must hear about it and carry on
                log.exception("tool %s failed", t.name)
                return {"content": [{"type": "text", "text": f"the tool failed: {e}"}], "isError": True}
        raise KeyError(method)

    def close(self) -> None:
        self.http.shutdown()
        self.http.server_close()
