"""Remembering, looking back, and questions that do not stop the work."""
import asyncio
import io
import time
import wave

import numpy as np
import pytest

from omnihub import speech
from omnihub.memory import rank
from omnihub.runs import asks
from omnihub.speech import Mouth, in_words, sayable
from .test_agent import call, script
from .test_omni_agent import HERE, until


async def facts(kit):
    return {m["title"]: m["content"] for m in await kit.app.db.all("SELECT * FROM memories")}


async def test_a_newer_fact_replaces_the_older_one(kit):
    m = (await kit.boot()).memory
    assert await m.save("Favourite colour", "Their favourite colour is blue") == "new"
    assert await m.save("favourite colour", "Their favourite colour is green now") == "updated"
    assert await m.save("Dog", "They have a dog called Pixel") == "new"
    assert await m.save("The dog", "They have a dog called Pixel, a beagle") == "updated"
    assert len(await facts(kit)) == 2 and "green" in str(await facts(kit)) and "beagle" in str(await facts(kit))
    assert await m.forget("the dog") == "The dog" and len(await facts(kit)) == 1
    assert await m.forget("something else entirely") == ""


@pytest.mark.parametrize("text", ["My password is hunter22", "The card is 4111 1111 1111 1111", "wifi password: abc12345", "PIN code is 4821", "key sk-abcdefghij0123456789"])
async def test_secrets_are_not_kept(kit, text):
    m = (await kit.boot()).memory
    with pytest.raises(ValueError):
        await m.save("Note", text, source="Omni")
    assert not await facts(kit)


async def test_harmless_words_are_no_secrets(kit):
    m = (await kit.boot()).memory
    for t in ("They use Bitwarden as a password manager", "They like the pin with the cat on it", "Their game ID is 20231"):
        await m.save(t, t, source="Omni")
    assert len(await facts(kit)) == 3


def test_the_best_match_comes_first():
    texts = ["We talked about pizza dough", "The tower defence game: put archers at the bend", "Tower of London opening times", "Nothing here"]
    s = rank("which archers did we place in that tower game", texts)
    assert s[1] == max(s) and s[3] == 0
    assert rank("the of and", texts) == [0] * 4


async def test_old_facts_that_fit_come_along(kit):
    m = (await kit.boot(script("ok"))).memory
    await m.save("Sister", "Their sister is called Nora")
    for i in range(45):
        await m.save(f"Thing{i} number{i}", f"alpha{i} beta{i} gamma{i}")
    assert "Nora" in await m.core("what is my sister called") and "Nora" not in await m.core("open the calculator")
    await kit.settle(await kit.chat("call my sister", **HERE))
    assert "Nora" in kit.mock.requests[0].system


async def test_it_knows_earlier_talks_and_can_search_them(kit):
    await kit.boot(script("Sure, the wizard tower beats wave 30.", call("recall", query="wizard tower wave"), "Found it."))
    await kit.settle(await kit.chat("how do I beat wave 30", **HERE))
    await kit.settle(await kit.chat("what was that again", id="t2", **HERE))
    first, last = kit.mock.requests[1], str(kit.mock.requests[-1].messages)
    assert "how do I beat wave 30" in first.system and "wizard tower beats" in first.system and "what was that again" not in first.system
    assert "best match first" in last and "wizard tower beats wave 30" in last


async def test_remember_and_forget_as_tools(kit):
    await kit.boot(script(call("remember", title="Coffee", content="They drink it black"), call("remember", title="Coffee", forget=True), call("remember", title="Card", content="card number is 5555 5555 5555 4444"), "ok"))
    await kit.settle(await kit.chat(**HERE))
    results = [p for m in (await kit.messages()) for p in m["parts"] if p["type"] == "tool"]
    assert [r["state"] for r in results] == ["done", "done", "error"] and not await facts(kit)


async def test_remember_that_is_instant(kit):
    app = await kit.boot()
    step = app.quick.match("Remember that my brother's birthday is on May 4th") if hasattr(app.quick, "match") else app.quick._one("Remember that my brother's birthday is on May 4th")
    assert step.do == "remember" and "remember that" in (await app.quick.do(step)).lower() and "May 4th" in str(await facts(kit))


@pytest.mark.parametrize("text", ["what are you doing?", "how long will it take", "is that a dog", "Hey, what time is it", "nice", "looks good!", "can you see the red car?", "tell me a joke", "who won in 1998", "thanks", "do you like it"])
def test_questions(text):
    assert asks(text)


@pytest.mark.parametrize("text", ["stop", "can you make it red instead", "use the second screen", "no, the other one", "could you please draw it bigger", "ok that's enough", "what about using blue", "why don't you try the door", "go left", "now add a hat", "are we done? then stop"])
def test_no_questions(text):
    assert not asks(text)


def worker(kit, answer, asked):
    """The one who works waits in the middle of a step. Whoever is asked on the side answers at once."""
    steps = iter([call("screenshot"), call("computer", actions=[{"action": "wait", "seconds": 1.5}, {"action": "type", "text": "finished"}]), "All done.", "…"])

    def reply(req):
        if "it goes on by itself while you answer" in req.system:
            asked.append(req)
            return answer
        return next(steps)
    return reply


async def test_a_question_does_not_stop_the_work(kit):
    asked = []
    app = await kit.boot()
    kit.mock.script = worker(kit, "It is a level editor.", asked)
    run = await kit.chat("build a level", **HERE)
    await until(lambda: any("computer" == p.get("name") for t in app.live for p in t.parts))
    frame = next(iter(app.runs.active.values())).lease.frame
    assert await app.runs.send("t1", "what is this program?", []) == run
    async with asyncio.timeout(3):
        while not [m for m in await kit.messages() if m["content"] == "It is a level editor."]:
            await asyncio.sleep(0.02)
    assert run in app.runs.active and next(iter(app.runs.active.values())).lease.frame == frame  # answered while it still works
    assert (await kit.settle(run))["status"] == "done"
    assert ("text", "finished") in kit.io.log  # the step was not cut short
    assert "what is this program" not in str(kit.mock.requests[-1].messages[-1])  # nobody disturbed the one who works
    assert "build a level" in str(asked[0].messages) and any(p["type"] == "image" for p in asked[0].messages[0]["parts"])
    notes = []
    while not kit.events.empty():
        notes.append(kit.events.get_nowait())
    assert [e["text"] for e in notes if e["type"] == "agent.note"] == ["It is a level editor."]


async def test_words_meant_for_the_work_are_passed_on(kit):
    asked = []
    app = await kit.boot()
    kit.mock.script = worker(kit, "PASS", asked)
    run = await kit.chat("build a level", **HERE)
    await until(lambda: any("computer" == p.get("name") for t in app.live for p in t.parts))
    await app.runs.send("t1", "is there a door on the left you could open", [])
    await kit.settle(run)
    assert asked and "is there a door" in str(kit.mock.requests[-2].messages[-1]) and ("text", "finished") not in kit.io.log


async def test_answering_is_no_reason_to_stop(kit):
    app = await kit.boot(script(call("screenshot"), call("computer", actions=[{"action": "wait", "seconds": 30}]), "Sure, red it is.", call("computer", actions=[{"action": "key", "keys": "a"}]), "Finished."))
    run = await kit.chat("paint", **HERE)
    await until(lambda: any("computer" == p.get("name") for t in app.live for p in t.parts))
    await app.runs.send("t1", "make it red", [])
    assert (await kit.settle(run))["status"] == "done" and ("key", "a", True) in kit.io.log


async def test_stop_means_stop(kit):
    app = await kit.boot(script(call("screenshot"), call("computer", actions=[{"action": "wait", "seconds": 30}]), "Okay."))
    run = await kit.chat("paint", **HERE)
    await until(lambda: any("computer" == p.get("name") for t in app.live for p in t.parts))
    await app.runs.send("t1", "ok that's enough", [])
    assert (await kit.settle(run))["status"] == "done"  # it is not told to go on: the script has nothing more to say


# voices ---------------------------------------------------------------------
KNOWN = set("open row blocks at the main screen three thirty live streamer dollars twenty and fifty cents five percent first a is it".split())


def test_everything_can_be_said():
    assert in_words("It costs $20.50, up 5%, at 3:30 pm") == "It costs twenty dollars and fifty cents, up five percent, at three thirty P M"
    assert sayable("Open Roblox", KNOWN) == "Open row blocks" and sayable("livestreamer", KNOWN) == "live streamer"
    assert sayable("see **https://www.example.com/x?y=1**", KNOWN).count("http") == 0


async def test_a_voice_that_is_not_there_yet_says_so(tmp_path):
    m = Mouth(tmp_path)
    assert not m.ready() and m.public()["size"] > 3e8
    with pytest.raises(LookupError):
        m.say("Hello", "omni:butler")
    with pytest.raises(LookupError):
        m.say("Hello", "somebody")


def test_speech_becomes_a_sound_file(tmp_path):
    class Tts:
        sample_rate = 24000

        def generate(self, text, sid, speed):
            self.got = (text, sid, speed)
            return type("A", (), {"samples": list(np.sin(np.arange(12000) / 20) * 0.2)})
    m, tts = Mouth(tmp_path), Tts()
    m._engine = tts, KNOWN
    for who in speech.MADE:
        f = wave.open(io.BytesIO(m.say("Open it", who, 1.25)))
        assert f.getframerate() == 24000 and f.getnframes() >= 12000 and tts.got[1] == speech.MADE[who][4] and tts.got[2] > speech.MADE[who][3]
    assert m.say("…", "omni:diva") == b""


async def test_a_character_only_with_its_own_voice(kit):
    app = await kit.boot(script("a", "b", "c"))
    for v, there in (({"speak": "always", "speaker": "omni:diva"}, True), ({"character": False}, False), ({"character": True, "speak": "off"}, False)):
        await app.save_settings({"voice": v})
        await kit.settle(await kit.chat(**HERE))
        assert ("diva" in kit.mock.requests[-1].system) == there


async def test_the_voices_are_downloaded_checked_and_unpacked(tmp_path, monkeypatch):
    """The whole way with a small stand-in, and nothing is kept when the file is not the right one."""
    import hashlib
    import tarfile

    import httpx
    files = {"lexicon-en-us.txt": b"hello||h", "voices.bin": b"v" * 50, "tokens.txt": b"t" * 9, "model.onnx": b"m" * 5000}
    with tarfile.open(tmp_path / "a", "w:bz2") as z:
        for n, b in {**files, "../evil.txt": b"x"}.items():
            info = tarfile.TarInfo(f"kokoro/{n}")
            info.size = len(b)
            z.addfile(info, io.BytesIO(b))
    packed = (tmp_path / "a").read_bytes()
    served = {"k.tar.bz2": packed, "lexicon-en-us.txt": files["lexicon-en-us.txt"]}
    sha = lambda b: hashlib.sha256(b).hexdigest()
    monkeypatch.setattr(speech, "FILES", {n: len(b) for n, b in files.items()})
    monkeypatch.setattr(speech, "ARCHIVE", ("k.tar.bz2", len(packed), "0" * 64))
    monkeypatch.setattr(speech, "LEXICON", ("lexicon-en-us.txt", 8, sha(files["lexicon-en-us.txt"])))
    real = httpx.AsyncClient
    monkeypatch.setattr(speech.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=served[r.url.path.split("/")[-1]]))))
    m = Mouth(tmp_path / "data")
    await m.get(lambda: None)
    assert not m.ready() and "damaged" in m.error and m.share is None and not (m.folder / "model.onnx").exists()
    monkeypatch.setattr(speech, "ARCHIVE", ("k.tar.bz2", len(packed), sha(packed)))
    await m.get(lambda: None)
    assert m.ready() and m.error == "" and {f.name for f in m.folder.iterdir()} == set(files)
