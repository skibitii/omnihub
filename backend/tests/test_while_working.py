"""Writing to the AIs while they work, and doing something until the user says stop."""
import asyncio

from .test_agent import call, script
from .test_workflow import who

HERE = {"mode": "overlay", "role": "omni"}


def add(app, text):
    next(iter(app.runs.active.values())).add([{"type": "text", "text": text}])


async def test_a_message_goes_along_with_the_next_step(kit):
    app = await kit.boot(script(call("write_file", path="a.txt", content="1"), "Done, in blue."))
    run = await kit.chat("make a page", permission="ask")
    ask = await kit.approval()
    assert await app.runs.send("t1", "make it blue", []) == run
    app.approvals.answer(ask["id"], "allow")
    assert (await kit.settle(run))["status"] == "done"
    first, last = kit.mock.requests
    code = first.system.split("starts with [user ")[1][:6]
    assert f"[user {code}] make it blue" in str(last.messages[-1]) and "make it blue" not in str(first.messages)
    assert (kit.workspace / "a.txt").read_text() == "1"
    assert [m["content"] for m in await kit.messages() if m["kind"] == "user"] == ["make a page", "make it blue"]
    assert len([m for m in await kit.messages() if m["kind"] == "assistant"]) == 1


async def test_a_message_after_the_last_step_is_not_lost(kit):
    app = await kit.boot()

    def reply(req):
        if len(kit.mock.requests) == 1:
            add(app, "and add a clock")
            return "First."
        assert "First." in str(req.messages) and "and add a clock" in str(req.messages[-1])
        return "Clock added."
    kit.mock.script = reply
    assert (await kit.settle(await kit.chat("one")))["status"] == "done" and len(kit.mock.requests) == 2


async def test_a_wish_for_the_team_goes_back_to_the_builder_once(kit):
    app = await kit.boot()
    seen = []

    def reply(req):
        seen.append((who(req), "add a dark mode" in str(req.messages)))
        if who(req) == "QA Tester" and not any(s for _, s in seen):
            add(app, "add a dark mode")
        return "ok VERDICT: PASS"
    kit.mock.script = reply
    row = await kit.settle(await kit.chat("make a clock", mode="pipeline"))
    assert row["status"] == "awaiting_human" and row["state"]["round"] == 2
    builder = [i for i, (_, knew) in enumerate(seen) if knew]
    assert builder and all(knew for _, knew in seen[builder[0]:])
    assert len(seen) < 14  # once, and not over and over


async def test_a_question_to_the_team_does_not_start_another_round(kit):
    app = await kit.boot()
    asked = []

    def reply(req):
        if who(req) == "QA Tester" and "how long" not in str(req.messages):
            asked.append(1)
            add(app, "how long will it take?")
        return "ok VERDICT: PASS"
    kit.mock.script = reply
    row = await kit.settle(await kit.chat("make a clock", mode="pipeline"))
    assert row["status"] == "awaiting_human" and row["state"]["round"] == 1 and asked == [1]


async def test_what_was_added_survives_a_restart(kit):
    app = await kit.boot()

    def reply(req):
        if len(kit.mock.requests) == 1:
            add(app, "use green")
        return "ok VERDICT: PASS"
    kit.mock.script = reply
    run = await kit.chat("make a clock", mode="pipeline")
    row = await kit.settle(run)
    assert row["state"]["added"] == ["use green"]
    await app.runs.decide(run, "approve", "", None)
    await kit.settle(run)
    assert "use green" in str(kit.mock.requests[-1].messages)


async def test_keeps_going_until_told_to_stop(kit):
    app = await kit.boot(script(call("keep_going", goal="Play a round, then press Play again"), call("screenshot"), "Round one.", call("screenshot"), "Round two.",
                                call("screenshot"), "Round three.", call("keep_going", stop=True), "Okay, that was it."))
    row = await kit.settle(await kit.chat("keep playing until I say stop", **HERE))
    assert row["status"] == "done" and "goal" not in row["state"]
    assert "until they say stop: Play a round, then press Play again" in str(kit.mock.requests[3].messages[-1])
    assert [m["content"] for m in await kit.messages() if m["kind"] == "assistant"] == ["Round one.", "Round two.", "Round three.", "Okay, that was it."]
    assert app.settings["limits"]["max_cost_per_run"]


async def test_the_step_limit_only_ends_the_round(kit):
    app = await kit.boot()
    await app.save_settings({"computer": {"overlay_max_steps": 2}}) if hasattr(app, "save_settings") else app.settings["computer"].update(overlay_max_steps=2)
    steps = iter([call("keep_going", goal="Play"), call("screenshot"), call("screenshot"), call("screenshot"), call("keep_going", stop=True), "Bye."])
    kit.mock.script = lambda req: next(steps)
    assert (await kit.settle(await kit.chat("keep playing", **HERE)))["status"] == "done"
    assert "Stopped after" not in str([m["parts"] for m in await kit.messages()])


async def test_does_not_go_on_forever_without_doing_anything(kit):
    await kit.boot(lambda req: call("keep_going", goal="Play") if len(kit.mock.requests) == 1 else "I cannot see a game.")
    async with asyncio.timeout(10):
        assert (await kit.settle(await kit.chat("keep playing", **HERE)))["status"] == "done"
    assert len(kit.mock.requests) <= 4


async def test_stop_ends_the_endless_work(kit):
    app = await kit.boot(lambda req: call("keep_going", goal="Play") if len(kit.mock.requests) == 1 else call("screenshot") if len(kit.mock.requests) % 2 else "Next round.")
    run = await kit.chat("keep playing", **HERE)
    async with asyncio.timeout(10):
        while len(kit.mock.requests) < 9:
            await asyncio.sleep(0.01)
    await app.runs.stop(run)
    assert (await kit.settle(run))["status"] == "stopped"


async def test_nobody_answers_a_wish_that_goes_to_the_builder(kit):
    app = await kit.boot()
    seen = []

    def reply(req):
        seen.append(who(req))
        if seen.count("Messenger") == 2 and "dark" not in str(req.messages):  # the delivery note, after the user's yes
            add(app, "add a dark mode")
        return "ok VERDICT: PASS"
    kit.mock.script = reply
    run = await kit.chat("make a clock", mode="pipeline")
    await kit.settle(run)
    await app.runs.decide(run, "approve", "", None)
    row = await kit.settle(run)
    assert row["status"] == "awaiting_human" and seen.count("Messenger") == 2  # built and checked again, and the user looks at it again


async def test_pause_freezes_it_until_it_may_go_on(kit):
    app = await kit.boot(lambda req: call("screenshot") if len(kit.mock.requests) < 60 else "Done.")
    assert app.pause(True) is False and not app.paused  # nothing to freeze
    run = await kit.chat("do a long job", **HERE)
    while len(kit.mock.requests) < 5:
        await asyncio.sleep(0.01)
    assert app.pause(True) and (await app.state())["paused"]
    await asyncio.sleep(0.3)
    n = len(kit.mock.requests)
    await asyncio.sleep(0.4)
    assert len(kit.mock.requests) == n and run in app.runs.active
    await app.runs.send("t1", "now use the blue one", [])  # writing to it wakes it
    assert not app.paused
    assert (await kit.settle(run))["status"] == "done"
    assert "now use the blue one" in str(kit.mock.requests[-1].messages)


async def test_stop_works_while_it_is_paused(kit):
    app = await kit.boot(lambda req: call("screenshot"))
    run = await kit.chat("do a long job", **HERE)
    while len(kit.mock.requests) < 3:
        await asyncio.sleep(0.01)
    app.pause(True)
    await app.runs.stop(run)
    assert (await kit.settle(run))["status"] == "stopped" and not app.paused


async def test_a_long_job_goes_on_until_nothing_is_left(kit):
    app = await kit.boot(script(call("checkpoint", left=["mail", "photos"]), call("screenshot"), "Mail is sorted.",
                                call("screenshot"), call("checkpoint", done=["mail", "photos"], left=[], learned=["the menu is on the right"], tell="Both are done."), "All done."))
    app.settings["agent"]["talk"] = "much"
    row = await kit.settle(await kit.chat("sort my mail and then my photos", **HERE))
    assert row["status"] == "done" and row["state"]["progress"]["done"] == ["mail", "photos"]
    assert "The job is not finished yet" in str(kit.mock.requests[3].messages[-1]) and "Still open: mail; photos" in str(kit.mock.requests[3].messages[-1])
    assert len(kit.mock.requests) == 6


async def test_a_question_to_the_user_is_not_run_over(kit):
    await kit.boot(script(call("checkpoint", left=["send it"]), call("screenshot"), "Shall I send it?"))
    assert (await kit.settle(await kit.chat("write a mail", **HERE)))["status"] == "done" and len(kit.mock.requests) == 3


async def test_reports_are_rare(kit):
    app = await kit.boot(script(call("checkpoint", left=["a"], tell="First."), call("checkpoint", left=[], tell="Second."), "Done."))
    said = []
    emit = app.bus.emit
    app.bus.emit = lambda kind, **x: (said.append(x["text"]) if kind == "agent.note" else None, emit(kind, **x))[1]
    run = await kit.chat("go", **HERE)
    app.runs.active[run].spoke -= 300
    await kit.settle(run)
    assert said == ["First."]


async def test_a_very_long_talk_starts_afresh_with_its_notes(kit):
    long = "x" * 9000
    (kit.workspace / "a.txt").write_text(long)
    from omnihub import engine
    app = await kit.boot()

    def reply(req):
        n = len(kit.mock.requests)
        if n == 1:
            return call("checkpoint", left=["the rest"], learned=["blue is right"])
        if "blue is right" in str(req.messages[-1]) and "not finished yet" in str(req.messages[-1]):
            return "Finished?"
        return call("screenshot")
    kit.mock.script = reply
    old = engine.weight
    engine.weight = lambda m: 60_000 * len(m)
    try:
        assert (await kit.settle(await kit.chat("go", **HERE)))["status"] == "done"
    finally:
        engine.weight = old
    assert len(kit.mock.requests) < 9 and len(kit.mock.requests[-1].messages) < 4


async def test_thinks_longer_about_long_wishes(kit, monkeypatch):
    from omnihub import win
    monkeypatch.setattr(win, "captured", lambda: False)
    app = await kit.boot(lambda req: "ok")
    await kit.settle(await kit.chat("hello", **HERE))
    await kit.settle(await kit.chat("please " + "sort this and that and " * 8, id="t2", **HERE))
    app.settings["agent"]["think"] = "high"
    await kit.settle(await kit.chat("hello", id="t3", **HERE))
    assert [r.effort for r in kit.mock.requests] == ["low", "medium", "high"]
