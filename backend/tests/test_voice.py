"""Listening, the helper's name, timers and handing work to the team."""
import asyncio
import json
import time
import wave
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from omnihub import voice
from omnihub.server import create
from omnihub.voice import Ears, Listener, called, tidy
from .test_agent import call, script

HERE = {"mode": "overlay", "role": "omni"}


@pytest.mark.parametrize("text, names, rest", [
    ("Hey Jarvis, open the calendar.", ["Jarvis"], "open the calendar."),
    ("Hey Omni Agent, set a timer", ["Omni", "Omni Agent"], "set a timer"),
    ("Hey Omni, set a timer", ["Omni", "Omni Agent"], "set a timer"),
    ("Hey Jarvis.", ["Jarvis"], ""),
    ("I think we should have pasta tonight", ["Jarvis"], None),
])
def test_name(text, names, rest):
    got = called(text, names)
    assert (got is None) if rest is None else got.strip(" ,") == rest


def test_repeats_are_tidied():
    assert tidy("open the calendar open the calendar open the calendar") == "open the calendar"
    assert tidy("no no, that is fine") == "no no, that is fine"


def sound(seconds: float) -> bytes:
    return b"\0" * (int(16000 * seconds) * 2)


@pytest.mark.skipif(not (voice.BUILT_IN / "en").exists(), reason="the speech model is not here")
def test_hears_real_speech(tmp_path):
    with wave.open(str(Path(__file__).parent / "hey_jarvis.wav")) as w:
        pcm = w.readframes(w.getnframes()) + sound(1.5)
    ears = Ears(tmp_path)
    ears.load("en")
    heard = {}
    for mode, name in (("name", "Jarvis"), ("name", "Friday"), ("type", "Jarvis")):
        ear, got = Listener(ears, mode, [name]), []
        for i in range(0, len(pcm), 3200):
            got += ear.feed(pcm[i:i + 3200])
        heard[mode, name] = [e.get("text", e["type"]) for e in got if e["type"] in ("said", "wake")]
    assert heard["name", "Jarvis"][0] == "wake" and "calendar" in heard["name", "Jarvis"][-1].lower()
    assert heard["name", "Friday"] == []
    assert "jarvis" in heard["type", "Jarvis"][-1].lower()


async def test_microphone_needs_the_token(kit):
    app = await kit.boot()
    client = TestClient(create(app))
    with client.websocket_connect("/voice") as s:
        s.send_json({"token": "wrong", "mode": "talk"})
        assert s.receive()["type"] == "websocket.close"


async def test_timer_rings_and_survives_a_restart(kit):
    app = await kit.boot(script(call("set_timer", seconds=1, label="Tea"), "Running."))
    run = await kit.chat("one second for the tea", **HERE)
    assert (await kit.settle(run))["status"] == "done"
    assert json.loads(app.timers.file.read_text("utf-8"))[0]["label"] == "Tea"
    async with asyncio.timeout(4):
        while not app.timers.list[0]["done"]:
            await asyncio.sleep(0.05)
    long = app.timers.add(500, "Later")
    from omnihub.timers import Timers
    again = Timers(app)
    again.start()
    assert [t["id"] for t in again.list] == [long["id"]]
    assert app.timers.remove(long["id"]) and not app.timers.remove("nothing")


async def test_making_something_goes_to_the_team(kit, monkeypatch):
    app = await kit.boot(script(call("hand_over", title="Tip app", request="Make me a tip app"), "The team is on it."))
    seen, send = [], app.runs.send

    async def catch(thread, text, images, *a, **k):
        if thread == "t1":
            return await send(thread, text, images, *a, **k)
        seen.append((thread, text))
    monkeypatch.setattr(app.runs, "send", catch)
    run = await kit.chat("make me a tip app", **HERE)
    assert (await kit.settle(run))["status"] == "done"
    (thread, text), = seen
    row = await app.db.get("threads", thread)
    assert text == "Make me a tip app" and row["kind"] == "chat" and row["config"]["mode"] == "auto"


async def test_talking_leaves_the_screen_alone(kit):
    app = await kit.boot(script("I'm good. What do you want to do?"))
    run = await kit.chat("hello, how are you?", **HERE)
    assert (await kit.settle(run))["status"] == "done"
    assert not app.desktop._leases and not kit.io.log
    names = {t.name for t in kit.mock.requests[-1].tools}
    assert {"open_url", "open_app", "set_timer", "hand_over", "computer"} <= names and not {"write_file", "edit_file"} & names


async def test_settings_are_checked(kit):
    app = await kit.boot()
    for bad in ({"agent": {"name": " "}}, {"agent": {"name": "x" * 31}}, {"voice": {"language": "xx"}}):
        with pytest.raises(ValueError):
            await app.save_settings(bad)
    await app.save_settings({"agent": {"name": "Jarvis"}, "voice": {"on": True}})
    assert app.settings["voice"]["call"] and app.settings["agent"]["speed"] == "balanced"


@pytest.mark.parametrize("text,seconds,waits", [
    ("Open Steam.", 1.2, False), ("What is that?", 1.0, False), ("Go left.", 0.8, False), ("Yes.", 0.5, False), ("Zoom in.", 0.8, False), ("Look at this.", 1.0, False),
    ("Make the.", 1.0, True), ("Agent so basically", 1.5, True), ("And then after we get that fully working,", 2.5, True), ("After we get that working", 2.0, True), ("When does the store open?", 2.0, False),
    ("If I say stop, stop.", 2.0, False), ("I want you to look at my second screen and tell me what you see there.", 5.0, True), ("Hey, once this is done", 1.5, True)])
def test_thinking_is_not_the_end(text, seconds, waits):
    assert (voice.patience(text, seconds) > 0) is waits


def test_during_a_call_the_name_comes_first():
    from pathlib import Path
    ears = voice.Ears(Path("nowhere"))
    said = {"now": ""}
    ears.hear = lambda s: said["now"]
    ear = voice.Listener(ears, "talk", ["Jarvis"], detector=object())
    ear.know_me = False
    ear.vad = type("V", (), {"empty": lambda s: True})()
    now = [100.0]
    ear.clock = lambda: now[0]

    def say(text):
        import numpy as np
        said["now"], ear.shown, ear.woke, ear.named = text, "", False, False
        ear.live = [np.full(16000, 0.1, np.float32)]
        return [e["text"] for e in ear._end() if e["type"] == "said"]
    assert say("Write a letter to my boss.") == ["Write a letter to my boss."]
    ear.shared = lambda: "Claude"
    assert say("Write a letter to my boss.") == []
    assert say("Hey Jarvis, open Steam.") == ["open Steam."]
    assert say("And the calendar.") == ["And the calendar."]  # right after it, no name is needed
    now[0] += 20
    assert say("Write a letter to my boss.") == []
    assert say("Stop.") == ["Stop."]  # this always works


def test_asleep_only_the_name_counts():
    """After "stop listening" the box listens in the mode "name", also while it is open."""
    from pathlib import Path
    import numpy as np
    ears = voice.Ears(Path("nowhere"))
    said = {"now": ""}
    ears.hear = lambda s: said["now"]
    ear = voice.Listener(ears, "talk", ["Jarvis"], detector=object())
    ear.know_me = False
    ear.vad = type("V", (), {"empty": lambda s: True})()

    def say(text):
        said["now"], ear.shown, ear.woke, ear.named = text, "", False, False
        ear.live = [np.full(16000, 0.1, np.float32)]
        return [(e["type"], e.get("text")) for e in ear._end()]
    assert say("Stop listening to me.") == [("said", "Stop listening to me.")]
    ear.mode = "name"
    for t in ("Write a letter to my boss.", "Stop.", "I told Jarvis about it yesterday."):
        assert say(t) == []
    assert ("said", "open Steam.") in say("Hey Jarvis, open Steam.")
    assert ("name", None) in say("Jarvis.")
