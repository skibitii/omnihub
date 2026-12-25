import asyncio

import pytest

from omnihub.providers.base import ProviderError


def who(req):
    return next(n for n in ("Lead Architect", "Messenger", "Designer", "QA Tester", "Code Auditor") if f"You are {n}," in req.system)


async def test_team_hands_work_along_and_waits_for_a_person(kit):
    app = await kit.boot(lambda req: f"{who(req)} output {len(kit.mock.requests)}")
    run = await kit.chat("Build a clock", mode="pipeline")
    row = await kit.settle(run)
    assert row["status"] == "awaiting_human" and row["state"]["stage"] == "checkin"
    reqs = kit.mock.requests
    assert [who(r) for r in reqs[:4]] == ["Designer", "Messenger", "Lead Architect", "Lead Architect"]
    assert {who(r) for r in reqs[4:]} == {"QA Tester", "Designer"}
    text = lambda r: r.messages[0]["parts"][-1]["text"]  # noqa: E731
    assert "Build a clock" in text(reqs[0]) and "Designer output 1" in text(reqs[1]) and "Messenger output 2" in text(reqs[2])
    assert "write_file" not in {t.name for t in reqs[2].tools} and "write_file" in {t.name for t in reqs[3].tools}
    msgs = await kit.messages()
    assert [m["kind"] for m in msgs].count("handoff") == 4 and msgs[-1]["kind"] == "checkin"
    assert (await app.db.get("threads", "t1"))["kind"] == "room"


async def test_reviewers_work_at_the_same_time(kit):
    both = asyncio.Event()

    async def script(req):
        if "Review the finished work" in req.messages[0]["parts"][-1]["text"]:
            if kit.mock.active == 2:
                both.set()
            await asyncio.wait_for(both.wait(), 5)
        return "ok"
    await kit.boot(script)
    assert (await kit.settle(await kit.chat(mode="pipeline")))["status"] == "awaiting_human"
    assert kit.mock.peak == 2


async def test_changes_go_through_fix_and_back_to_review(kit):
    app = await kit.boot(lambda req: f"{who(req)} says ok")
    run = await kit.chat(mode="pipeline")
    await kit.settle(run)
    with pytest.raises(ValueError):
        await app.runs.decide(run, "changes", " ", None)
    n = len(kit.mock.requests)
    await app.runs.decide(run, "changes", "Make it blue", {"architect": "demo/scripted-2"})
    row = await kit.settle(run)
    assert row["status"] == "awaiting_human" and row["state"]["round"] == 2
    fix, *reviews = kit.mock.requests[n:]
    assert "Make it blue" in fix.messages[0]["parts"][-1]["text"] and fix.model == "scripted-2"
    assert {who(r) for r in reviews} == {"QA Tester", "Designer"}
    await app.runs.decide(run, "approve", "", None)
    row = await kit.settle(run)
    assert row["status"] == "done" and who(kit.mock.requests[-1]) == "Messenger"
    names = [a["name"] for a in await app.db.all("SELECT name FROM artifacts ORDER BY created")]
    assert names[-1].startswith("Deliver") and "Review by QA Tester, round 2" in names
    with pytest.raises(RuntimeError):
        await app.runs.decide(run, "approve", "", None)


async def test_check_in_survives_a_restart(kit):
    await kit.boot(lambda req: "ok")
    run = await kit.chat(mode="pipeline")
    await kit.settle(run)
    await kit.app.stop()
    app = await kit.boot(lambda req: "delivered")
    assert await app.recovery() == []
    await app.runs.decide(run, "approve", "", None)
    assert (await kit.settle(run))["status"] == "done"


async def test_resume_keeps_finished_stages(kit):
    fail = True

    def script(req):
        if fail and who(req) == "QA Tester":
            return ProviderError("offline")
        return "ok"
    app = await kit.boot(script)
    run = await kit.chat(mode="pipeline")
    assert (await kit.settle(run))["status"] == "error"
    n, fail = len(kit.mock.requests), False
    await app.runs.resume(run)
    assert (await kit.settle(run))["status"] == "awaiting_human"
    assert [who(r) for r in kit.mock.requests[n:]] == ["QA Tester"]


async def test_each_role_can_use_its_own_model(kit):
    await kit.boot(lambda req: "ok")
    await kit.settle(await kit.chat(mode="pipeline", team={"designer": "demo/scripted-2"}))
    assert {who(r) for r in kit.mock.requests if r.model == "scripted-2"} == {"Designer"}
