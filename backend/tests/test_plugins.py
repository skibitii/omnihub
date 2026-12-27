import asyncio
import threading

import httpx
import pytest

from omnihub import mcp_client, tools
from omnihub.plugins import CATALOG, GROUPS
from .plugin_standin import Service
from .test_agent import call, script
from .test_mcp_and_api import client

HERE = {"mode": "overlay", "role": "omni"}


@pytest.fixture
def service():
    s = Service()
    yield s
    s.shutdown()


@pytest.fixture
def browser(monkeypatch):
    opened = []

    def go(url):
        opened.append(url)
        httpx.get(url, follow_redirects=True, timeout=10)
    monkeypatch.setattr(mcp_client.webbrowser, "open", go)
    return opened


async def until(app, state):
    async with asyncio.timeout(15):
        while (now := app.mcp.describe()[0]["state"]) != state:
            assert now != "error", app.mcp.describe()[0]["error"]
            await asyncio.sleep(0.02)


def test_the_gallery_is_complete():
    names = [p["name"] for p in CATALOG]
    assert len(names) == len(set(names)) >= 50
    for p in CATALOG:
        assert p["group"] in GROUPS and p["about"].endswith(".") and p["sign"] in ("", "browser", "key")
        assert p["url"].startswith("https://") if p["transport"] == "http" else p["args"][0] == "-y"


async def test_signs_in_once_and_keeps_it_in_the_vault(kit, service, browser):
    app = await kit.boot(script(call("mcp__lists__add_task", text="milk"), "Added."))
    async with await client(kit) as c:
        id_ = (await c.post("/mcp", json={"name": "Lists", "transport": "http", "url": service.base + "/mcp", "sign": "browser"})).json()["id"]
        await until(app, "ready")
        assert len(browser) == 1 and [t["name"] for t in app.mcp.describe()[0]["tools"]] == ["add_task", "delete_task", "show_tasks"]
        token = next(iter(service.tokens))
        assert token in str(kit.vault.data) and token not in (await c.get("/state")).text and token not in str(app.settings)
        await kit.settle(await kit.chat("add milk"))
        assert service.calls == [("add_task", {"text": "milk"})]
        await app.mcp.apply(app.settings["mcp_servers"], id_)  # as after a restart: no page opens again
        await until(app, "ready")
        assert len(browser) == 1
        service.tokens.clear()  # the short-lived pass has run out
        await app.mcp.apply(app.settings["mcp_servers"], id_)
        await until(app, "ready")
        assert len(browser) == 1 and service.log.count("/token") == 2
        await c.delete(f"/mcp/{id_}")
        assert kit.vault.data == {}


async def test_no_page_opens_out_of_the_blue(kit, service, browser):
    app = await kit.boot(lambda r: "ok")
    async with await client(kit) as c:
        id_ = (await c.post("/mcp", json={"name": "Lists", "transport": "http", "url": service.base + "/mcp", "sign": "browser"})).json()["id"]
        await until(app, "ready")
        service.tokens.clear()
        service.refresh.clear()  # the service has forgotten the user
        await app.mcp.apply(app.settings["mcp_servers"], id_)
        await until(app, "signin")
        assert len(browser) == 1 and (await kit.settle(await kit.chat()))["status"] == "done"
        await c.post(f"/mcp/{id_}/signin")
        await until(app, "ready")
        assert len(browser) == 2


async def test_a_sign_in_that_is_never_finished_can_be_removed(kit, service, monkeypatch):
    monkeypatch.setattr(mcp_client.webbrowser, "open", lambda url: None)
    app = await kit.boot(lambda r: "ok")
    async with await client(kit) as c:
        id_ = (await c.post("/mcp", json={"name": "Lists", "transport": "http", "url": service.base + "/mcp", "sign": "browser"})).json()["id"]
        await until(app, "signing")
        async with asyncio.timeout(3):  # and nobody waits for it
            assert (await kit.settle(await kit.chat()))["status"] == "done"
            await c.delete(f"/mcp/{id_}")
        assert kit.vault.data == {} and app.mcp.describe() == []


async def test_an_own_address_that_needs_a_sign_in_is_noticed(kit, service, browser):
    app = await kit.boot(lambda r: "ok")
    async with await client(kit) as c:
        await c.post("/mcp", json={"name": "Mine", "transport": "http", "url": service.base + "/mcp"})
        await until(app, "ready")
        assert len(browser) == 1 and app.settings["mcp_servers"][0]["sign"] == "browser"


async def test_deleting_through_a_plugin_is_asked_about(kit, service):
    app = await kit.boot(script(call("mcp__lists__add_task", text="milk"), call("mcp__lists__delete_task", text="milk"), "Done."))
    async with await client(kit) as c:
        await c.post("/mcp", json={"name": "Lists", "transport": "http", "url": service.base + "/open"})
        await until(app, "ready")
        run = await kit.chat("tidy up my list")  # hands-free
        ask = await kit.approval()
        assert ask["tool"] == "mcp__lists__delete_task" and service.calls == [("add_task", {"text": "milk"})]
        app.approvals.answer(ask["id"], "deny")
        await kit.settle(run)
        assert len(service.calls) == 1


async def test_many_tools_are_looked_up(kit, service):
    service.more = 60
    app = await kit.boot(script(call("plugin_find", words="lists add a task"), call("plugin_use", name="mcp__lists__add_task", args={"text": "eggs"}),
                                call("plugin_use", name="mcp__lists__delete_task", args={"text": "eggs"}), call("plugin_use", name="nothing", args={}), "Done."))
    async with await client(kit) as c:
        await c.post("/mcp", json={"name": "Lists", "transport": "http", "url": service.base + "/open"})
        await until(app, "ready")
        run = await kit.chat("add eggs", **HERE)
        app.approvals.answer((await kit.approval())["id"], "allow")
        assert (await kit.settle(run))["status"] == "done"
        r = kit.mock.requests
        assert not [t for t in r[0].tools if t.name.startswith("mcp__")] and "Lists" in next(t for t in r[0].tools if t.name == "plugin_find").description
        assert "mcp__lists__add_task" in str(r[1].messages[-1]) and '"text"' in str(r[1].messages[-1])
        assert service.calls == [("add_task", {"text": "eggs"}), ("delete_task", {"text": "eggs"})]
        assert "no plugin tool called nothing" in str(r[4].messages[-1])


def test_lasting_words():
    def t(name, risk="exec"):
        return tools.lasting(tools.Tool(name, "", {}, risk, None, name))
    assert t("mcp__x__deleteTask") and t("mcp__x__send-mail") and t("mcp__mail__payments_create") and not t("mcp__x__delete_x", "read")
    assert not t("mcp__x__create_page") and not t("mcp__send__create_page") and not t("delete_file")
