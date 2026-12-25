"""Omni Agent: talking to it while it works, taking the mouse back, quick reactions and pointing."""
import asyncio
import threading
import time

import pytest
from PIL import Image

from omnihub.computer import Desktop, Killed
from .test_agent import call, script

HERE = {"mode": "overlay", "role": "omni"}


async def until(test, seconds=5):
    async with asyncio.timeout(seconds):
        while not test():
            await asyncio.sleep(0.01)


async def test_what_you_say_while_it_works_reaches_it_at_once(kit):
    app = await kit.boot(script(call("screenshot"), call("computer", actions=[{"action": "wait", "seconds": 30}, {"action": "type", "text": "never"}]), "Changed.", "\u2026"))
    run = await kit.chat("open the paint app", **HERE)
    await until(lambda: any("computer" == p.get("name") for t in app.live for p in t.parts))
    t = time.monotonic()
    assert await app.runs.send("t1", "use red instead", []) == run
    assert (await kit.settle(run, 5))["status"] == "done" and time.monotonic() - t < 3
    code, last = kit.mock.requests[-1].system.split("starts with [user ")[1][:6], str(kit.mock.requests[-2].messages[-1])
    assert f"[user {code}] use red instead" in last and "Stopped early" in last
    assert not [e for e in kit.io.log if e[0] == "text"]
    assert [m["content"] for m in await kit.messages() if m["kind"] == "user"] == ["open the paint app", "use red instead"]
    assert [m["content"] for m in await kit.messages() if m["kind"] == "assistant" and m["status"] != "replaced"] == ["Changed."]  # asked once whether it was finished, and nobody sees that


async def test_said_after_the_last_step_starts_another_turn(kit):
    app = await kit.boot()
    asked = []

    def reply(req):
        asked.append(str(req.messages))
        if len(asked) == 1:
            next(iter(app.runs.active.values())).say([{"type": "text", "text": "x"}])
            return "First."
        return "Second."
    kit.mock.script = reply
    assert (await kit.settle(await kit.chat("one", **HERE)))["status"] == "done" and len(asked) == 2


async def test_your_ok_covers_the_steps_but_not_wiping_commands(kit):
    app = await kit.boot(script(call("screenshot"), call("computer", actions=[{"action": "key", "keys": "a"}]), "ok"))
    await app.save_settings({"agent": {"ready": True, "instructions": "Use Firefox."}})
    assert (await kit.settle(await kit.chat(permission="ask", **HERE)))["status"] == "done"
    assert ("key", "a", True) in kit.io.log and "Use Firefox." in kit.mock.requests[0].system


async def test_without_your_ok_it_asks(kit):
    app = await kit.boot(script(call("screenshot"), call("computer", actions=[{"action": "key", "keys": "a"}]), "ok"))
    run = await kit.chat(permission="risky", **HERE)
    ask = await kit.approval()
    assert ask["tool"] == "computer" and not [e for e in kit.io.log if e[0] == "key"]
    app.approvals.answer(ask["id"], "allow")
    await kit.settle(run)


def polite(kit):
    d = Desktop(kit.io)
    d.delay, seen = 0, []
    d.on_user = seen.append
    return d, d.acquire("r", polite=True), seen


async def test_moving_the_mouse_pauses_it_and_letting_go_resumes_it(kit):
    d, lease, seen = polite(kit)
    d.user_moved(10, 10)
    d.user_moved(12, 11)
    assert not d.held  # a bumped desk
    d.user_moved(200, 90)
    assert d.held
    job = asyncio.create_task(d.act(lease, [{"action": "key", "keys": "a"}]))
    await asyncio.sleep(0.4)
    assert seen == [True] and kit.io.log == []
    await asyncio.wait_for(job, 3)
    assert seen == [True, False] and ("key", "a", True) in kit.io.log


async def test_taking_over_lets_go_of_held_keys(kit):
    d, lease, _ = polite(kit)
    job = asyncio.create_task(d.act(lease, [{"action": "hold_key", "keys": "w", "seconds": 30}]))
    await until(lambda: ("key", "w", True) in kit.io.log)
    d.key_event("a", True)
    await asyncio.wait_for(job, 1)
    assert ("key", "w", False) in kit.io.log


async def test_escape_twice_stops_it(kit):
    d, lease, _ = polite(kit)
    d.key_event("esc", True)
    d.key_event("x", True)
    d.key_event("esc", True)
    assert not lease.dead.wait(0.1)
    d.key_event("esc", True)
    assert lease.dead.wait(2)


async def test_it_waits_while_you_write_to_it(kit):
    d, lease, _ = polite(kit)
    d.hold(20)
    job = asyncio.create_task(d.act(lease, [{"action": "key", "keys": "a"}]))
    await asyncio.sleep(0.2)
    assert not job.done()
    d.hold(0)
    await asyncio.wait_for(job, 1)


def picture(kit, box=None):
    img = Image.new("RGB", (1920, 1080), "#ffffff")
    if box:
        img.paste("#303030", box)
    kit.io.grab = lambda monitor: (img, 0, 0)


async def test_react_presses_when_the_colour_shows_up(kit):
    d, lease, _ = polite(kit)
    picture(kit)
    await d.screenshot(lease)
    rule = {"when": {"x": 100, "y": 100, "width": 50, "height": 50, "color": "#303030"}, "do": [{"action": "key", "keys": "space"}], "every": 5}
    why, fired = await d.react(lease, [rule], 0.5)
    assert fired == [0] and "time was up" in why
    threading.Timer(0.3, picture, (kit, (0, 0, 400, 400))).start()
    t = time.monotonic()
    why, fired = await d.react(lease, [rule], 5, {"x": 100, "y": 100, "width": 50, "height": 50})
    assert time.monotonic() - t < 2 and "stop condition" in why
    _, fired = await d.react(lease, [rule], 0.5)
    assert fired == [1] and ("key", "space", True) in kit.io.log


async def test_react_can_be_stopped(kit):
    d, lease, _ = polite(kit)
    picture(kit)
    await d.screenshot(lease)
    job = asyncio.create_task(d.react(lease, [{"do": [{"action": "press", "keys": "w"}], "every": 1}], 60))
    await until(lambda: ("key", "w", True) in kit.io.log)
    d.kill()
    with pytest.raises(Killed):
        await asyncio.wait_for(job, 1)
    assert ("key", "w", False) in kit.io.log


async def test_it_points_things_out_and_zooms(kit):
    app = await kit.boot(script(call("screenshot"), call("screenshot", zoom={"x": 0, "y": 0, "width": 200, "height": 100}),
                                call("show_on_screen", marks=[{"kind": "arrow", "x": 0, "y": 0, "to_x": 640, "to_y": 360, "text": "Here"}]), "There it is."))
    await kit.settle(await kit.chat(**HERE))
    seen = []
    while not kit.events.empty():
        seen.append(kit.events.get_nowait())
    mark = next(e for e in seen if e["type"] == "agent.marks")["marks"][0]
    assert mark["text"] == "Here" and mark["x"] == 0 and 0.45 < mark["to_x"] < 0.55
    begin = next(e for e in seen if e["type"] == "computer.begin")
    assert begin["agent"] and begin["screen"] == [0, 0, 1920, 1080]
    assert app.desktop.active == []
