"""Hearing what the computer plays. The sounds are made up here and never played."""
import asyncio
import time

import numpy as np
import pytest

from omnihub import win
from omnihub.sound import HOP, RATE, Hearing
from .test_agent import call, script
from .test_omni_agent import HERE, until


def band(seconds, low, high, seed=0):
    n = int(seconds * RATE)
    f, s = np.fft.rfftfreq(n, 1 / RATE), np.fft.rfft(np.random.default_rng(seed).standard_normal(n))
    s[(f < low) | (f > high)] = 0
    x = np.fft.irfft(s, n)
    return x / np.std(x)


def stereo(x, left=1.0, right=1.0):
    return np.stack([x * left, x * right], 1).astype(np.float32)


def rumble(seconds=3, seed=1):
    return stereo(band(seconds, 60, 260, seed) * np.linspace(0.005, 0.15, int(seconds * RATE)))


def hiss(seed=2):
    return stereo(band(0.5, 5000, 9500, seed) * 0.1)


def quiet(seconds, seed=3):
    return stereo(band(seconds, 80, 3000, seed) * 0.004)


@pytest.fixture
def ear(tmp_path):
    now = [100.0]
    h = Hearing(tmp_path, clock=lambda: now[0])

    def play(x):
        x = x + quiet(len(x) / RATE + 0.01, len(x))[:len(x)]  # a game is never completely silent underneath
        for i in range(0, len(x), HOP):
            now[0] += HOP / RATE
            h.feed(x[i:i + HOP])
    h.play, h.now, h.log = play, now, []
    h.on_known = lambda name, about: h.log.append(name)
    return h


def test_a_sound_learned_once_is_known_again_also_after_a_restart(ear, tmp_path):
    ear.play(quiet(5)); ear.play(rumble()); ear.play(quiet(1))
    assert "low rumble" in ear.learn("Rush")
    ear.play(quiet(5, 4)); ear.log.clear()
    ear.play(hiss()); ear.play(quiet(3, 5))
    assert ear.log == []
    ear.play(rumble(seed=9) * 0.4)
    assert ear.log == ["Rush"]
    assert list(Hearing(tmp_path).known) == ["Rush"] and b"np" not in (tmp_path / "sounds.json").read_bytes()
    assert ear.forget("rush") and not ear.known


def test_silence_cannot_be_learned_and_its_own_voice_does_not_count(ear):
    ear.play(quiet(6))
    with pytest.raises(ValueError):
        ear.learn("Nothing")
    ear.deaf = ear.now[0] + 99
    ear.play(hiss()); ear.play(quiet(1))
    with pytest.raises(ValueError):
        ear.learn("Me", 3)


def test_being_told_that_it_was_wrong_helps(ear):
    ear.play(quiet(4)); ear.play(hiss()); ear.play(quiet(1)); ear.learn("Screech")
    ear.play(quiet(3)); ear.log.clear()
    other = stereo(band(0.5, 2800, 6500, 7) * 0.1)
    ear.play(other); ear.play(quiet(1))
    if ear.log:
        ear.learn("screech", 3, wrong=True)
        ear.play(quiet(3)); ear.log.clear(); ear.play(stereo(band(0.5, 2800, 6500, 8) * 0.1)); ear.play(quiet(1))
        assert ear.log == []
    ear.play(hiss(11))
    assert ear.log == ["Screech"]


def test_loudness_side_and_growing_louder(ear):
    ear.play(quiet(3))
    assert not ear.true({"louder_than": 40})
    ear.play(stereo(band(0.5, 100, 900) * 0.2, 1.0, 0.3))
    assert ear.true({"louder_than": 40}) and ear.true({"side": "left"}) and not ear.true({"side": "right"}) and ear.true({"rising": True})
    assert "more from the left" in ear.about(1)
    with pytest.raises(ValueError):
        ear.check({"name": "Nobody"})


async def test_a_known_sound_sets_off_the_prepared_keys_while_the_ai_thinks(kit, monkeypatch):
    app = await kit.boot()
    monkeypatch.setattr(win, "front", lambda: {"id": 7, "title": "Game", "program": "game.exe"})
    h, steps = app.hearing, []
    h.feed(quiet(4)); h.feed(rumble()); h.feed(quiet(1)); h.learn("Rush"); h.feed(quiet(2, 6))
    known = dict(h.known)
    gate = asyncio.Event()

    def reply(req):
        steps.append(str(req.messages[-1]))
        if len(steps) == 1:
            return call("on_sound", reactions=[{"when": {"name": "Rush"}, "do": [{"action": "key", "keys": "e"}], "note": "hide in the closet"}])
        if len(steps) == 2:
            return call("computer", actions=[{"action": "wait", "seconds": 30}, {"action": "key", "keys": "w"}])
        return "Done."
    kit.mock.script = reply
    h.known = known
    run = await kit.chat("play", **HERE)
    await until(lambda: len(steps) >= 2 and h.reflexes)
    kit.speaker.waiting.append(np.concatenate([quiet(1, 7), rumble(seed=12)]))
    t = time.monotonic()
    await until(lambda: ("key", "e", True) in kit.io.log)
    assert time.monotonic() - t < 1.5
    assert (await kit.settle(run, 5))["status"] == "done"
    assert "[sound" in steps[2] and "Rush" in steps[2] and "hide in the closet" in steps[2]
    assert ("key", "w", True) not in kit.io.log and not h.reflexes


async def test_a_reaction_stays_out_of_other_windows_and_cannot_type(kit, monkeypatch):
    app = await kit.boot(script(call("on_sound", reactions=[{"when": {"louder_than": 30}, "do": [{"action": "type", "text": "x"}]}]),
                                call("on_sound", reactions=[{"when": {"louder_than": 30}, "do": [{"action": "key", "keys": "e"}]}]),
                                call("computer", actions=[{"action": "wait", "seconds": 1}]), "ok"))
    front = [7]
    monkeypatch.setattr(win, "front", lambda: {"id": front[0], "title": "Game", "program": "game.exe"})
    run = await kit.chat("play", **HERE)
    await until(lambda: app.hearing.reflexes)
    front[0] = 8
    kit.speaker.waiting.append(rumble())
    await kit.settle(run, 8)
    assert "not type text" in str(kit.mock.requests[1].messages[-1]) and not [e for e in kit.io.log if e[0] == "key"]


async def test_moving_on_while_it_thinks(kit):
    await kit.boot(script(call("computer", actions=[{"action": "hold_key", "keys": "w", "seconds": 1.5}], go_on=True), call("computer", actions=[{"action": "key", "keys": "e"}]), "ok"))
    t = time.monotonic()
    run = await kit.chat("play", **HERE)
    await until(lambda: len(kit.mock.requests) == 2)
    assert time.monotonic() - t < 1.2 and "still moving" in str(kit.mock.requests[1].messages[-1])
    await kit.settle(run)
    keys = [e[1:] for e in kit.io.log if e[0] == "key"]
    assert keys == [("w", True), ("w", False), ("e", True), ("e", False)]


async def test_in_a_game_the_picture_goes_along_with_the_words(kit, monkeypatch):
    app = await kit.boot(script("ok"))
    await app.save_settings({"agent": {"ready": True}})
    monkeypatch.setattr(win, "captured", lambda: True)
    await kit.settle(await kit.chat("help me", **HERE))
    parts = kit.mock.requests[0].messages[-1]["parts"]
    assert parts[0]["text"] == "help me" and parts[-1]["type"] == "image"
    assert (await kit.messages())[0]["content"] == "help me"


@pytest.mark.skipif(not win.os.name == "nt", reason="Windows only")
async def test_teaching_by_voice_and_turning_it_off(kit):
    app = await kit.boot()
    await app.save_settings({"agent": {"ready": True}})
    one = app.quick._one
    assert one("That sound was Rush").args == {"name": "Rush", "how": "learn"} and one("remember this noise as the ambush").args["name"] == "Ambush"
    assert one("that was great") is None and one("that was rush") is None
    app.hearing.feed(quiet(4)); app.hearing.feed(hiss()); app.hearing.feed(quiet(1))
    assert "I'll know Screech" in (await app.quick.run("that sound was Screech"))["say"]
    assert one("that was screech").do == "sound" and one("that wasn't Screech").args["how"] == "wrong"
    await app.save_settings({"agent": {"hear": False}})
    assert one("that sound was Rush") is None


def babble(seconds, seed):
    """Like speech: bands that get louder and quieter, each in its own time."""
    r, n = np.random.default_rng(seed), int(seconds * RATE)
    at = np.linspace(0, 1, int(seconds * 7))
    return sum(band(seconds, lo, lo * 2, seed + k) * np.interp(np.linspace(0, 1, n), at, r.random(len(at)) ** 3) for k, lo in enumerate((150, 300, 600, 1200, 2400))) * 0.05


def test_the_pcs_own_sound_is_told_from_somebody_talking(ear):
    video, person = babble(4, 1), babble(2.4, 50)
    ear.play(quiet(3)); ear.play(stereo(video)); ear.play(quiet(0.4))
    low = lambda x: x[::3].astype(np.float32)  # what a microphone gives, at 16 kHz
    echo = low(video[int(1.6 * RATE):])
    assert ear.played(echo * 0.2 + low(quiet(2.4)[:, 0])[:len(echo)]) > 0.7
    assert ear.played(low(person)) < 0.5
    ear.play(np.zeros((8 * RATE, 2), np.float32))
    assert ear.played(echo) < 0.5
