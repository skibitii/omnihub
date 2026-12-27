"""Wishes done without an AI, learned routines, buttons by name, and the last word before something is sent."""
import asyncio
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from omnihub import quick, routines, tools, uia, voice, win
from omnihub.quick import Quick, clock_time, match_app
from omnihub.voice import RATE, Listener
from .test_agent import call, script

APPS = [{"Name": n, "AppID": n} for n in ("Steam", "Steam Support Center", "Google Chrome", "Calculator", "Spotify", "File Explorer", "Discord", "Minecraft Launcher", "Paint", "Paint 3D", "Word")]
HERE = {"mode": "overlay", "role": "omni"}


@pytest.fixture
def q(monkeypatch):
    monkeypatch.setattr(tools, "_apps", (9e12, APPS))
    app = SimpleNamespace(routines=SimpleNamespace(named=lambda n: {"id": "r1", "name": "Movie time"} if n == "movie time" else None),
                          settings={"agent": {"ready": True, "hear": False}}, runs=SimpleNamespace(active={}))
    return Quick(app)


@pytest.mark.parametrize("text, do, args", [
    ("Open Steam.", "app", {"name": "Steam"}), ("Can you please open Chrome for me?", "app", {"name": "Google Chrome"}), ("launch minecraft", "app", {"name": "Minecraft Launcher"}),
    ("open spotify", "app", {"name": "Spotify"}), ("Open YouTube.", "site", {"url": "https://www.youtube.com"}), ("Open my calendar.", "site", {"url": "https://calendar.google.com"}),
    ("Go to Amazon and go to my basket", "site", {"url": quick.SITES["amazon basket"]}), ("open example.com", "site", {"url": "https://example.com"}),
    ("Search YouTube for Beyoncé live.", "site", {"url": "https://www.youtube.com/results?search_query=Beyonc%C3%A9+live"}), ("open my downloads folder", "folder", {}),
    ("open bluetooth settings", "page", {"path": "ms-settings:bluetooth"}), ("Volume 30%.", "volume", {"to": 30}), ("set the volume to twenty five", "volume", {"to": 25}),
    ("turn it down a bit", "volume", {"by": -5}), ("louder", "volume", {"by": 10}), ("mute", "volume", {"mute": True}), ("unmute", "volume", {"mute": False}),
    ("pause", "media", {}), ("pause the video", "media", {}), ("next song", "skip", {"key": "next"}), ("Set a timer for 10 minutes.", "timer", {"seconds": 600}),
    ("ten minute timer for pasta", "timer", {"seconds": 600, "label": "Pasta"}), ("set a timer for an hour and a half", "timer", {"seconds": 5400}),
    ("timer for one hour and twenty minutes", "timer", {"seconds": 4800}), ("remind me to call mom in 5 minutes", "timer", {"seconds": 300, "label": "Call mom"}),
    ("cancel the timer", "timers", {"cancel": True}), ("close this window", "window", {"how": "close", "name": ""}), ("minimize chrome", "window", {"how": "minimise", "name": "google chrome"}),
    ("switch to discord", "window", {"how": "bring", "name": "discord"}), ("scroll down a bit", "scroll", {"up": False, "amount": 4}), ("press control s", "keys", {"keys": "ctrl+s"}),
    ("type Hello, world.", "type", {"text": "Hello, world"}), ("undo that", "keys", {"keys": "ctrl+z"}), ("movie time", "routine", {"id": "r1"}), ("start movie time", "routine", {"id": "r1"}),
    ("thank you", "say", {}), ("what time is it?", "clock", {"what": "time"}),
])
def test_understood(q, text, do, args):
    steps, rest = q.understand(text)
    assert [s.do for s in steps] == [do] and not rest
    assert args.items() <= steps[0].args.items(), steps[0]


@pytest.mark.parametrize("text", [
    "", "hello, how are you?", "open the thing we talked about", "beat this game for me", "make me a tip app", "type an email to Bob", "write a letter", "open the file about taxes",
    "what is on my screen", "send it", "delete everything", "close", "close youtube and spotify and everything else", "play some music", "play music", "play chess with me", "set a timer",
    "remind me tomorrow to call mom", "turn up", "open source software is great", "I want to open a shop", "the volume of a sphere", "stop", "buy milk", "press the send button",
    "start over", "go home", "shut down the computer", "restart", "show me how to do this", "open paint 3", "find a cheap flight to Rome", "google", "it is loud in here", "copy the first line into Word",
])
def test_left_to_the_ai(q, text):
    assert q.understand(text) == ([], text)


def test_first_part_now_and_the_rest_for_the_ai(q):
    steps, rest = q.understand("Open Steam and then find a game I would like")
    assert [s.do for s in steps] == ["app"] and rest == "find a game I would like"
    steps, rest = q.understand("open spotify and turn the volume up")
    assert [s.do for s in steps] == ["app", "volume"] and not rest
    assert q.understand("open spotify and close it") == (q.understand("open spotify")[0], "close it")


def test_complete_only_when_nothing_can_follow(q):
    assert q.complete("open steam") and q.complete("volume 30") and not q.complete("type hello") and not q.complete("set a timer for one hour") and not q.complete("open the")
    q.app.runs.active["x"] = SimpleNamespace(kind="overlay")
    assert not q.complete("open steam") and q.complete("mute")  # at work, words are for the helper
    q.app.settings["agent"]["ready"] = False
    assert not q.complete("mute")


def test_apps_are_not_guessed():
    assert match_app("steam", APPS)["Name"] == "Steam" and match_app("paint", APPS)["Name"] == "Paint"
    assert match_app("chrome", APPS)["Name"] == "Google Chrome" and match_app("center", APPS) is None and match_app("photoshop", APPS) is None


def test_alarm_times():
    now = datetime(2026, 5, 4, 21, 30)
    assert clock_time("7", now) == datetime(2026, 5, 5, 7, 0) and clock_time("10 15", now) == datetime(2026, 5, 4, 22, 15)
    assert clock_time("7 30 am", now) == datetime(2026, 5, 5, 7, 30) and clock_time("7 pm tomorrow", now) == datetime(2026, 5, 5, 19, 0) and clock_time("25", now) is None


async def test_a_wish_is_done_and_remembered(kit, monkeypatch):
    app = await kit.boot(script("ok"))
    await app.save_settings({"agent": {"ready": True}})
    opened = []
    monkeypatch.setattr(quick.os, "startfile", lambda u, *a: opened.append(u))
    got = await app.quick.run("open youtube and tell me a joke")
    assert opened == ["https://www.youtube.com"] and got == {"done": False, "say": "Opened YouTube.", "rest": "tell me a joke"}
    run = await kit.chat("tell me a joke", **HERE)
    await kit.settle(run)
    assert "Opened YouTube." in kit.mock.requests[-1].system
    await app.save_settings({"agent": {"ready": False}})
    assert (await app.quick.run("open youtube"))["rest"] == "open youtube" and len(opened) == 1


async def test_closing_never_guesses_from_a_page_title(kit, monkeypatch):
    app = await kit.boot()
    closed = []
    monkeypatch.setattr(win, "windows", lambda: [{"id": 1, "title": "Cats - YouTube - Google Chrome", "program": "chrome"}, {"id": 2, "title": "Friends - Discord", "program": "Discord"}])
    monkeypatch.setattr(win, "close", closed.append)
    await app.save_settings({"agent": {"ready": True}})
    assert not (await app.quick.run("close youtube"))["done"] and not closed
    assert (await app.quick.run("close discord"))["say"] == "Closed Discord." and closed == [2]


async def test_routine_is_learned_runs_and_survives(kit, monkeypatch):
    steps = [{"do": "open_url", "url": "https://example.com"}, {"do": "keys", "keys": "f11"}, {"do": "wait", "seconds": 0}]
    app = await kit.boot(script(call("save_routine", name="Movie time", steps=steps, at="20:15", days=["Friday"]), "Learned."))
    await app.save_settings({"agent": {"ready": True}})
    monkeypatch.setattr(routines.os, "startfile", lambda u, *a: kit.io.log.append(("open", u)))
    run = await kit.chat("remember this as movie time", **HERE)
    assert (await kit.settle(run))["status"] == "done"
    assert app.routines.list[0]["when"] == {"at": "20:15", "days": [4]}
    assert (await app.quick.run("Movie time."))["done"]
    await asyncio.wait_for(app.routines.task, 10)
    assert kit.io.log == [("open", "https://example.com"), ("key", "f11", True), ("key", "f11", False)]
    again = routines.Routines(app)
    again.start()
    assert again.named("movie  time") and app.routines.remove(again.list[0]["id"]) and not app.routines.list


@pytest.mark.parametrize("steps", [[], [{"do": "press", "button": "Send"}], [{"do": "press", "button": "Place your order"}], [{"do": "open_url", "url": "file:///c:/x.exe"}], [{"do": "run"}], [{"do": "type"}]])
def test_bad_routines_are_refused(steps):
    with pytest.raises(ValueError):
        routines.check(steps)


def test_buttons_that_need_a_yes():
    assert all(map(uia.final, ("Send", "Send now", "Buy now", "Pay $12.00", "Place your order", "Delete", "Delete file", "Post", "Empty Recycle Bin", "Yes, delete", "Senden", "Checkout")))
    assert not any(map(uia.final, ("Order history", "Send feedback", "Sent", "Postpone", "Posts", "Save", "Delete history settings", "Payments", "Reply", "Sender", "Buyers")))


class Buttons:
    def __init__(self):
        self.used = []

    def known(self, i):
        return {1: {"name": "Send", "kind": "button"}, 2: {"name": "Subject", "kind": "field"}}.get(i)

    def use(self, i, do, text=""):
        self.used.append((i, do, text))

    def read(self, hwnd, find=""):
        return []

    def stops(self, x, y):
        return "Delete" if x < 100 else ""

    def close(self):
        pass


async def test_sending_waits_for_a_yes(kit):
    app = await kit.boot(script(call("use_controls", actions=[{"id": 2, "do": "fill", "text": "Hi"}, {"id": 1, "do": "press"}]), "Sent."))
    app.controls = Buttons()
    await app.save_settings({"agent": {"ready": True}})
    run = await kit.chat("send Bob an email that says hi", **HERE)
    ask = await kit.approval()
    assert ask["args"] == {"button": "Send"} and not app.controls.used
    app.approvals.answer(ask["id"], "deny")
    await kit.settle(run)
    assert not app.controls.used


async def test_a_yes_given_in_words_is_enough(kit):
    app = await kit.boot(script("The email is ready. Shall I send it?", call("use_controls", actions=[{"id": 1, "do": "press"}]), "Sent."))
    app.controls = Buttons()
    await app.save_settings({"agent": {"ready": True}})
    await kit.settle(await kit.chat("write Bob an email that says hi", **HERE))
    assert (await kit.settle(await kit.chat("yes, send it", **HERE)))["status"] == "done"
    assert app.controls.used == [(1, "press", "")]


async def test_a_click_on_delete_waits_too(kit):
    app = await kit.boot(script(call("screenshot"), call("computer", actions=[{"action": "click", "x": 10, "y": 10}]), "ok"))
    app.controls = Buttons()
    await app.save_settings({"agent": {"ready": True}})
    run = await kit.chat("clean up", **HERE)
    ask = await kit.approval()
    assert ask["args"] == {"button": "Delete"} and not [x for x in kit.io.log if x[0] == "button"]
    app.approvals.answer(ask["id"], "allow")
    await kit.settle(run)
    assert [x for x in kit.io.log if x[0] == "button"]


# listening -----------------------------------------------------------------
class Sound(voice.Ears):
    """Stands in for the speech model: loud pieces are speech, and it hears the next line of a script."""
    def __init__(self, lines, mine=None, folder=Path("nowhere")):
        super().__init__(folder)
        self.lines, self.is_me = list(lines), mine
        if mine is not None:
            self.learn([person(1)] * 3)

    def detector(self, silence):
        class D:
            need, quiet, on = int(silence * RATE / 512), 0, False

            def accept_waveform(d, w):
                if np.abs(w).max() > 0.1:
                    d.on, d.quiet = True, 0
                elif d.on:
                    d.quiet += 1
                    d.on = d.quiet < d.need
            is_speech_detected = lambda d: d.on
            empty = lambda d: True
            pop = lambda d: None

            def reset(d):
                d.on, d.quiet = False, 0
        return D()

    def hear(self, samples):
        return self.lines[0] if len(self.lines) == 1 else self.lines.pop(0)

    def print(self, samples):
        return person(1 if self.is_me in (None, True) else 2)


def person(n, like=1.0, seed=0):
    """A voice in numbers. `like` is how near a recording comes to it."""
    a, b = (np.random.default_rng(s).standard_normal(512) for s in (n, 1000 + seed))
    a /= np.linalg.norm(a)
    b -= a * (a @ b)
    return (like * a + np.sqrt(1 - like ** 2) * b / np.linalg.norm(b)).astype(np.float32)


def pcm(seconds, loud):
    return (np.full(int(RATE * seconds), 9000 if loud else 0, np.int16)).tobytes()


def talk(ear, *pieces):
    """Feeds pieces of sound and tells when the sentence came out, in seconds after the voice went quiet."""
    got, quiet = [], None
    for seconds, loud in pieces:
        for _ in range(round(seconds / 0.05)):
            quiet = 0 if loud else (quiet or 0) + 0.05
            got += [(e, round(quiet, 2)) for e in ear.feed(pcm(0.05, loud))]
    return got


def test_a_whole_wish_does_not_wait():
    ear = Listener(Sound(["open steam"]), "talk", ["Omni"])
    ear.complete = lambda t: t == "open steam"
    (_, slow), = [x for x in talk(Listener(Sound(["open steam"]), "talk", ["Omni"]), (1.5, True), (1.5, False)) if x[0]["type"] == "said"]
    (said, fast), = [x for x in talk(ear, (1.5, True), (1.5, False)) if x[0]["type"] == "said"]
    assert said["text"] == "open steam" and fast <= 0.35 < 0.6 <= slow


def test_it_waits_for_somebody_who_is_thinking():
    ears = Sound(["open the"])
    ear = Listener(ears, "talk", ["Omni"])
    first = talk(ear, (1, True), (1, False))
    assert not [e for e, _ in first if e["type"] == "said"]
    ears.lines = ["open the calendar"]
    assert [e["text"] for e, _ in talk(ear, (1, True), (1, False)) if e["type"] == "said"] == ["open the calendar"]
    ears.lines = ["open the"]  # and it does not wait for ever
    assert [e["text"] for e, _ in talk(ear, (1, True), (3, False)) if e["type"] == "said"] == ["open the"]


@pytest.mark.parametrize("text, mine, heard", [("open steam", True, True), ("open steam", False, False), ("stop", False, True)])
def test_only_one_voice(text, mine, heard, tmp_path):
    ear = Listener(Sound([text], mine, tmp_path), "talk", ["Omni"])
    assert bool([e for e, _ in talk(ear, (1.5, True), (1.5, False)) if e["type"] == "said"]) is heard


@pytest.mark.skipif(not (voice.BUILT_IN / "speaker.onnx").exists(), reason="the voice model is not here")
def test_a_voice_is_learned_and_forgotten(tmp_path):
    ears = voice.Ears(tmp_path)
    t = np.arange(RATE * 2) / RATE
    a, b = (sum(np.sin(2 * np.pi * f * k * t) / k for k in range(1, 9)).astype(np.float32) * 0.1 for f in (110, 260))
    assert ears.allow(ears.print(b), 2, False)  # nobody is known yet
    ears.learn([ears.print(a)] * 3)
    assert ears.allow(ears.print(a), 2, False) and ears.me.stat().st_size < 5000
    ears.forget()
    assert ears.allow(ears.print(b), 2, False) and not ears.me.exists()


def test_the_one_who_calls_most_becomes_the_owner(tmp_path):
    ears = voice.Ears(tmp_path)
    assert not any(ears.notice(person(9, 0.9, i), False) for i in range(20))  # a television that never says the name
    ears.notice(person(5), True)
    got = [ears.notice(person(1, 0.85, i), True) for i in range(voice.CALLS)]
    assert got == [False] * (voice.CALLS - 1) + [True] and ears.knows()["known"] and not ears.callers.exists()
    again = voice.Ears(tmp_path)  # after a restart
    assert again.allow(person(1, 0.8, 50), 2, False) and not again.allow(person(9), 2, True) and again.knows()["ignored"] == 1


def test_a_known_voice_may_change_slowly_but_nobody_else_moves_in(tmp_path):
    ears = voice.Ears(tmp_path)
    ears.learn([person(1)] * 3)
    ill = person(1, 0.7, 3)
    before = ears.like_me(ill)
    for _ in range(10):
        ears.notice(ill, False)
        ears.notice(person(2), True)
    assert ears.like_me(ill) > before + 0.1 and ears.like_me(person(1)) > 0.8 and not ears.allow(person(2), 2, True)


def test_an_owner_who_sounds_different_today_is_not_locked_out(tmp_path):
    ears, now = voice.Ears(tmp_path), [0.0]
    ears.learn([person(1)] * 3)
    hoarse = lambda called: ears.allow(person(1, 0.36, 7), 2, called, lambda: now[0])
    assert [hoarse(True), hoarse(False), hoarse(True), hoarse(True)] == [False, False, False, True]
    now[0] = 200
    assert not hoarse(True)


@pytest.mark.parametrize("mine, played, heard", [(None, 0.9, False), (None, 0.3, True), (True, 0.7, True), (False, 0.7, False)])
def test_what_the_pc_plays_is_not_for_it(tmp_path, mine, played, heard):
    ear = Listener(Sound(["open steam"], mine, tmp_path), "talk", ["Omni"])
    ear.played = lambda sound: played
    got = [e["type"] for e, _ in talk(ear, (1.5, True), (1.5, False))]
    assert ("said" in got) is heard and ("partial" in got) is heard


@pytest.mark.parametrize("button, said, asks", [("Send", "send it", False), ("Send", "don't send it", True), ("Place order", "now order it", True), ("Delete", "what is this", True)])
async def test_when_words_are_a_yes(kit, button, said, asks):
    app = await kit.boot(script("It is ready.", call("use_controls", actions=[{"id": 1, "do": "press"}]), "ok"))
    app.controls = Buttons()
    app.controls.known = lambda i: {"name": button, "kind": "button"}
    await app.save_settings({"agent": {"ready": True}})
    await kit.settle(await kit.chat("get it ready", **HERE))
    run = await kit.chat(said, **HERE)
    if asks:
        app.approvals.answer((await kit.approval())["id"], "deny")
    await kit.settle(run)
    assert bool(app.controls.used) is not asks


def test_a_short_wish_with_the_name_counts_as_a_call(tmp_path):
    ear = Listener(Sound(["Hey Omni, open steam"], None, tmp_path), "talk", ["Omni"])
    ear.complete = lambda t: t == "open steam"  # so it is answered before the sentence has ended
    assert [e["text"] for e, _ in talk(ear, (1.5, True), (1.5, False)) if e["type"] == "said"] == ["open steam"]
    assert ear.ears.knows()["calls"] == 1


async def test_reads_before_it_looks(kit, monkeypatch):
    from omnihub import tools, uia
    rows = [{"id": i, "kind": "button", "name": f"Button {i}", "area": "page", "rect": (0, 0, 9, 9)} for i in range(9)]

    async def window(t, name="", *, stay=False):
        return {"id": 1, "title": "Mail", "program": "mail"}
    monkeypatch.setattr(tools, "the_window", window)
    monkeypatch.setattr(tools.win, "captured", lambda: False)
    monkeypatch.setattr(uia, "listing", lambda found, program: f"{len(found)} things")
    here = {"mode": "overlay", "role": "omni"}

    async def seen(text, id, calm=True, rows=rows):
        app = kit.app or await kit.boot()
        app.controls = type("Page", (Buttons,), {"read": lambda self, w, find="": rows})()
        await app.save_settings({"agent": {**app.settings["agent"], "ready": True, "calm": calm}})
        steps = iter([call("screenshot"), call("screenshot"), "Done."])
        kit.mock.script = lambda req: next(steps)
        n = len(kit.mock.requests)
        await kit.settle(await kit.chat(text, id=id, **here))
        return ["9 things" in str(r.messages[-1]) for r in kit.mock.requests[n + 1:n + 3]]
    assert await seen("sort my mail", "a") == [True, False]  # words first, the picture when it asks again
    assert await seen("what is in this picture", "b") == [False, False]
    assert await seen("sort my mail", "c", calm=False) == [False, False]
    assert await seen("sort my mail", "d", rows=rows[:3]) == [False, False]
