import json
from types import SimpleNamespace

import pytest
from google.genai import errors

from omnihub.auto import tier, verdict
from omnihub.providers.base import ModelInfo, ProviderError
from omnihub.providers.gemini_api import GeminiAdapter
from omnihub.providers.mock import MockAdapter

PLANNING = "You plan work for a team"


def step(title, role, task="Do it", **k):
    return {"title": title, "role": role, "task": task, **k}


def plan(kind, *steps, **k):
    return json.dumps({"kind": kind, "summary": "Here is the plan", "steps": steps, **k})


async def two_providers(kit, first, second=None):
    """Two connected AIs, so work can be spread and handed over."""
    app = await kit.boot(first)
    del app.registry.builtin["demo"]
    a, b = app.registry.builtin["alpha"], app.registry.builtin["beta"] = kit.mock, MockAdapter(second or first)
    for m, name in ((a, "alpha"), (b, "beta")):
        m.id, m.name, m.kind = name, name.title(), "cloud"
    for id_ in list(app.registry.builtin):
        if id_ not in ("alpha", "beta"):
            del app.registry.builtin[id_]
    kit.beta = b
    return app


def auto(kit, text="Build me a clock page", **k):
    return kit.chat(text, mode="auto", model="auto", **{"permission": "bypass", **k})


async def test_a_question_gets_one_answer_and_no_team(kit):
    await two_providers(kit, lambda r: plan("answer", step("Answer", "messenger", model="beta/scripted", effort="low")) if PLANNING in r.system else "Paris.")
    run = await kit.settle(await auto(kit, "What is the capital of France?"))
    assert run["status"] == "done"
    msgs = await kit.messages()
    assert [m["kind"] for m in msgs] == ["user", "assistant"] and msgs[-1]["content"] == "Paris."
    assert msgs[-1]["role_id"] == "messenger" and msgs[-1]["model"] == "beta/scripted" and kit.beta.requests[0].effort == "low"


async def test_team_plans_builds_tests_fixes_and_replies_without_asking(kit):
    reviews = iter(["The clock is stuck.\nVERDICT: FIX", "Works now.\n**VERDICT: PASS**"])

    def script(r):
        text = r.messages[0]["parts"][-1]["text"]
        if PLANNING in r.system:
            return plan("team", step("Sketch it", "designer", "Pick colours {request}"), step("Build it", "architect", "Write clock.html", model="alpha/scripted"), reviewer="beta/scripted")
        if "Check the finished work" in text:
            return next(reviews)
        if "Testing found problems" in text:
            assert "The clock is stuck" in text
            return "Fixed the clock"
        if "Write the reply the user sees" in text:
            assert "Works now" in text and "Fixed the clock" in text
            return "Your clock is ready."
        return "Built it" if "Write clock.html" in text else "Dark blue {review}"
    app = await two_providers(kit, script)
    run = await kit.settle(await auto(kit))
    assert run["status"] == "done", run["error"]
    msgs = await kit.messages()
    assert msgs[1]["kind"] == "plan" and [s["title"] for s in msgs[1]["parts"][0]["steps"]] == ["Sketch it", "Build it", "Test it", "Reply"]
    said = [m for m in msgs if m["kind"] == "assistant"]
    assert [m["role_id"] for m in said] == ["designer", "architect", "qa", "architect", "qa", "messenger"]
    assert said[1]["model"].startswith("alpha/") and said[2]["model"].startswith("beta/") and said[-1]["content"] == "Your clock is ready."
    assert not [m for m in msgs if m["kind"] == "checkin"]
    build = next(r for r in kit.mock.requests if "Write clock.html" in str(r.messages) and PLANNING not in r.system)
    assert "Dark blue {review}" in str(build.messages)  # words from a model are never treated as a template
    assert await app.recovery() == []


async def test_fixing_stops_after_two_rounds(kit):
    n = {"review": 0}

    def script(r):
        if PLANNING in r.system:
            return plan("team", step("Build", "architect"))
        if "Check the finished work" in r.messages[0]["parts"][-1]["text"]:
            n["review"] += 1
            return "Still broken. VERDICT: FIX"
        return "ok"
    await two_providers(kit, script)
    assert (await kit.settle(await auto(kit)))["status"] == "done"
    assert n["review"] == 3


@pytest.mark.parametrize("bad", ["Sorry, no.", '{"kind": "party", "steps": []}', ProviderError("down")])
async def test_a_bad_plan_still_gets_the_work_done(kit, bad):
    await two_providers(kit, lambda r: bad if PLANNING in r.system else "ok VERDICT: PASS")
    run = await kit.settle(await auto(kit))
    assert run["status"] == "done" and [m["role_id"] for m in await kit.messages() if m["kind"] == "assistant"] == ["architect", "qa", "messenger"]


async def test_made_up_names_are_replaced(kit):
    await two_providers(kit, lambda r: plan("answer", step("x", "wizard", model="gpt/unicorn")) if PLANNING in r.system else "ok")
    await kit.settle(await auto(kit, "hello"))
    m = (await kit.messages())[-1]
    assert m["role_id"] == "architect" and m["model"] in ("alpha/scripted", "beta/scripted")


async def test_another_ai_takes_over_when_one_fails(kit):
    app = await two_providers(kit, lambda r: ProviderError("Out of quota."), lambda r: "Here you go.")
    app.settings["limits"]["retries"] = 0
    run = await kit.settle(await kit.chat("hi", model="auto"))
    assert run["status"] == "done"
    note, answer = (await kit.messages())[-2:]
    assert note["kind"] == "system" and "Out of quota." in note["content"] and answer["content"] == "Here you go."


async def test_a_chosen_model_is_never_swapped(kit):
    await two_providers(kit, lambda r: ProviderError("Out of quota."), lambda r: "no")
    run = await kit.settle(await kit.chat("hi", model="alpha/scripted"))
    assert run["status"] == "error" and kit.beta.requests == []


async def test_one_ai_is_enough(kit):
    await kit.boot(lambda r: "ok VERDICT: PASS")
    run = await kit.settle(await kit.chat("Build me a clock page", mode="auto", model="demo/scripted"))
    assert run["status"] == "done"


async def test_no_ai_says_what_to_do(kit):
    app = await two_providers(kit, lambda r: "x")
    app.registry.builtin.clear()
    run = await kit.settle(await auto(kit))
    assert run["status"] == "error" and "Settings" in run["error"]


async def test_only_one_teammate_changes_files_at_a_time(kit):
    app = await two_providers(kit, lambda r: plan("team", step("A", "architect"), step("B", "architect", together=True), step("C", "designer", together=True))
                              if PLANNING in r.system else "ok VERDICT: PASS")
    run = await kit.settle(await auto(kit))
    assert [[a["output"] for a in s["agents"]] for s in run["state"]["pipeline"]["stages"][:2]] == [["step1"], ["step2", "step3"]]
    assert app.auto.models


async def test_computer_work_still_asks_first(kit):
    app = await two_providers(kit, lambda r: plan("computer", step("Open it", "architect")) if PLANNING in r.system else
                              ([{"id": "1", "name": "screenshot", "args": {}}] if len(r.messages) == 1 else "done"))
    run = await auto(kit, "Open Notepad", permission="ask")
    ask = await kit.approval()
    assert ask["tool"] == "screenshot"
    app.approvals.answer(ask["id"], "allow")
    assert (await kit.settle(run))["status"] == "done"


async def test_a_crash_after_planning_keeps_the_plan(kit):
    fail = True

    def script(r):
        if PLANNING in r.system:
            return plan("team", step("Build", "architect"))
        return ProviderError("offline") if fail else "ok VERDICT: PASS"
    app = await two_providers(kit, script)
    app.settings["limits"]["retries"] = 0
    run = await auto(kit)
    assert (await kit.settle(run))["status"] == "error"
    fail = False
    await app.runs.resume(run)
    assert (await kit.settle(run))["status"] == "done"
    assert len([r for r in kit.mock.requests + kit.beta.requests if PLANNING in r.system]) == 1


def test_strength_is_read_from_the_name():
    assert [tier(n) for n in ("claude-opus-5-6", "gpt-5.5", "claude-sonnet-5-6", "gemini-3-flash", "claude-haiku-5-5", "gpt-5-mini", "llama3.2:3b")] == [3, 3, 2, 2, 1, 1, 1]
    assert verdict("VERDICT: PASS then\n**VERDICT: FIX**") == "FIX" and verdict("fine") is None


async def google_twice(kit, api, cli=None, claude=None):
    """Google with a key, the same Google models through its own sign-in, and one other AI."""
    app = await kit.boot(api)
    app.registry.builtin.clear()
    names = {"gemini": ("gemini-4-neon", "gemini-4-carbon", "gemini-4-flash-lite"), "claude-code": ("opus", "sonnet"), "antigravity": ("gemini-4-neon", "gemini-4-carbon")}
    for id_, script in (("gemini", api), ("claude-code", claude or (lambda r: "claude")), ("antigravity", cli or (lambda r: "google"))):
        m = app.registry.builtin[id_] = MockAdapter(script)
        m.id, m.name, m.kind, m.runs_own_loop = id_, id_, "cloud" if id_ == "gemini" else "cli", id_ == "antigravity"

        async def models(id_=id_):
            return [ModelInfo(n, n) for n in names[id_]]
        m.models = models
    return app


NO_QUOTA = ProviderError("this Google account has no quota for it.", rest=86400, quota=True)


async def test_no_quota_rests_the_stronger_models_too_and_survives_a_restart(kit):
    app = await google_twice(kit, lambda r: "x")
    assert await app.auto.pick(3) == "gemini/gemini-4-neon"
    await app.auto.lost("gemini/gemini-4-carbon", NO_QUOTA)
    for _ in range(2):
        assert await app.auto.pick(3) == "claude-code/opus" and await app.auto.pick(2) == "claude-code/sonnet"
        assert await app.auto.pick(1) == "gemini/gemini-4-flash-lite"  # a free key still has the light ones
        await app.stop()
        app = await google_twice(kit, lambda r: "x")
    await app.auto.renew("gemini")
    assert await app.auto.pick(3) == "gemini/gemini-4-neon"
    await app.stop()
    app = await google_twice(kit, lambda r: "x")
    assert await app.auto.pick(3) == "gemini/gemini-4-neon"


async def test_a_busy_model_rests_alone(kit):
    app = await google_twice(kit, lambda r: "x")
    await app.auto.lost("gemini/gemini-4-carbon", ProviderError("Gemini rate limit reached.", rest=600))
    assert await app.auto.pick(3) == "gemini/gemini-4-neon"


async def test_work_meant_for_google_goes_through_its_own_sign_in(kit):
    app = await google_twice(kit, lambda r: "x")
    roles = {r["tools"]: r for r in app.settings["roles"]}
    run = SimpleNamespace(kind="auto", config={"permission": "bypass", "model": "auto"})
    want = "gemini/gemini-4-carbon"
    assert await app.auto.model_for(run, roles["read"], want) == want
    await app.auto.lost(want, NO_QUOTA)
    assert await app.auto.model_for(run, roles["read"], want) == "antigravity/gemini-4-carbon"
    # Building needs OmniHub's own tools, which that way in does not have.
    assert (await app.auto.model_for(run, roles["all"], want)).startswith("claude-code/")
    assert (await app.auto.model_for(run, roles["read"], want, vision=True)).startswith("claude-code/")


async def test_the_planner_is_not_offered_models_without_quota(kit):
    app = await google_twice(kit, lambda r: "x", claude=lambda r: plan("answer", step("Answer", "messenger")) if PLANNING in r.system else "Paris.")
    app.registry.builtin["gemini"].script = lambda r: plan("answer", step("Answer", "messenger")) if PLANNING in r.system else "Paris."
    await app.auto.lost("gemini/gemini-4-carbon", NO_QUOTA)
    await kit.settle(await auto(kit, "What is the capital of France?"))
    asked = next(r for m in app.registry.builtin.values() for r in m.requests if PLANNING in r.system).messages[0]["parts"][-1]["text"]
    assert "gemini/gemini-4-neon" not in asked and "antigravity/gemini-4-neon" in asked and "gemini/gemini-4-flash-lite" in asked


def test_google_says_when_there_is_no_quota():
    def said(text):
        return GeminiAdapter._translate(errors.APIError(429, {"error": {"code": 429, "message": text, "status": "RESOURCE_EXHAUSTED"}}))
    assert said("Quota exceeded, limit: 0, model: gemini-4-neon").quota and not said("Quota exceeded, limit: 20").quota
