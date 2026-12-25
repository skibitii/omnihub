import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest

from omnihub.providers.base import ToolHost
from omnihub.server import create, merge_deltas
from .test_agent import call, script

ECHO = str(Path(__file__).with_name("mcp_echo.py"))


async def client(kit):
    return httpx.AsyncClient(transport=httpx.ASGITransport(create(kit.app)), base_url="http://test/api", headers={"Authorization": "Bearer " + "t" * 20})


async def ready(app):
    async with asyncio.timeout(40):
        while not all(m["state"] in ("ready", "error") for m in app.mcp.describe()):
            await asyncio.sleep(0.05)


async def test_plugin_loads_runs_and_turns_off(kit):
    app = await kit.boot(script(call("mcp__echo__shout", text="hey"), "ok", "ok"))
    async with await client(kit) as c:
        id_ = (await c.post("/mcp", json={"name": "echo", "transport": "stdio", "command": sys.executable, "args": [ECHO], "env": {"MARK": "!secret!"}})).json()["id"]
        await ready(app)
        [m] = app.mcp.describe()
        assert m["state"] == "ready", m["error"]
        assert [t["name"] for t in m["tools"]] == ["shout"] and m["env_keys"] == ["MARK"]
        assert "!secret!" not in (await c.get("/state")).text
        run = await kit.chat(permission="risky")  # an unknown plugin tool counts as risky
        app.approvals.answer((await kit.approval())["id"], "allow")
        await kit.settle(run)
        assert "HEY!secret!" in str(kit.mock.requests[1].messages[-1])
        await c.patch(f"/mcp/{id_}", json={"enabled": False})
        assert app.mcp.describe()[0]["state"] == "off"
        await kit.settle(await kit.chat("again"))
        assert not [t for t in kit.mock.requests[-1].tools if t.name.startswith("mcp__")]
        await c.delete(f"/mcp/{id_}")
        assert kit.vault.data == {}


async def test_a_broken_plugin_does_not_break_the_chat(kit):
    app = await kit.boot(lambda r: "ok")
    async with await client(kit) as c:
        await c.post("/mcp", json={"name": "bad", "transport": "stdio", "command": "no-such-program-here"})
        await ready(app)
        assert app.mcp.describe()[0]["state"] == "error"
        assert (await kit.settle(await kit.chat()))["status"] == "done"


async def test_everything_needs_the_token(kit):
    await kit.boot()
    api = create(kit.app)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(api), base_url="http://test") as c:
        assert (await c.get("/api/health")).json()["synchronous"] == 2
        for route in api.routes:
            path = getattr(route, "path", "")
            if path.startswith("/api/") and path != "/api/health":
                for method in route.methods - {"HEAD", "OPTIONS"}:
                    r = await c.request(method, path.replace("{", "").replace("}", ""), json={})
                    assert r.status_code == 401, (method, path)
        assert (await c.post("/mcp", json={"id": 1})).status_code == 401
        assert (await c.get("/api/nope")).status_code == 404


async def test_keys_are_stored_but_never_returned(kit):
    await kit.boot()
    async with await client(kit) as c:
        assert (await c.put("/keys/openai", json={"value": " sk-test-123 "})).status_code == 200
        assert kit.vault.get("provider:openai") == "sk-test-123"
        kit.app.registry.local_only = True  # no network calls from tests
        assert "sk-test-123" not in (await c.get("/providers")).text + (await c.get("/state")).text
        assert "sk-test-123" not in kit.app.config.db_path.read_bytes().decode("latin1")
        await c.delete("/keys/openai")
        assert kit.vault.get("provider:openai") is None


async def test_file_browser_stays_inside(kit):
    await kit.boot()
    (kit.workspace / "a.txt").write_text("hello")
    (kit.folder / "secret.txt").write_text("no")
    async with await client(kit) as c:
        assert [e["name"] for e in (await c.get("/workspaces/w/files")).json()] == ["a.txt"]
        assert (await c.get("/workspaces/w/file", params={"path": "a.txt"})).json()["content"] == "hello"
        assert (await c.get("/workspaces/w/file", params={"path": "../secret.txt"})).status_code == 400


async def test_export_and_import(kit, tmp_path_factory):
    app = await kit.boot(lambda r: "**Hello**")
    await kit.settle(await kit.chat("Say hi"))
    await app.memory.save("Fact", "Water is wet")
    async with await client(kit) as c:
        await c.put("/keys/openai", json={"value": "sk-secret-9"})
        out = Path((await c.post("/export", json={"path": str(kit.folder), "files": True})).json()["path"])
    files = [p for p in out.rglob("*") if p.is_file()]
    assert not any("sk-secret-9" in p.read_text("utf-8") for p in files)
    assert "**Hello**" in next((out / "chats").glob("*.md")).read_text("utf-8")
    await app.stop()
    from .conftest import Kit
    other = Kit(tmp_path_factory.mktemp("other"))
    await other.boot()
    async with await client(other) as c:
        assert (await c.post("/import", json={"path": str(out), "settings": True})).json() == {"chats": 1, "memories": 1}
        assert (await c.post("/import", json={"path": str(out)})).json() == {"chats": 0, "memories": 0}
        assert [m["content"] for m in (await c.get("/threads/t1/messages")).json()] == ["Say hi", "**Hello**"]
    await other.app.stop()


async def test_cli_agents_reach_tools_through_the_endpoint(kit):
    app = await kit.boot()
    seen = {}

    async def fake_cli(req):
        assert isinstance(req.tool_host, ToolHost)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(create(app)), headers={"Authorization": f"Bearer {req.tool_host.token}"}) as c:
            rpc = lambda m, **p: c.post(req.tool_host.url, json={"jsonrpc": "2.0", "id": 1, "method": m, "params": p})  # noqa: E731
            seen["init"] = (await rpc("initialize", protocolVersion="2025-06-18")).json()["result"]
            seen["tools"] = [t["name"] for t in (await rpc("tools/list")).json()["result"]["tools"]]
            seen["call"] = (await rpc("tools/call", name="write_file", arguments={"path": "cli.txt", "content": "hi"})).json()["result"]
            seen["token"] = req.tool_host.token
        return "done"
    kit.mock.script, kit.mock.runs_own_loop, kit.mock.uses_tool_host = fake_cli, True, True
    assert (await kit.settle(await kit.chat()))["status"] == "done"
    assert "write_file" in seen["tools"] and seen["call"]["isError"] is False and (kit.workspace / "cli.txt").read_text() == "hi"
    assert seen["token"] not in app.hosts


async def test_clis_without_our_tools_cannot_edit_as_a_reader(kit):
    await kit.boot()
    (kit.workspace / "a.txt").write_text("original")

    def fake_cli(req):
        Path(req.cwd, "a.txt").write_text("changed")
        return "done"
    kit.mock.script, kit.mock.runs_own_loop = fake_cli, True
    await kit.settle(await kit.chat(role="auditor"))
    assert (kit.workspace / "a.txt").read_text() == "original"
    await kit.settle(await kit.chat("now edit", id="t2"))
    assert (kit.workspace / "a.txt").read_text() == "changed"
    assert "+changed" in json.dumps((await kit.messages("t2"))[-1]["parts"])


async def test_ollama_pull_reports_progress(kit, monkeypatch):
    app = await kit.boot()
    lines = [{"status": "pulling", "total": 100, "completed": 50}, {"status": "success"}]
    ollama = app.registry.builtin["ollama"]
    monkeypatch.setattr(ollama, "_http", lambda timeout=10: httpx.AsyncClient(base_url="http://o", transport=httpx.MockTransport(
        lambda r: httpx.Response(200, text="\n".join(map(json.dumps, lines))))))
    async with await client(kit) as c:
        assert (await c.post("/ollama/pull", json={"model": "tiny"})).status_code == 200
        while app.pulling:
            await asyncio.sleep(0.01)
    pulls = []
    while not kit.events.empty():
        if (e := kit.events.get_nowait())["type"] == "pull":
            pulls.append(e["pull"])
    assert pulls[0]["percent"] == 50 and pulls[-1]["done"] is True


@pytest.mark.parametrize("bad", ["", "C:/", "Z:/missing"])
async def test_bad_workspaces_are_refused(kit, bad):
    await kit.boot()
    async with await client(kit) as c:
        assert (await c.post("/workspaces", json={"path": bad})).status_code == 400


def test_deltas_are_joined_in_order():
    d = lambda i, t: {"type": "message.delta", "id": i, "kind": "text", "text": t}  # noqa: E731
    assert [e["text"] for e in merge_deltas([d("a", "1"), d("a", "2"), d("b", "3"), d("a", "4")])] == ["12", "3", "4"]
