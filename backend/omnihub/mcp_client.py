"""MCP client and plugin manager for local (stdio) and remote (HTTP, SSE) servers."""
from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from contextlib import AsyncExitStack
from typing import Any

import httpx2
from mcp import ClientSession, StdioServerParameters
from mcp.client.sse import sse_client
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from .providers.registry import is_private_url
from .vault import Vault

PRESETS = [
    {"name": "Browser automation", "transport": "stdio", "command": "npx", "args": ["-y", "@playwright/mcp@latest"],
     "about": "Lets agents open pages, click and fill in forms in a separate browser (Playwright)."},
    {"name": "Files", "transport": "stdio", "command": "npx",
     "args": ["-y", "@modelcontextprotocol/server-filesystem", "{workspace}"],
     "about": "Extra file tools, limited to the workspace folder."},
    {"name": "Knowledge graph", "transport": "stdio", "command": "npx", "args": ["-y", "@modelcontextprotocol/server-memory"],
     "about": "A structured memory agents can query."},
]


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:20] or "server"


class Connection:
    """One server. A single task owns the connection from open to close, as the SDK requires."""

    def __init__(self, conf: dict[str, Any], secrets: dict[str, Any], workspace: str,
                 changed: Callable[[], None] = lambda: None):
        self.conf, self.secrets, self.workspace = conf, secrets, workspace
        self.state, self.changed = "connecting", changed
        self.error = ""
        self.tools: list[Any] = []
        self.session: ClientSession | None = None
        self._stop = asyncio.Event()
        self._ready = asyncio.Event()
        self.task = asyncio.create_task(self._own())

    async def _open(self, stack: AsyncExitStack) -> tuple[Any, Any]:
        c = self.conf
        if c["transport"] == "stdio":
            args = [a.replace("{workspace}", self.workspace) for a in c.get("args", [])]
            params = StdioServerParameters(command=c["command"], args=args, env=self.secrets.get("env") or None)
            return await stack.enter_async_context(stdio_client(params))
        headers = self.secrets.get("headers") or None
        if c["transport"] == "sse":
            return await stack.enter_async_context(sse_client(c["url"], headers=headers, timeout=20))
        http = await stack.enter_async_context(httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(30, read=300)))
        return await stack.enter_async_context(streamable_http_client(c["url"], http_client=http))

    async def _own(self) -> None:
        try:
            async with AsyncExitStack() as stack:
                async with asyncio.timeout(90):  # a first npx run downloads the package
                    read, write = await self._open(stack)
                    session = await stack.enter_async_context(ClientSession(read, write, read_timeout_seconds=300))
                    await session.initialize()
                    self.tools = (await session.list_tools()).tools
                self.session, self.state = session, "ready"
                self._ready.set()
                self.changed()
                await self._stop.wait()
            self.state = "stopped"
        except TimeoutError:
            self.state, self.error = "error", "The server did not answer in time."
        except asyncio.CancelledError:
            self.state = "stopped"
            raise
        except BaseException as e:  # the SDK reports failures as exception groups
            while isinstance(e, BaseExceptionGroup) and e.exceptions:
                e = e.exceptions[0]
            self.state, self.error = "error", str(e) or type(e).__name__
        finally:
            self.session = None
            self._ready.set()
            self.changed()

    async def ready(self) -> bool:
        await self._ready.wait()
        return self.state == "ready"

    async def close(self) -> None:
        self._stop.set()
        done, _ = await asyncio.wait({self.task}, timeout=5)
        if not done:
            self.task.cancel()
            await asyncio.wait({self.task}, timeout=3)


class McpManager:
    def __init__(self, vault: Vault, workspace: str):
        self.vault, self.workspace = vault, workspace
        self.local_only = False
        self.on_change: Callable[[], None] = lambda: None
        self.connections: dict[str, Connection] = {}
        self.configs: list[dict[str, Any]] = []
        self._lock = asyncio.Lock()

    def _allowed(self, c: dict[str, Any]) -> bool:
        return not self.local_only or c["transport"] == "stdio" or is_private_url(c.get("url", ""))

    async def apply(self, configs: list[dict[str, Any]], restart: str | None = None) -> None:
        """Bring running servers in line with the saved list."""
        async with self._lock:
            want = {c["id"]: c for c in configs if c.get("enabled") and self._allowed(c)}
            for id_, con in list(self.connections.items()):
                if id_ == restart or want.get(id_) != con.conf:
                    del self.connections[id_]
                    await con.close()
            for id_, c in want.items():
                if id_ not in self.connections:
                    self.connections[id_] = Connection(c, self.vault.get_json(f"mcp:{id_}"), self.workspace,
                                                       lambda: self.on_change())
            self.configs = configs

    def describe(self) -> list[dict[str, Any]]:
        out = []
        for c in self.configs:
            con = self.connections.get(c["id"])
            state = con.state if con else ("blocked" if c.get("enabled") and not self._allowed(c) else "off")
            sec = self.vault.get_json(f"mcp:{c['id']}")
            out.append({**c, "state": state, "error": con.error if con else "",
                        "tools": [{"name": t.name, "description": t.description or ""} for t in con.tools] if con else [],
                        "env_keys": sorted(sec.get("env") or {}), "header_keys": sorted(sec.get("headers") or {})})
        return out

    async def tools(self) -> list[tuple[str, Any, Connection]]:
        """(public name, MCP tool, connection) for every ready server."""
        out, seen = [], set()
        for con in list(self.connections.values()):
            if not await con.ready():
                continue
            for t in con.tools:
                name = re.sub(r"[^a-zA-Z0-9_-]", "_", f"mcp__{slug(con.conf['name'])}__{t.name}")[:64]
                if name not in seen:
                    seen.add(name)
                    out.append((name, t, con))
        return out

    @staticmethod
    async def call(con: Connection, tool: str, args: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
        if con.session is None:
            return [{"type": "text", "text": f"The MCP server is not connected. {con.error}"}], True
        res = await con.session.call_tool(tool, args)
        parts: list[dict[str, Any]] = []
        for c in res.content:
            if c.type == "text":
                parts.append({"type": "text", "text": c.text[:100_000]})
            elif c.type == "image":
                parts.append({"type": "image", "media_type": c.mime_type, "data": c.data})
            else:
                parts.append({"type": "text", "text": f"[{c.type} content]"})
        return parts or [{"type": "text", "text": "(no output)"}], bool(res.is_error)

    async def close(self) -> None:
        await self.apply([])
