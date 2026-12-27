"""Writing to the AIs of a PC from another device of the same person."""
import asyncio
import base64
import secrets

import pytest

from omnihub import far
from .test_agent import call, script
from .test_sync import google, quiet, sign_in, two  # noqa: F401


@pytest.fixture
async def pair(google, two, monkeypatch):  # noqa: F811
    """a takes messages, b writes to it. Nobody looks by themselves: go() does."""
    for k, v in {"LISTEN": 9999, "NEAR": 9999, "STEP": .02}.items():
        monkeypatch.setattr(far, k, v)
    a, b = two
    for k in two:  # only the pretend AI, never a real one that this computer happens to have
        k.mock.id, k.mock.name, k.mock.kind = "alpha", "Alpha", "cloud"
        k.app.registry.builtin.clear()
        k.app.registry.builtin["alpha"] = k.mock
    await sign_in(a)
    await sign_in(b)
    await a.app.sync.far.allow(True)
    await quiet(a.app)
    await b.app.sync.run()
    yield a, b, google


def seen(k, thread="thr_x"):
    return k.app.sync.describe()["far"].get(thread)


async def go(a, b, until, seconds=15):
    async with asyncio.timeout(seconds):
        while not until():
            await a.app.sync.far.look()
            await b.app.sync.far.look()
            await asyncio.sleep(.02)


async def write(b, text="Make a tea timer", thread="thr_x", **config):
    d = b.app.sync.describe()
    await b.app.sync.far.send(d["pcs"][0]["id"], thread, text, [], text, {"mode": "chat", "role": "architect", **config})


async def test_a_message_is_worked_on_there(pair):
    a, b, g = pair
    a.app.settings["general"]["permission"] = "auto"
    assert len(b.app.sync.describe()["pcs"]) == 1 and not a.app.sync.describe()["pcs"]
    await write(b, permission="bypass", model="evil/model")
    assert seen(b)["state"] == "sending"
    assert not any("tea" in f["text"] for f in g.files.values())
    await go(a, b, lambda: not seen(b))
    t = await a.app.db.get("threads", "thr_x")
    assert t["config"]["permission"] == "auto" and t["config"]["model"] == "auto" and t["title"] == "Make a tea timer"
    texts = [m["content"] for m in await b.messages("thr_x")]
    assert texts[0] == "Make a tea timer" and len(texts) == 2
    there = (await b.app.db.get("threads", "thr_x"))["config"]
    assert there["home"]["id"] == a.app.sync.far.me and there["home"]["kind"] == "pc"
    assert not any(n.startswith(("ask_", "ans_")) for n in g.names())
    await write(b, "And a second one")  # the same chat goes on
    await go(a, b, lambda: not seen(b))
    assert [m["content"] for m in await b.messages("thr_x") if m["kind"] == "user"] == ["Make a tea timer", "And a second one"]


async def test_a_pc_that_is_off(pair, monkeypatch):
    a, b, g = pair
    await write(b)
    monkeypatch.setattr(far, "GIVE_UP", 0)
    await asyncio.sleep(.01)
    await b.app.sync.far.look()
    assert seen(b)["state"] == "off" and not any(n.startswith("ask_") for n in g.names())
    await a.app.sync.far.look()  # it is switched on later: nothing happens any more
    await asyncio.sleep(.1)
    assert not await a.app.db.get("threads", "thr_x")
    await b.app.sync.far.tell("thr_x", "forget")
    assert not seen(b)


async def test_an_old_message_is_not_done(pair):
    a, b, g = pair
    g.older = 600
    await write(b)
    await a.app.sync.far.look()
    await asyncio.sleep(.1)
    assert not await a.app.db.get("threads", "thr_x") and any(n.startswith("ask_") for n in g.names())


async def test_only_with_permission_and_only_once(pair):
    a, b, g = pair
    await write(b)
    ask = next(dict(f) for f in g.files.values() if f["name"].startswith("ask_"))
    await go(a, b, lambda: not seen(b))
    g.files["again"] = {**ask, "id": "again"}  # somebody puts the same letter back
    await a.app.sync.far.look()
    await asyncio.sleep(.1)
    assert len([m for m in await a.messages("thr_x") if m["kind"] == "user"]) == 1
    g.files["forged"] = {**ask, "id": "forged", "name": "ask_" + "0" * 16}
    await a.app.sync.far.look()
    assert len([m for m in await a.messages("thr_x") if m["kind"] == "user"]) == 1
    known = dict(b.app.sync.far.pcs)
    await a.app.sync.far.allow(False)
    await quiet(a.app)
    assert not any(n.startswith("dev_") for n in g.names())
    b.app.sync.far.pcs = known
    await write(b, thread="thr_y")  # b has not heard of it yet
    await a.app.sync.far.look()
    await asyncio.sleep(.1)
    assert not await a.app.db.get("threads", "thr_y")
    await b.app.sync.run()
    assert not b.app.sync.describe()["pcs"]
    with pytest.raises(ValueError):
        await b.app.sync.far.send(next(iter(known)), "thr_x", "hello", [], "hello", {})


async def test_a_question_reaches_the_other_device(pair):
    a, b, _ = pair
    a.app.settings["general"]["permission"] = "ask"
    turns = iter([call("write_file", path="tea.txt", content="green"), "Done."])
    a.mock.script = lambda r: next(turns)
    await write(b)
    await go(a, b, lambda: (seen(b) or {}).get("state") == "question")
    q = seen(b)["question"]
    assert q["kind"] == "approval" and q["tool"] == "write_file" and not (a.workspace / "tea.txt").exists()
    await b.app.sync.far.tell("thr_x", "answer", id=q["id"], kind="approval", action="allow", text="")
    await go(a, b, lambda: not seen(b))
    assert (a.workspace / "tea.txt").read_text() == "green" and (await b.messages("thr_x"))[-1]["content"].strip() == "Done."


async def test_signing_out_ends_it(pair):
    a, b, g = pair
    await a.app.sync.sign_out(False)
    assert not a.app.sync.describe()["remote"] and not any(n.startswith("dev_") for n in g.names())
    await b.app.sync.run()
    assert not b.app.sync.describe()["pcs"]


async def test_a_finished_app_is_fetched_from_the_pc_that_made_it(pair):
    a, b, _ = pair
    a.app.settings["general"]["permission"] = "bypass"
    a.mock.script = script(call("write_file", path="tea/index.html", content="<h1>Tea</h1>"), call("build_apk", folder="tea", name="Tea"), "Done.")
    await write(b)
    await go(a, b, lambda: not b.app.sync.describe()["far"])
    file = next(p["file"] for m in await a.messages("thr_x") for p in m["parts"] if p.get("file"))
    assert file["on"] == a.app.sync.far.me

    async def fetch(path):
        far = b.app.sync.far
        id_, to = secrets.token_hex(8), a.app.sync.far.me
        await far._post(f"ask_{id_}", to, {"what": "file", "to": to, "from": far.me, "thread": "thr_x", "path": path})
        for _ in range(100):
            await a.app.sync.far.look()
            for f in (await b.app.sync.drive.post(far.me))[0]:
                if f["name"] == f"ans_{id_}" and (got := await far._open(f)) and got["state"] != "working":
                    return got
            await asyncio.sleep(.05)
    got = await fetch(file["path"])
    assert got["state"] == "file" and base64.b64decode(got["data"])[:2] == b"PK"
    assert (await fetch("tea/index.html"))["state"] == "error"  # only what was handed over in this chat
