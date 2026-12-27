"""Workflows people make themselves, and signing in without copying a key."""
import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from omnihub import workflows
from omnihub.auto import Auto
from omnihub.providers import openrouter
from omnihub.providers.base import ProviderError

FLOW = {"id": "mine", "name": "Mine", "plain": True, "stages": [
    {"id": "a", "title": "Write", "prompt": "Write it with {curly} braces.", "agents": [{"role": "architect", "output": "a_0"}]},
    {"id": "b", "title": "Check", "prompt": "Test it.", "back_to": "a", "agents": [{"role": "qa", "output": "b_0"}]},
    {"id": "c", "title": "I look", "human": True},
    {"id": "d", "title": "Reply", "prompt": "Tell the user.", "agents": [{"role": "messenger", "output": "d_0"}]}]}
text = lambda r: r.messages[0]["parts"][-1]["text"]  # noqa: E731


def test_every_step_knows_what_comes_next():
    s = {"vars": {"request": "x {y}"}, "pipeline": FLOW}
    assert "x {y}" in workflows.brief(s, FLOW["stages"][0], {}) and "install to false" in workflows.brief(s, FLOW["stages"][0], {})
    assert "install to false" not in workflows.brief(s, FLOW["stages"][3], {})


async def test_own_workflow_checks_goes_back_and_waits(kit):
    bad = iter(["It is red. VERDICT: FIX", "Fine now. VERDICT: PASS"])
    app = await kit.boot(lambda q: next(bad, "VERDICT: PASS") if "Test it." in text(q) else "done" if "Tell the user" in text(q) else "written")
    await app.save_settings({"pipelines": [*app.settings["pipelines"], FLOW]})
    run = await kit.chat("A blue clock", mode="pipeline", pipeline="mine")
    row = await kit.settle(run)
    q = [text(r) for r in kit.mock.requests]
    assert row["status"] == "awaiting_human" and [("Write it with {curly}" in x, "Test it." in x) for x in q] == [(True, False), (False, True)] * 2
    assert "A blue clock" in q[0] and "It is red" in q[2] and "VERDICT: FIX if" in q[1]
    await app.runs.decide(run, "changes", "Make it green", None)
    assert (await kit.settle(run))["status"] == "awaiting_human"
    assert "Make it green" in text(kit.mock.requests[4]) and "Write it" in text(kit.mock.requests[4])
    await app.runs.decide(run, "approve", "", None)
    assert (await kit.settle(run))["status"] == "done"
    assert "what the user reads" in text(kit.mock.requests[-1]) and "wants this changed" not in text(kit.mock.requests[-1])


async def test_a_description_becomes_a_workflow(kit):
    made = {"name": "Apps", "steps": [{"title": "Me first", "you": True}, {"title": "Build", "who": ["architect", "nobody"], "model": "gone/x", "task": "Build it."},
                                      {"title": "Test", "who": ["qa"], "task": "Test it.", "back_to": "build"}, {"title": "Approve", "you": True}]}
    app = await kit.boot(lambda q: "Here it is: " + json.dumps(made))
    app.settings["general"]["default_model"] = "demo/scripted"
    rows = []  # only the demo, never the AIs of whoever runs the tests

    async def describe():
        return rows
    app.registry.describe = describe
    app.auto.forget()
    w = await app.auto.compose("build, test, then I approve")
    workflows.check([w])
    assert [s["title"] for s in w["stages"]] == ["Build", "Test", "Approve"] and w["stages"][1]["back_to"] == w["stages"][0]["id"]
    assert [(a["role"], a["model"]) for a in w["stages"][0]["agents"]] == [("architect", "")]
    real, asked = type(kit.mock)(lambda q: json.dumps(made)), len(kit.mock.requests)
    app.registry.builtin["anthropic"] = real
    real.id = "anthropic"
    rows.append({"id": "anthropic", "ready": True, "kind": "cloud", "computer": True, "models": [{"ref": "anthropic/claude-opus", "name": "Claude Opus", "vision": True}]})
    app.auto.forget()
    await app.auto.compose("build, test, then I approve")
    assert len(real.requests) == 1 and len(kit.mock.requests) == asked  # a real AI replaces the demo


@pytest.mark.parametrize("bad", [[], [{"id": "x", "name": "", "stages": FLOW["stages"]}], [{**FLOW, "stages": FLOW["stages"][2:]}],
                                 [{**FLOW, "stages": [{"id": "a", "title": "x", "agents": []}]}], [{**FLOW, "stages": FLOW["stages"][:1] * 2}]])
def test_broken_workflows_are_refused(bad):
    with pytest.raises(ValueError):
        workflows.check(bad)


async def test_sign_in_trades_the_code_once(monkeypatch):
    seen = []

    def server(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"key": "stand-in"})
    real = httpx.AsyncClient
    monkeypatch.setattr(openrouter.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(server), **k))
    s = openrouter.SignIn()
    q = parse_qs(urlparse(s.start(8765)).query)
    ticket = q["callback_url"][0].removeprefix("http://localhost:8765/signin/")
    assert await s.finish(ticket, "abc") == "stand-in" and seen[0]["code"] == "abc"
    import base64
    import hashlib
    assert base64.urlsafe_b64encode(hashlib.sha256(seen[0]["code_verifier"].encode()).digest()).rstrip(b"=").decode() == q["code_challenge"][0]
    for t in (ticket, "made-up"):
        with pytest.raises(ProviderError):
            await s.finish(t, "abc")
    assert len(seen) == 1


def test_openrouter_models_without_and_with_credit():
    row = lambda i, n, tools=True: SimpleNamespace(id=i, created=n, model_extra={"name": i, "supported_parameters": ["tools"] if tools else []})  # noqa: E731
    rows = [row("anthropic/claude-opus-5.6", 3), row("someone/odd", 9), row("google/gemini:free", 2), row("openai/old", 1, False)]
    auto = lambda free: [m.id for m in openrouter.pick(rows, free) if m.extra["auto"]]  # noqa: E731
    assert auto(False) == ["anthropic/claude-opus-5.6"] and auto(True) == ["google/gemini:free"]
    a = Auto(None)
    a.learn([{"id": "openrouter", "ready": True, "kind": "cloud", "computer": True, "models": [
        {"ref": f"openrouter/{m.id}", "name": m.name, "vision": m.vision, **m.extra} for m in openrouter.pick(rows, False)]}])
    assert [m["ref"] for m in a.found] == ["openrouter/anthropic/claude-opus-5.6"]


async def test_retired_models_are_skipped_and_stay_away(kit):
    from omnihub.providers.base import ProviderError, newest
    assert sorted(["gemini-2.5-pro", "gemini-3.8-flash", "gemini-10-flash-preview", "gemini-3.8-flash-preview"], key=newest) == [
        "gemini-10-flash-preview", "gemini-3.8-flash", "gemini-3.8-flash-preview", "gemini-2.5-pro"]
    app = await kit.boot(lambda q: ProviderError("it was retired.", gone=True) if q.model == "scripted" else "hello")
    row = lambda i: {"ref": f"demo/{i}", "name": i, "provider": "demo", "tier": 3, "local": False, "vision": True, "computer": True, "commands": True}  # noqa: E731
    app.auto.found, app.auto.when = [row("scripted"), row("scripted-2")], float("inf")
    app.registry.builtin["demo"].kind = "cloud"
    run = await kit.chat(model="auto")
    assert (await kit.settle(run))["status"] == "done"
    msgs = await kit.messages()
    assert [m["status"] for m in msgs if m["kind"] == "assistant"] == ["replaced", "done"]
    assert "it was retired. scripted-2 took over." in next(m["content"] for m in msgs if m["kind"] == "system")
    assert [m["ref"] for m in await app.auto.models()] == ["demo/scripted-2"]
    assert "demo/scripted" not in [m["ref"] for p in await app.registry.describe() if p["id"] == "demo" for m in p["models"]]
    await app.stop()
    again = await kit.boot(lambda q: "hello")
    assert "demo/scripted" in again.registry.gone
