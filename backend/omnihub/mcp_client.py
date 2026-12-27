"""MCP client and plugin manager for local (stdio) and remote (HTTP, SSE) servers."""
from __future__ import annotations

import asyncio
import json
import re
import threading
import time
import webbrowser
from collections.abc import Callable
from contextlib import AsyncExitStack
from typing import Any

import httpx2
from mcp import ClientSession, StdioServerParameters
from mcp.client.oauth import BrowserAuth, StoreKey, UserAuth
from mcp.client.sse import sse_client
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from .providers.registry import is_private_url
from .vault import Vault

def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:20] or "server"


async def wants_sign_in(url: str) -> bool:
    """An address of the user's own: does it let people in only after a sign-in?"""
    hello = {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "OmniHub", "version": "1"}}}
    try:
        async with httpx2.AsyncClient(timeout=10) as c, c.stream("POST", url, json=hello, headers={"Accept": "application/json, text/event-stream"}) as r:
            return r.status_code == 401
    except (httpx2.HTTPError, httpx2.InvalidURL, ValueError):
        return False


class Keep:
    """Where the sign-ins of one plugin live: in the credential store of the system, like every other key."""

    def __init__(self, vault: Vault, id_: str):
        self.vault, self.name, self.lock = vault, f"mcp:{id_}:sign", threading.Lock()

    def _read(self) -> dict[str, list[Any]]:
        return {k: v for k, v in self.vault.get_json(self.name).items() if not v[1] or v[1] > time.time()}

    async def get(self, key: StoreKey, /) -> str | None:
        with self.lock:
            return (self._read().get(str(key)) or [None])[0]

    async def compare_and_set(self, key: StoreKey, expected: str | None, value: str | None, ttl: int | None, /) -> bool:
        def swap() -> bool:
            with self.lock:
                all_ = self._read()
                if (all_.get(str(key)) or [None])[0] != expected:
                    return False
                all_.pop(str(key), None)
                if value is not None:
                    all_[str(key)] = [value, time.time() + ttl if ttl else 0]
                self.vault.set(self.name, json.dumps(all_))
                return True
        return await asyncio.to_thread(swap)


class SignIn(RuntimeError):
    pass


class Connection:
    """One server. A single task owns the connection from open to close, as the SDK requires."""

    def __init__(self, conf: dict[str, Any], secrets: dict[str, Any], workspace: str,
                 changed: Callable[[], None] = lambda: None, keep: Keep | None = None, signing: bool = False):
        self.keep, self.signing = keep, signing
        self.conf, self.secrets, self.workspace = conf, secrets, workspace
        self.state, self.changed = "connecting", changed
        self.error = ""
        self.tools: list[Any] = []
        self.session: ClientSession | None = None
        self.auth: UserAuth | None = None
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
        http = await stack.enter_async_context(httpx2.AsyncClient(headers=headers, auth=self.auth, timeout=httpx2.Timeout(30, read=300)))
        return await stack.enter_async_context(streamable_http_client(c["url"], http_client=http))

    async def _browse(self, url: str) -> None:
        """Opens the service's own sign-in page. Only right after the user asked for it, never out of the blue."""
        if not self.signing:
            self.state = "signin"
            self.changed()
            raise SignIn(f"{self.conf['name']} wants you to sign in again, under Settings, Plugins.")
        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()

    async def _sign_in(self) -> None:
        self.auth = BrowserAuth("OmniHub", store=self.keep, open_url=self._browse).for_server(self.conf["url"])
        if (await self.auth.status()).state == "authorized" and not self.signing:
            return
        if not self.signing:
            raise SignIn("")
        self.state = "signing"
        self.changed()
        await self.auth.authorize()
        self.signing, self.state = False, "connecting"
        self.changed()

    async def _own(self) -> None:
        try:
            if self.conf.get("sign") == "browser":
                await self._sign_in()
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
        except SignIn:
            self.state = "signin"
        except TimeoutError:
            self.state, self.error = "error", "The server did not answer in time."
        except asyncio.CancelledError:
            self.state = "stopped"
            raise
        except BaseException as e:  # the SDK reports failures as exception groups
            while isinstance(e, BaseExceptionGroup) and e.exceptions:
                e = e.exceptions[0]
            if self.state != "signin":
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
        if self.state != "ready":
            self.task.cancel()
        done, _ = await asyncio.wait({self.task}, timeout=5)
        if not done:
            self.task.cancel()
            await asyncio.wait({self.task}, timeout=3)


class McpManager:
    def __init__(self, vault: Vault, workspace: str):
        self.vault, self.workspace = vault, workspace
        self.local_only = False
        self.patience = 6.0
        self.on_change: Callable[[], None] = lambda: None
        self.connections: dict[str, Connection] = {}
        self.configs: list[dict[str, Any]] = []
        self._lock = asyncio.Lock()

    def _allowed(self, c: dict[str, Any]) -> bool:
        return not self.local_only or c["transport"] == "stdio" or is_private_url(c.get("url", ""))

    async def apply(self, configs: list[dict[str, Any]], restart: str | None = None, signing: bool = False) -> None:
        """Bring running servers in line with the saved list. signing: the user wants to sign in to the one that restarts."""
        async with self._lock:
            want = {c["id"]: c for c in configs if c.get("enabled") and self._allowed(c)}
            for id_, con in list(self.connections.items()):
                if id_ == restart or want.get(id_) != con.conf:
                    del self.connections[id_]
                    await con.close()
            for id_, c in want.items():
                if id_ not in self.connections:
                    self.connections[id_] = Connection(c, self.vault.get_json(f"mcp:{id_}"), self.workspace,
                                                       lambda: self.on_change(), Keep(self.vault, id_), signing and id_ == restart)
            self.configs = configs

    def forget(self, id_: str) -> None:
        for name in (f"mcp:{id_}", f"mcp:{id_}:sign"):
            self.vault.delete(name)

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
        """(public name, MCP tool, connection) for every ready server. One that is still starting holds nobody up for long."""
        out, seen = [], set()
        cons = list(self.connections.values())
        starting = [asyncio.ensure_future(c.ready()) for c in cons if c.state == "connecting"]
        if starting:
            _, late = await asyncio.wait(starting, timeout=self.patience)
            for x in late:
                x.cancel()
        for con in cons:
            if con.state != "ready":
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
