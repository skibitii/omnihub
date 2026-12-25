"""Everyday jobs on the computer: windows, buttons, web pages, files, and work that was handed over."""
import asyncio
import time

import pytest

from omnihub import auto, tools, uia, web, win
from omnihub.computer import keys_of

from .test_agent import call, script
from .test_quick import HERE, Buttons

W = [{"id": 1, "title": "Discord tips - YouTube - Google Chrome", "program": "chrome"}, {"id": 2, "title": "#general - Discord", "program": "Discord"},
     {"id": 3, "title": "OmniHub plan - Google Chrome", "program": "chrome"}, {"id": 4, "title": "Letter - Word", "program": "WINWORD"}, {"id": 5, "title": "OmniHub", "program": "OmniHub"}]


@pytest.mark.parametrize("name,hit", [("discord", 2), ("Discord", 2), ("chrome", 1), ("google chrome", 1), ("youtube", 1), ("omnihub", 5), ("word", 4), ("letter", 4), ("omnihub plan", 3), ("photoshop", None), ("", None)])
def test_the_program_comes_before_a_title(name, hit):
    assert (win.pick(name, W) or {}).get("id") == hit


def item(id_, kind, name, area="", **more):
    return {"id": id_, "kind": kind, "name": name, "area": area, "off": False, "rect": (0, 0, 9, 9), **more}


def test_the_page_comes_first_and_bookmarks_do_not_fill_the_list():
    marks = [item(i, "button", f"Bookmark {i}", "tool bar 'Bookmarks'") for i in range(100, 160)]
    out = uia.listing([item(1, "tab", "Shop", on=True), item(2, "field", "Address", "tool bar"), *marks, item(3, "button", "Buy", "page"), item(4, "button", "Keep", "dialog 'Cookies'")], "chrome").splitlines()
    assert out[0].startswith("Dialog") and out.index("[3] button 'Buy'") < out.index("[1] tab 'Shop', on")
    assert sum("Bookmark " in x for x in out) == uia.BAR and any("38 more here" in x for x in out)


def test_long_pages_keep_their_buttons():
    out = uia.listing([item(i, "text", f"words {i}", "page") for i in range(400)] + [item(900, "button", "Next", "page")], "chrome")
    assert "[900] button 'Next'" in out and out.count("\n") <= uia.LIMIT + 2


def test_equal_buttons_can_be_told_apart():
    top = {"name": "", "type": 50033, "up": None, "kids": []}
    node = lambda: {"name": "Add", "type": 50000, "up": top, "kids": []}
    page = [item(1, "text", "Blue kettle", "page", heading=True), item(2, "text", "boils water quickly", "page"), item(3, "button", "Add", "page", node=node()),
            item(4, "text", "Red lamp", "page", heading=True), item(5, "button", "Add", "page", node=node())]
    uia.tell_apart(page)
    assert [x.get("near") for x in page if x["kind"] == "button"] == ["Blue kettle", "Red lamp"]
    assert [x["id"] for x in uia.matching(page, "add lamp")] == [5]
    tabs = [item(1, "tab", "Mail", rect=(0, 0, 100, 20)), item(2, "button", "Close", rect=(80, 5, 90, 15), node=node()), item(3, "tab", "News", rect=(100, 0, 200, 20)), item(4, "button", "Close", rect=(180, 5, 190, 15), node=node())]
    uia.tell_apart(tabs)
    assert [x.get("in") for x in tabs if x["kind"] == "button"] == ["Mail", "News"]


def test_a_paragraph_is_one_line():
    parts = [item(1, "text", "A kettle that is", prose=7), item(2, "link", "blue", prose=7), item(3, "text", ", and quick", prose=7)]
    out = uia.paragraphs(parts)
    assert out[0]["name"] == "A kettle that is blue, and quick" and out[1]["kind"] == "link"


@pytest.mark.parametrize("act", [{"id": 1, "do": "double"}, {"id": 2, "do": "choose", "text": "Delete"}])
async def test_other_ways_to_send_or_delete_also_wait(kit, act):
    app = await kit.boot(script(call("use_controls", actions=[act]), "ok"))
    app.controls = Buttons()
    await app.save_settings({"agent": {"ready": True}})
    run = await kit.chat("do it", **HERE)
    ask = await kit.approval()
    app.approvals.answer(ask["id"], "deny")
    await kit.settle(run)
    assert not app.controls.used


async def test_handed_over_work_can_be_taken_back(kit):
    app = await kit.boot(script(call("hand_over", title="A game", request="Make a game"), "The team is on it."))
    await app.save_settings({"agent": {"ready": True}})
    assert app.quick._one("never mind") is None  # nothing was handed over
    chat = {"id": "thr_team", "title": "A game", "kind": "chat", "workspace_id": None, "archived": 0, "created": 1, "updated": time.time(), "config": {"from": "agent"}}
    await app.db.insert("threads", **chat)
    stopped = []

    class Busy:
        id, thread_id, kind, lease = "run_team", "thr_team", "auto", None

    async def stop(id_, why=""):
        stopped.append(id_)
        app.runs.active.pop(id_, None)
        return True
    app.runs.stop = stop
    app.runs.active["run_team"] = Busy()
    t = type("T", (), {"app": app})()
    assert "'A game'" in (await tools.team(t, {})).content[0]["text"]
    app.quick.gave = (time.time(), "thr_team")
    assert (await app.quick.run("Ignore all what I just said, please."))["say"] == "Okay, I stopped the team." and stopped == ["run_team"]
    app.runs.active["run_team"] = Busy()
    assert "Stopped" in (await tools.team(t, {"do": "stop"})).content[0]["text"] and stopped == ["run_team"] * 2


@pytest.mark.parametrize("text,works", [("Improve the agent's general use and make it work on phones", True), ("Work on the menu and update the colors", True), ("How do I make an app?", False), ("Write a poem about how to make tea", False), ("What changed?", False)])
async def test_somebody_who_only_writes_gets_no_work(kit, text, works):
    app = await kit.boot(script("ok"))
    run = type("R", (), {"kind": "auto", "config": {}, "state": {}, "id": "r", "thread": {}})()
    plan = auto.Plan(kind="answer", summary="", steps=[auto.Step(title="Answer", role="messenger", task="Answer.")])
    out = await app.auto.check(run, plan, text, False)
    role = next(r for r in app.settings["roles"] if r["id"] == out["steps"][0]["role"])
    assert (out["kind"] == "team" and role["tools"] == "all") is works


def test_pages_become_plain_text():
    title, text = web.readable("<html><head><title>My  page</title><style>x{}</style></head><body><nav>Menu</nav><h1>Hello</h1><script>bad()</script><p>One &amp; two</p><table><tr><td>a</td><td>b</td></tr></table></body>")
    assert title == "My page" and text == "Hello\nOne & two\n| a | b"
    assert web.around("a\nb flash\nflash light\nd\ne\nf", "flash light", 99) == "b flash\nflash light\nd\ne"


@pytest.mark.parametrize("url", ["http://127.0.0.1:8000/", "http://localhost/x", "http://192.168.1.1", "http://169.254.169.254/latest", "file:///c:/x", "http://[::1]/"])
async def test_only_the_open_web_is_read(url):
    with pytest.raises(ValueError):
        await web.read(url)


async def test_programs_are_not_opened_as_files(kit, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(tools.os, "startfile", opened.append, raising=False)
    for n in ("a.exe", "b.bat", "c.lnk", "d.PS1", "e.txt"):
        (tmp_path / n).write_text("x")
        r = await tools.files(type("T", (), {"lease": None})(), {"open": str(tmp_path / n)})
        assert r.is_error is (n != "e.txt")
    assert (await tools.files(None, {"open": "\\\\server\\share\\x.txt"})).is_error and len(opened) == 1


def test_own_files_are_found_newest_first(tmp_path, monkeypatch):
    import os
    monkeypatch.setattr(tools, "own_folders", lambda: [tmp_path])
    (tmp_path / "sub").mkdir()
    for i, n in enumerate(("Resume 2024.pdf", "sub/resume 2026.docx", "resume.png", "notes.txt")):
        (tmp_path / n).write_text("x")
        os.utime(tmp_path / n, (1e9 + i, 1e9 + i))
    assert [p.name for p in tools.search_files("resume", "document", 0)[0]] == ["resume 2026.docx", "Resume 2024.pdf"]


def test_mouse_buttons_can_be_held_like_keys():
    assert all(keys_of(k) == ["mouse_left"] for k in ("lmb", "mouse1", "left_click", "mouse_left", "Left Mouse", "mouse left", "leftclick"))
    assert keys_of("rmb") == ["mouse_right"] and keys_of("left") == ["left"] and keys_of("w+mouse_left") == ["w", "mouse_left"]


async def test_holding_the_mouse_reaches_the_mouse(kit):
    app = await kit.boot(script(call("screenshot"), call("computer", actions=[{"action": "hold_key", "keys": "lmb", "seconds": 0.05}]), "ok"))
    await app.save_settings({"agent": {"ready": True}})
    assert (await kit.settle(await kit.chat("mine that", **HERE)))["status"] == "done"
    assert [x[1:] for x in kit.io.log if x[0] == "button"] == [("left", True), ("left", False)]


@pytest.mark.parametrize("first", [[{"action": "move", "x": 10, "y": 10}], []])
async def test_holding_the_mouse_on_delete_asks_too(kit, first):
    app = await kit.boot(script(call("screenshot"), call("computer", actions=[*first, {"action": "hold_key", "keys": "mouse_left", "seconds": 0.05}]), "ok"))
    app.controls = type("Page", (Buttons,), {"stops": lambda self, x, y: "Delete"})()
    await app.save_settings({"agent": {"ready": True}})
    run = await kit.chat("clean up", **HERE)
    ask = await kit.approval()
    assert ask["args"] == {"button": "Delete"} and not [x for x in kit.io.log if x[0] == "button"]
    app.approvals.answer(ask["id"], "deny")
    await kit.settle(run)
