"""Finding Claude Code on the PC of someone who just installed it."""
from __future__ import annotations

import asyncio
import json
import os

import pytest

from omnihub.providers import cli
from omnihub.providers.cli import ClaudeCodeAdapter

from .test_mcp_and_api import client

windows = pytest.mark.skipif(os.name != "nt", reason="Windows only")


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """A PC where nothing is installed yet."""
    for key, folder in {"USERPROFILE": "", "HOME": "", "APPDATA": "AppData/Roaming", "LOCALAPPDATA": "AppData/Local"}.items():
        monkeypatch.setenv(key, str(tmp_path / folder))
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setattr(cli, "path_now", lambda: "")
    said = {"loggedIn": True}

    async def run(cmd, timeout=30):
        assert cmd[1:] == ["auth", "status"]
        return 0, json.dumps(said)
    monkeypatch.setattr(cli, "run_cli", run)

    def put(path: str) -> None:
        p = tmp_path / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("")
    return type("PC", (), {"put": staticmethod(put), "said": said, "root": tmp_path})


@windows
@pytest.mark.parametrize("path", [".local/bin/claude.exe", "AppData/Local/Microsoft/WinGet/Links/claude.exe",
                                  "AppData/Roaming/npm/node_modules/@anthropic-ai/claude-code/bin/claude.exe", "AppData/Roaming/npm/claude.cmd"])
async def test_found_wherever_it_was_installed(pc, path):
    a = ClaudeCodeAdapter()
    assert (await a.status())["setup"] == "install"
    pc.put(path)  # while OmniHub is open
    assert await a.status() == {"ready": True, "detail": "Signed in"}


@windows
async def test_found_through_a_search_path_that_changed_since_the_start(pc, monkeypatch):
    pc.put("elsewhere/claude.exe")
    monkeypatch.setattr(cli, "path_now", lambda: str(pc.root / "elsewhere"))
    assert (await ClaudeCodeAdapter().status())["ready"]


@windows
@pytest.mark.parametrize("app", ["AppData/Local/Packages/Claude_abc/x", "AppData/Local/AnthropicClaude/claude.exe"])
async def test_the_claude_app_alone_is_not_enough_and_it_says_so(pc, app):
    pc.put(app)
    s = await ClaudeCodeAdapter().status()
    assert not s["ready"] and s["setup"] == "install" and "Claude Code missing" in s["detail"]


@windows
async def test_signed_out_offers_the_sign_in(pc):
    pc.put(".local/bin/claude.exe")
    pc.said["loggedIn"] = False
    s = await ClaudeCodeAdapter().status()
    assert not s["ready"] and s["setup"] == "signin"


async def test_setup_opens_one_window_and_connects(kit, monkeypatch):
    await kit.boot()
    claude, done, asked = kit.app.registry.all["claude-code"], asyncio.Event(), []

    async def setup(console=False):
        asked.append(console)
        await done.wait()

    async def status():
        return {"ready": done.is_set(), "detail": ""}
    monkeypatch.setattr(claude, "setup", setup)
    monkeypatch.setattr(claude, "status", status)
    async with await client(kit) as c:
        assert (await c.post("/providers/claude-code/setup", json={"console": True})).status_code == 200
        await asyncio.sleep(0)
        assert (await c.post("/providers/claude-code/setup", json={})).status_code == 409
    done.set()
    for _ in range(50):
        await asyncio.sleep(0.01)
        if not kit.app.setting_up:
            break
    assert asked == [True] and not kit.app.setting_up


async def test_a_new_ai_is_noticed_soon(kit, monkeypatch):
    await kit.boot()
    auto, rows = kit.app.auto, []

    async def describe():
        return rows
    monkeypatch.setattr(kit.app.registry, "describe", describe)
    auto.forget()
    assert await auto.models() == []
    rows.append({"id": "claude-code", "ready": True, "kind": "cli", "computer": True, "models": [{"ref": "claude-code/opus", "name": "Claude Opus", "vision": True}]})
    auto.when -= 11
    assert [m["ref"] for m in await auto.models()] == ["claude-code/opus"]
