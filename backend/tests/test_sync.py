import asyncio
import json

import httpx
import pytest

from omnihub import drive, locked
from .conftest import Kit
from .google_standin import Google
from .test_mcp_and_api import client

WORDS = "three brown horses"


@pytest.fixture
def google(monkeypatch):
    g = Google()
    for name, value in {"CLIENT": "omni", "CLIENT_KEY": "x", "AUTH": g.base + "/auth", "TOKEN": g.base + "/token", "REVOKE": g.base + "/revoke", "API": g.base}.items():
        monkeypatch.setattr(drive, name, value)
    yield g
    g.shutdown()


@pytest.fixture
async def two(tmp_path):
    """Two PCs of the same person."""
    kits = []
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        k = Kit(tmp_path / name)
        await k.boot(lambda r: "Sure.")
        kits.append(k)
    yield kits
    for k in kits:
        await k.app.stop()


async def quiet(app):
    async with asyncio.timeout(15):
        await asyncio.sleep(0.02)
        while app.sync.busy or any("Sync" in t.get_coro().__qualname__ for t in app.jobs):
            await asyncio.sleep(0.01)


async def sign_in(kit, words=WORDS):
    url = await kit.app.sync.sign_in("{title}: {text}")
    async with httpx.AsyncClient(follow_redirects=True) as c:
        assert "You are signed in" in (await c.get(url)).text
    await quiet(kit.app)
    if words:
        await kit.app.sync.unlock(words)
        await quiet(kit.app)


async def both(*kits):
    for k in (*kits, kits[0]):
        await k.app.sync.run()
        assert not k.app.sync.error, k.app.sync.error


async def test_everything_arrives_on_the_second_pc(two, google):
    a, b = two
    await a.settle(await a.chat("Plan my trip", id="thr_trip"))
    await a.app.memory.save("Dog", "The dog is called Rex")
    await a.app.save_settings({"agent": {"name": "Jarvis", "ready": True}, "general": {"permission": "bypass"}})
    a.vault.set("provider:openai", "sk-a")
    await sign_in(a, "")
    assert a.app.sync.describe()["state"] == "new"
    with pytest.raises(ValueError, match="at least"):
        await a.app.sync.unlock("short")
    await a.app.sync.unlock(WORDS)
    await quiet(a.app)
    assert "keys" not in google.names() and a.app.sync.describe()["email"] == "someone@example.com"
    await a.app.sync.carry_keys(True)
    await quiet(a.app)

    await sign_in(b, "")
    assert b.app.sync.describe()["state"] == "locked"
    with pytest.raises(ValueError, match="does not fit"):
        await b.app.sync.unlock("three brown cows")
    await b.app.sync.unlock(WORDS)
    await quiet(b.app)
    assert [m["content"] for m in await b.messages("thr_trip")] == ["Plan my trip", "Sure."]
    assert (await b.app.db.one("SELECT * FROM memories"))["content"] == "The dog is called Rex"
    s = b.app.settings
    assert s["agent"]["name"] == "Jarvis" and not s["agent"]["ready"] and s["general"]["permission"] == "risky"  # what a device may do is decided on that device
    assert (await b.app.db.get("threads", "thr_trip"))["config"]["permission"] == "risky"
    assert b.vault.get("provider:openai") == "sk-a" and b.app.sync.describe()["keys"]


async def test_nobody_else_can_read_it(two, google):
    a, _ = two
    await a.settle(await a.chat("My secret plan", id="thr_x"))
    a.vault.set("provider:openai", "sk-secret")
    await a.app.sync._keep(keys=True)
    await sign_in(a)
    everything = json.dumps(google.files)
    assert {"settings", "keys", "thr_x"} <= google.names()
    assert not any(x in everything for x in ("secret", "plan", "horses", a.app.sync.key.hex()))
    f = next(x for x in google.files.values() if x["name"] == "thr_x")
    with pytest.raises(locked.Wrong):  # nor swap one piece for another
        locked.unseal(a.app.sync.key, f["text"], "settings|" + f["appProperties"]["v"])


async def test_both_go_on_with_the_same_chat(two, google):
    a, b = two
    await a.settle(await a.chat("one", id="thr_c"))
    await sign_in(a)
    await sign_in(b)
    await a.settle(await a.chat("from a", id="thr_c"))
    await b.app.db.update("threads", "thr_c", config={"mode": "chat", "role": "architect", "model": "demo/scripted", "effort": "auto", "permission": "bypass", "pipeline": "build", "team": {}})
    await b.settle(await b.app.runs.send("thr_c", "from b", []))
    await both(a, b)
    for k in two:
        assert [m["content"] for m in await k.messages("thr_c")] == ["one", "Sure.", "from a", "Sure.", "from b", "Sure."]
    before = json.dumps(google.files)
    await both(a, b)
    assert json.dumps(google.files) == before  # nothing goes round in circles


async def test_deleted_here_is_deleted_there(two, google):
    a, b = two
    await a.settle(await a.chat("one", id="thr_c"))
    await a.app.memory.save("Dog", "Rex")
    await sign_in(a)
    await sign_in(b)
    async with await client(a) as c:
        await c.patch("/threads/thr_c", json={"archived": True})
        await c.delete("/memories/" + (await a.app.db.one("SELECT id FROM memories"))["id"])
    await both(a, b)
    assert not await b.app.db.all("SELECT * FROM memories") and (await b.app.db.get("threads", "thr_c"))["archived"]
    assert all(not f["text"] for f in google.files.values() if f["name"][:3] in ("thr", "mem"))


async def test_settings_and_own_models(two, google):
    a, b = two
    await b.app.save_settings({"roles": [{**r, "model": "demo/scripted"} if r["id"] == "qa" else r for r in b.app.settings["roles"]]})
    await sign_in(a)
    await sign_in(b)
    await a.app.save_settings({"roles": [{**r, "name": "Tester"} if r["id"] == "qa" else r for r in a.app.settings["roles"]], "limits": {"max_steps": 99},
                               "mcp_servers": [{"id": "mcp_1", "name": "Wiki", "transport": "http", "url": "http://127.0.0.1:9/mcp", "enabled": False},
                                               {"id": "mcp_2", "name": "Mine", "transport": "stdio", "command": "calc", "args": [], "enabled": False}]})
    await both(a, b)
    qa = next(r for r in b.app.settings["roles"] if r["id"] == "qa")
    assert qa["name"] == "Tester" and qa["model"] == "demo/scripted" and b.app.settings["limits"]["max_steps"] == 99
    assert [c["name"] for c in b.app.settings["mcp_servers"]] == ["Wiki"]  # a program on one PC never starts on another
    await b.app.save_settings({"mcp_servers": []})
    await both(b, a)
    assert [c["name"] for c in a.app.settings["mcp_servers"]] == ["Mine"]


async def test_trouble_with_google(two, google, monkeypatch):
    a, b = two
    await sign_in(a)
    google.access.clear()  # the short pass ran out
    await a.app.sync.run()
    assert not a.app.sync.error
    google.fail = [(403, "storageQuotaExceeded")]
    await a.app.sync.run()
    assert "full" in a.app.sync.error
    google.access.clear()
    google.refresh.clear()
    await a.app.sync.run()
    assert a.app.sync.describe()["state"] == "again"
    await sign_in(a, "")
    assert a.app.sync.describe()["state"] == "on"  # the passphrase is still known
    monkeypatch.setattr(google, "grant", "openid email")
    url = await b.app.sync.sign_in("{title}: {text}")
    async with httpx.AsyncClient(follow_redirects=True) as c:
        assert "own folder" in (await c.get(url)).text
    assert b.app.sync.describe()["state"] == "out"


async def test_forgotten_passphrase_and_signing_out(two, google):
    a, b = two
    await a.app.memory.save("Dog", "Rex")
    await sign_in(a)
    await sign_in(b)
    await a.app.sync.rename("another good one")
    await b.app.memory.save("Cat", "Tom")
    await both(b, a)
    assert len(await a.app.db.all("SELECT * FROM memories")) == 2  # b goes on without the new one
    await a.app.sync.restart("a completely new one")
    await quiet(a.app)
    await b.app.sync.run()
    assert b.app.sync.describe()["state"] == "locked"
    await b.app.sync.unlock("a completely new one")
    await quiet(b.app)
    assert len(await b.app.db.all("SELECT * FROM memories")) == 2
    await b.app.sync.sign_out(True)
    assert not google.files and b.app.sync.describe()["state"] == "out" and not b.vault.has("sync") and not b.vault.has("sync-key")
    assert len(await b.app.db.all("SELECT * FROM memories")) == 2  # what is on the PC stays


async def test_a_big_chat(two, google):
    a, b = two
    import os
    await a.settle(await a.chat("one", id="thr_big"))
    m = (await a.messages("thr_big"))[1]
    await a.app.db.update("messages", m["id"], content=os.urandom(3_000_000).hex())
    await sign_in(a)
    await sign_in(b)
    assert len((await b.messages("thr_big"))[1]["content"]) == 6_000_000


async def test_backup_file(two):
    a, b = two
    await a.settle(await a.chat("Plan my trip", id="thr_trip", permission="bypass"))
    await a.app.memory.save("Dog", "Rex")
    a.vault.set("provider:openai", "sk-a")
    await b.app.save_settings({"general": {"permission": "bypass"}})
    async with await client(a) as c:
        path = (await c.post("/backup", json={"words": WORDS})).json()["path"]
    text = open(path, encoding="utf-8").read()
    assert "trip" not in text.replace("thr_trip", "") and '"keys"' not in text
    async with await client(b) as c:
        assert (await c.post("/backup/restore", json={"words": "wrong wrong wrong", "text": text})).json()["detail"] == "That passphrase does not fit."
        assert (await c.post("/backup/restore", json={"words": WORDS, "text": "{}"})).status_code == 400
        assert (await c.post("/backup/restore", json={"words": WORDS, "text": text})).json() == {"chats": 1, "memories": 1}
        assert (await c.post("/backup/restore", json={"words": WORDS, "text": text})).json() == {"chats": 1, "memories": 1}
    assert len(await b.messages("thr_trip")) == 2 and not b.vault.has("provider:openai")
    assert (await b.app.db.get("threads", "thr_trip"))["config"]["permission"] == "ask"


def test_the_phone_reads_the_same_lock():
    """The same numbers are checked in frontend/tests/sync.test.ts and on the phone."""
    assert locked.derive("Zäh ß 日本", b"0123456789abcdef", 100_000).hex() == "8fc32363d8ec99ffc7917036e8d89685c6d09e0729dfc8f45d6e147cae36692e"
