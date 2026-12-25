import asyncio
import threading
import time

import pytest

from omnihub.computer import Desktop, Killed, fit, keys_of
from .test_agent import call, script


async def test_click_points_scale_to_the_real_screen(kit):
    await kit.boot(script(call("screenshot"), call("computer", actions=[{"action": "click", "x": 100, "y": 50}]), "ok"))
    assert (await kit.settle(await kit.chat(mode="computer")))["status"] == "done"
    w, _ = fit(1920, 1080, 1456)
    move = next(e for e in kit.io.log if e[0] == "move")
    assert abs(move[1] - 100 * 1920 / w) <= 1
    img = next(c for c in kit.mock.requests[1].messages[-1]["parts"][0]["content"] if c["type"] == "image")
    assert img["media_type"] == "image/jpeg"


async def test_mouse_control_asks_first_unless_bypassed(kit):
    app = await kit.boot(script(call("screenshot"), call("computer", actions=[{"action": "key", "keys": "a"}]), "ok"))
    run = await kit.chat(mode="computer", permission="risky")
    ask = await kit.approval()
    assert ask["tool"] == "computer" and not [e for e in kit.io.log if e[0] == "key"]
    app.approvals.answer(ask["id"], "allow")
    await kit.settle(run)
    assert ("key", "a", True) in kit.io.log


async def test_kill_stops_input_at_once_and_lets_go(kit):
    app = await kit.boot(script(call("screenshot"), call("computer", actions=[{"action": "hold_key", "keys": "w", "seconds": 20}, {"action": "type", "text": "never"}]), "ok"))
    run = await kit.chat(mode="overlay")
    while ("key", "w", True) not in kit.io.log:
        await asyncio.sleep(0.01)
    t = time.monotonic()
    threading.Thread(target=app.desktop.kill).start()
    row = await kit.settle(run, 5)
    assert time.monotonic() - t < 1.5
    assert row["status"] == "stopped" and ("key", "w", False) in kit.io.log and not [e for e in kit.io.log if e[0] == "text"]
    assert app.desktop.active == []


async def test_hotkey_triggers_the_kill(kit):
    d = Desktop(kit.io)
    d.set_hotkeys(["ctrl+shift+esc", "f9"])
    for combo in (["ctrl", "shift", "esc"], ["f9"]):
        lease = d.acquire("r")
        for k in combo:
            d.key_event(k, True)
        assert lease.dead.wait(2)
        with pytest.raises(Killed):
            await d.act(lease, [{"action": "key", "keys": "a"}])
    assert kit.io.log == []


async def test_mouse_corner_is_a_kill_switch(kit):
    d = Desktop(kit.io)
    lease = d.acquire("r")
    kit.io.at_corner = True
    with pytest.raises(Killed):
        await d.act(lease, [{"action": "key", "keys": "a"}])


async def test_one_run_controls_the_computer_at_a_time(kit):
    d = Desktop(kit.io)
    d.acquire("a")
    with pytest.raises(RuntimeError):
        d.acquire("b")


async def test_points_outside_the_screen_are_refused(kit):
    await kit.boot(script(call("screenshot"), call("computer", actions=[{"action": "click", "x": 9999, "y": 5}]), "ok"))
    await kit.settle(await kit.chat(mode="computer"))
    assert "outside the screenshot" in str(kit.mock.requests[-1].messages[-1]) and not [e for e in kit.io.log if e[0] == "button"]


async def test_watch_sees_a_change(kit):
    d = Desktop(kit.io)
    lease = d.acquire("r")
    asyncio.get_running_loop().call_later(0.2, lambda: setattr(kit.io, "color", 200))
    assert await d.watch(lease, 5, 20) is True
    assert await d.watch(lease, 0.2, 20) is False


async def test_old_screenshots_are_dropped(kit):
    n = iter(range(26))
    await kit.boot(lambda req: call("screenshot") if next(n) < 24 else "ok")
    await kit.settle(await kit.chat(mode="overlay"))
    assert str(kit.mock.requests[-1].messages).count("'image/jpeg'") <= 21


def test_key_names():
    assert keys_of("Ctrl+Shift+Escape") == ["ctrl", "shift", "esc"] and keys_of("ctrl++") == ["ctrl", "+"] and keys_of("+") == ["+"]
