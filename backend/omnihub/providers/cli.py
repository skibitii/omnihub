"""CLI agents: Claude Code and Google Antigravity.

Both run as their published binaries under the user's own sign-in. OmniHub never
reads or stores their credentials.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import psutil

from .base import (Completion, Event, ModelInfo, NativeTool, Notice, ProviderAdapter, ProviderError, ReasoningDelta,
                   Request, TextDelta, Usage, flatten)

NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def kill_tree(pid: int) -> None:
    try:
        root = psutil.Process(pid)
        procs = [*root.children(recursive=True), root]
    except psutil.Error:
        return
    for p in procs:
        try:
            p.kill()
        except psutil.Error:
            pass


def path_now() -> str:
    """The search path as Windows has it now. Ours is from when OmniHub started, so it misses what was installed since."""
    if os.name != "nt":
        return ""
    import winreg
    out = []
    for root, key in ((winreg.HKEY_CURRENT_USER, "Environment"),
                      (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
        try:
            with winreg.OpenKey(root, key) as k:
                out.append(os.path.expandvars(str(winreg.QueryValueEx(k, "Path")[0])))
        except OSError:
            pass
    return os.pathsep.join(out)


def find_cli(name: str, *extra: str) -> str | None:
    if p := shutil.which(name):
        return p
    for e in extra:
        p = os.path.expandvars(os.path.expanduser(e))
        if os.path.isfile(p):
            return p
    return shutil.which(name, path=path_now()) if os.name == "nt" else None


async def run_cli(cmd: list[str], timeout: float = 30) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        creationflags=NO_WINDOW)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        return proc.returncode or 0, out.decode("utf-8", "replace")
    except (TimeoutError, asyncio.CancelledError):
        kill_tree(proc.pid)
        raise


@asynccontextmanager
async def json_lines(cmd: list[str], stdin: str, cwd: str | None, env: dict[str, str] | None = None):
    """Start a CLI and yield (async iterator of JSON events, stderr tail). Always kills the whole tree."""
    proc = await asyncio.create_subprocess_exec(
        *cmd, cwd=cwd, env={**os.environ, **(env or {})}, stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, limit=64 * 1024 * 1024, creationflags=NO_WINDOW)
    tail: list[str] = []

    async def drain() -> None:
        async for line in proc.stderr:
            tail.append(line.decode("utf-8", "replace").strip())
            del tail[:-20]

    async def feed() -> None:
        try:
            proc.stdin.write(stdin.encode())
            await proc.stdin.drain()
            proc.stdin.close()
        except (BrokenPipeError, ConnectionResetError):
            pass

    async def events() -> AsyncIterator[dict[str, Any]]:
        async for line in proc.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if isinstance(ev, dict):
                yield ev

    helpers = [asyncio.create_task(drain()), asyncio.create_task(feed())]
    try:
        yield events(), tail
    finally:
        if proc.returncode is None:
            try:
                await asyncio.wait_for(asyncio.shield(proc.wait()), 0.5)
            except (TimeoutError, asyncio.CancelledError):
                pass
            kill_tree(proc.pid)
        for h in helpers:
            h.cancel()


# One visible window: Anthropic's own installer, then Anthropic's own sign-in. OmniHub sees neither the password nor the sign-in.
CLAUDE_SETUP = """
$Host.UI.RawUI.WindowTitle = 'Claude Code'
$exe = $env:OMNIHUB_CLAUDE
if (-not $exe) {
  Write-Host 'Downloading Claude Code from Anthropic. This can take a few minutes.'
  & powershell -NoProfile -Command 'irm https://claude.ai/install.ps1 | iex'
  $exe = Join-Path $HOME '.local\\bin\\claude.exe'
}
if (-not (Test-Path $exe)) { Read-Host 'Claude Code was not installed. Press Enter to close this window'; exit 1 }
Write-Host ''
Write-Host 'Sign in on the page that opens in your browser. This window closes by itself.'
if ($env:OMNIHUB_CONSOLE) { & $exe auth login --console } else { & $exe auth login }
if ($LASTEXITCODE) { Read-Host 'The sign-in did not finish. Press Enter to close this window'; exit 1 }
"""


class ClaudeCodeAdapter(ProviderAdapter):
    id = "claude-code"
    name = "Claude Code CLI"
    kind = "cli"
    runs_own_loop = True
    uses_tool_host = True
    supports_temperature = False
    needs = "Claude Code installed and signed in (run: claude)"

    def _bin(self) -> str | None:
        return find_cli("claude", "~/.local/bin/claude.exe", "~/.local/bin/claude", r"%LOCALAPPDATA%\Microsoft\WinGet\Links\claude.exe",
                        r"%APPDATA%\npm\node_modules\@anthropic-ai\claude-code\bin\claude.exe", r"%APPDATA%\npm\claude.cmd")

    def _app(self) -> bool:
        """The Claude app for Windows. It has a sign-in of its own, which OmniHub leaves alone."""
        local = Path(os.path.expandvars("%LOCALAPPDATA%"))
        return (local / "AnthropicClaude").is_dir() or any((local / "Packages").glob("Claude_*"))

    async def setup(self, console: bool = False) -> None:
        """Opens Anthropic's installer, if Claude Code is missing, and its sign-in. Returns when that window is closed."""
        exe = await asyncio.to_thread(self._bin)
        env = {k: v for k, v in os.environ.items() if k not in ("OMNIHUB_CLAUDE", "OMNIHUB_CONSOLE")}
        env |= ({"OMNIHUB_CLAUDE": exe} if exe else {}) | ({"OMNIHUB_CONSOLE": "1"} if console else {})
        proc = await asyncio.create_subprocess_exec("powershell", "-NoProfile", "-Command", CLAUDE_SETUP, env=env,
                                                    creationflags=subprocess.CREATE_NEW_CONSOLE)
        await proc.wait()

    async def status(self) -> dict[str, Any]:
        exe = await asyncio.to_thread(self._bin)
        if not exe:
            return {"ready": False, "setup": "install", "detail": "Claude app found, Claude Code missing"
                    if await asyncio.to_thread(self._app) else "Not installed"}
        try:
            _, out = await run_cli([exe, "auth", "status"])
            info = json.loads(out[out.index("{"):out.rindex("}") + 1])
        except (ValueError, TimeoutError, OSError):
            return {"ready": False, "setup": "signin", "detail": "Installed, but its sign-in could not be checked"}
        if not info.get("loggedIn"):
            return {"ready": False, "setup": "signin", "detail": "Installed, but not signed in"}
        return {"ready": True, "detail": "Signed in"}

    async def models(self) -> list[ModelInfo]:
        return [ModelInfo("opus", "Claude Opus (latest)"), ModelInfo("sonnet", "Claude Sonnet (latest)"),
                ModelInfo("haiku", "Claude Haiku (latest)"), ModelInfo("fable", "Claude Fable (latest)")]

    async def stream(self, req: Request) -> AsyncIterator[Event]:
        exe = self._bin()
        if not exe:
            raise ProviderError("Claude Code is not installed.")
        content: list[dict[str, Any]] = [{"type": "text", "text": flatten(req.messages)}]
        for p in req.messages[-1]["parts"]:
            if p["type"] == "image":
                content.append({"type": "image", "source": {"type": "base64", "media_type": p["media_type"], "data": p["data"]}})
        turn = json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"
        with tempfile.TemporaryDirectory(prefix="omnihub-", ignore_cleanup_errors=True) as tmp:
            system = Path(tmp, "system.txt")
            system.write_text(req.system or "You are a helpful assistant.", "utf-8")
            # Its built-in tools are off: everything it does goes through OmniHub's tools and approvals.
            cmd = [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                   "--include-partial-messages", "--model", req.model, "--system-prompt-file", str(system), "--tools", "",
                   "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence"]
            if req.effort:
                cmd += ["--effort", req.effort]
            if req.max_cost:
                cmd += ["--max-budget-usd", f"{req.max_cost:.2f}"]
            if req.tool_host and req.tools:
                conf = Path(tmp, "mcp.json")
                conf.write_text(json.dumps({"mcpServers": {"omnihub": {
                    "type": "http", "url": req.tool_host.url,
                    "headers": {"Authorization": f"Bearer {req.tool_host.token}"}}}}), "utf-8")
                cmd += ["--mcp-config", str(conf), "--allowedTools", "mcp__omnihub"]
            text, usage, model, result = "", Usage(), req.model, None
            env = {"MCP_TOOL_TIMEOUT": "3600000"}  # a person may take a while to approve a step
            async with json_lines(cmd, turn, req.cwd, env) as (events, tail):
                async for ev in events:
                    kind = ev.get("type")
                    if kind == "stream_event":
                        inner = ev["event"]
                        if inner["type"] == "content_block_delta":
                            d = inner["delta"]
                            if d["type"] == "text_delta":
                                text += d["text"]
                                yield TextDelta(d["text"])
                            elif d["type"] == "thinking_delta" and d.get("thinking"):
                                yield ReasoningDelta(d["thinking"])
                        elif inner["type"] == "message_start":
                            model = inner["message"].get("model", model)
                            if text and not text.endswith("\n"):
                                text += "\n\n"
                                yield TextDelta("\n\n")
                    elif kind == "result":
                        result = ev
                        break
        if result is None:
            raise ProviderError("Claude Code stopped without answering. " + " ".join(tail)[-400:])
        u = result.get("usage") or {}
        usage = Usage(u.get("input_tokens", 0), u.get("output_tokens", 0), u.get("cache_read_input_tokens", 0),
                      u.get("cache_creation_input_tokens", 0), result.get("total_cost_usd"))
        if result.get("is_error") or result.get("subtype", "success") != "success":
            detail = result.get("result") or "; ".join(map(str, result.get("errors") or [])) or result.get("subtype")
            if result.get("subtype") == "error_max_budget_usd":
                detail = "the cost cap for this run was reached"
            raise ProviderError(f"Claude Code: {detail}")
        yield Completion(text=text.strip() or result.get("result") or "", usage=usage, model=model,
                         stop="refusal" if result.get("stop_reason") == "refusal" else "end")


EFFORT_SUFFIX = re.compile(r"-(none|low|medium|high|xhigh|max)$")


class AntigravityAdapter(ProviderAdapter):
    id = "antigravity"
    name = "Google Antigravity CLI"
    kind = "cli"
    runs_own_loop = True
    supports_temperature = False
    needs = "Antigravity CLI installed and signed in (run: agy login)"

    def __init__(self) -> None:
        self._cache: list[ModelInfo] = []

    def _bin(self) -> str | None:
        return find_cli("agy", r"%LOCALAPPDATA%\agy\bin\agy.exe", "~/.local/bin/agy")

    async def status(self) -> dict[str, Any]:
        exe = self._bin()
        if not exe:
            return {"ready": False, "detail": "Not installed"}
        try:
            code, _ = await run_cli([exe, "login", "--status"])
        except (TimeoutError, OSError):
            return {"ready": False, "detail": "Installed, but its sign-in could not be checked"}
        return {"ready": code == 0, "detail": "Signed in" if code == 0 else "Installed. Run agy login in a terminal."}

    async def models(self) -> list[ModelInfo]:
        exe = self._bin()
        if not exe:
            raise ProviderError("Antigravity CLI is not installed.")
        if self._cache:
            return self._cache
        code, out = await run_cli([exe, "models"], 60)
        found: dict[str, ModelInfo] = {}
        for line in out.splitlines():
            if "\t" not in line:
                continue
            id_, label = line.split("\t", 1)
            m = EFFORT_SUFFIX.search(id_)
            base = EFFORT_SUFFIX.sub("", id_)
            info = found.setdefault(base, ModelInfo(base, re.sub(r"\s*\((None|Low|Medium|High|XHigh|Max)\)$", "", label.strip()),
                                                    extra={"efforts": []}))
            if m:
                info.extra["efforts"].append(m[1])
        if code or not found:
            raise ProviderError("Antigravity could not list its models. " + out.strip()[-300:])
        self._cache = list(found.values())
        return self._cache

    async def _effort(self, model: str, want: str | None) -> str | None:
        try:
            have = next((m.extra["efforts"] for m in await self.models() if m.id == model), [])
        except ProviderError:
            return want
        if not have or not want:
            return None
        order = ["none", "low", "medium", "high", "xhigh", "max"]
        # The closest level this model offers, never above what was asked for unless nothing lower exists.
        below = [e for e in have if order.index(e) <= order.index(want)]
        return max(below, key=order.index) if below else min(have, key=order.index)

    async def stream(self, req: Request) -> AsyncIterator[Event]:
        exe = self._bin()
        if not exe:
            raise ProviderError("Antigravity CLI is not installed.")
        prompt = flatten(req.messages)
        if req.system:
            prompt = f"<instructions>\n{req.system}\n</instructions>\n\n{prompt}"
        # The prompt goes through stdin because Windows caps a command line at 32,767 characters.
        turn = json.dumps({"event": "user", "message": {"role": "user", "content": prompt}}) + "\n"
        cmd = [exe, "--input-format", "stream-json", "--output-format", "stream-json", "--model", req.model]
        if effort := await self._effort(req.model, req.effort):
            cmd += ["--effort", effort]
        cmd += ["--print-timeout", f"{int(req.timeout)}s"]
        if req.permission == "bypass":
            cmd.append("--dangerously-skip-permissions")
        cmd.append("-p=")
        text, result, blocked = "", None, False
        async with json_lines(cmd, turn, req.cwd) as (events, tail):
            async for ev in events:
                if ev.get("event") == "step_update":
                    s = ev["step_update"]
                    if s.get("step_type") == "agent_response" and s.get("text_delta"):
                        text += s["text_delta"]
                        yield TextDelta(s["text_delta"])
                    elif s.get("step_type") == "tool":
                        state = {"DONE": "done", "ERROR": "error"}.get(s.get("state", ""), "running")
                        blocked |= state == "error"
                        info = s.get("tool_info") or {}
                        yield NativeTool(f"agy_{s.get('step_index')}", s.get("tool_name", "tool"),
                                         info.get("parameters") or {}, state, str(info.get("error") or s.get("error") or "")[:2000])
                elif ev.get("event") == "result":
                    result = ev["result"]
                    break
        if result is None or result.get("status") != "SUCCESS":
            raise ProviderError("Antigravity: " + ((result or {}).get("error") or " ".join(tail)[-400:] or "it stopped without answering"))
        if blocked and req.permission != "bypass":
            yield Notice("Antigravity could not run some of its own tools. Its shell commands only run when the permission is set to Hands-free.")
        u = result.get("usage") or {}
        cached = u.get("cache_read_tokens", 0)
        yield Completion(text=text.strip() or result.get("response", "").strip(), model=req.model, usage=Usage(
            max(u.get("input_tokens", 0) - cached, 0), u.get("output_tokens", 0) + u.get("thinking_tokens", 0), cached))
