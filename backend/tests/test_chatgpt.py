"""People who only have a ChatGPT account: signing in, staying signed in, and using their plan."""
import asyncio
import time
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import pytest
import uvicorn

from omnihub.auto import Auto, tier
from omnihub.providers import chatgpt
from omnihub.providers.base import Completion, ProviderError, Request, ToolSpec

from .conftest import FakeVault
from .openai_standin import OpenAI


@pytest.fixture
def vault():
    return FakeVault()


@pytest.fixture
async def openai_(monkeypatch):
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    o = OpenAI(f"http://127.0.0.1:{s.getsockname()[1]}")
    server = uvicorn.Server(uvicorn.Config(o.app, log_level="error", lifespan="off"))
    task = asyncio.create_task(server.serve(sockets=[s]))
    while not server.started:
        await asyncio.sleep(0.01)
    monkeypatch.setattr(chatgpt, "AUTH", o.url)
    monkeypatch.setattr(chatgpt, "API", f"{o.url}/v1")
    yield o
    server.should_exit = True
    await task


async def visit(url: str) -> dict[str, str]:
    """The browser: OpenAI sends it back to the app with a code."""
    async with httpx.AsyncClient() as c:
        r = await c.get(url)
    assert r.status_code == 307, r.text
    return {k: v[0] for k, v in parse_qs(urlparse(r.headers["location"]).query).items()}


async def sign_in(a: chatgpt.Account, other: bool = False) -> None:
    await a.finish(await visit(a.start(8765, other)))


async def ask(ad: chatgpt.ChatGPTAdapter, **kw) -> Completion:
    r = Request(**{"model": "gpt-6.2-sol", "system": "Be kind.", "messages": [{"role": "user", "parts": [{"type": "text", "text": "Hi"}], "raw": None}], "max_tokens": 6000, "temperature": 0.2, **kw})
    return [e async for e in ad.stream(r) if isinstance(e, Completion)][-1]


async def test_signs_in_uses_the_plan_and_signs_out(openai_, vault):
    a = chatgpt.Account(vault)
    ad = chatgpt.ChatGPTAdapter(a)
    assert (await ad.status())["ready"] is False
    await sign_in(a)
    assert (await ad.status())["ready"] and "secret" not in str(await ad.status())
    assert [m.id for m in await ad.models()] == ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"]
    assert (await ask(ad)).text == "Hello from the stand-in."
    host = openai_.asked[0]["ext_agent_host_id"]
    again = chatgpt.Account(vault)  # after a restart
    assert (await chatgpt.ChatGPTAdapter(again).status())["ready"]
    old = again.tokens["refresh"]
    assert await again.sign_out() and openai_.revoked == [old] and not again.tokens
    assert "at_" not in str(vault.data) and "rt_" not in str(vault.data)
    with pytest.raises(ProviderError, match="Sign in with ChatGPT first"):
        await ask(chatgpt.ChatGPTAdapter(again))
    await sign_in(again)  # the same person comes back: same app, same computer
    q = openai_.asked[-1]
    assert q["client_id"].startswith("oaiapp_") and q["ext_agent_host_id"] == host and q["login_hint"] == "someone@example.com"
    await sign_in(again, other=True)
    assert openai_.asked[-1]["client_id"] == "dynamic_agent_client"


async def test_tools_go_out_and_come_back(openai_, vault):
    a = chatgpt.Account(vault)
    await sign_in(a)
    ad = chatgpt.ChatGPTAdapter(a)
    openai_.reply = lambda b: {"calls": [("write_file", {"path": "a.txt"})]} if len(b["input"]) == 1 else "Done."
    tool = ToolSpec("write_file", "Writes a file.", {"type": "object", "properties": {"path": {"type": "string"}}})
    hello = {"role": "user", "parts": [{"type": "text", "text": "Hi"}], "raw": None}
    r = await ask(ad, tools=[tool], messages=[hello])
    assert r.stop == "tool_use" and r.tool_calls[0]["name"] == "write_file" and r.tool_calls[0]["args"] == {"path": "a.txt"}
    call = r.tool_calls[0]
    result = {"role": "user", "parts": [{"type": "tool_result", "id": call["id"], "content": [{"type": "text", "text": "ok"}]}], "raw": None}
    for raw in (r.raw, None):  # with ChatGPT's own words, and with what another AI did before
        said = {"role": "assistant", "parts": [{"type": "tool_call", **call}], "raw": raw}
        assert (await ask(ad, tools=[tool], messages=[hello, said, result])).text == "Done."


async def test_only_one_renewal_at_a_time(openai_, vault):
    a = chatgpt.Account(vault)
    openai_.lifetime = 1
    await sign_in(a)
    openai_.lifetime = 3600
    ad = chatgpt.ChatGPTAdapter(a)
    await asyncio.gather(*(ask(ad) for _ in range(6)))
    assert openai_.renewed == 1
    openai_.access.clear()  # OpenAI turns the key down before its time
    assert (await ask(ad)).text and openai_.renewed == 2
    openai_.access.clear()
    assert await ad.models() and openai_.renewed == 3
    openai_.access.clear(), openai_.refresh.clear()
    with pytest.raises(ProviderError, match="Sign in again"):
        await ask(ad)
    assert not a.tokens and a.data["last"] and (await ad.status())["ready"] is False


@pytest.mark.parametrize("wrong", [{"nonce": "x"}, {"aud": "oaiapp_other"}, {"iss": "https://evil.example"}, {"exp": int(time.time()) - 999}])
async def test_a_forged_answer_connects_nothing(openai_, vault, wrong):
    a = chatgpt.Account(vault)
    openai_.wrong = wrong
    with pytest.raises(ProviderError, match="could not be verified"):
        await sign_in(a)
    assert not a.tokens


async def test_cancelled_old_and_foreign_answers(openai_, vault):
    a = chatgpt.Account(vault)
    state = parse_qs(urlparse(a.start(8765)).query)["state"][0]
    with pytest.raises(ProviderError, match="expired"):
        await a.finish({"error": "access_denied", "state": "made-up"})
    with pytest.raises(ProviderError, match="cancelled"):
        await a.finish({"error": "access_denied", "state": state})
    back = await visit(a.start(8765))
    with pytest.raises(ProviderError):
        await a.finish({**back, "iss": "https://evil.example"})
    back = await visit(a.start(8765))
    await a.finish(back)
    with pytest.raises(ProviderError):
        await a.finish(back)
    openai_.sub = "user-2"
    with pytest.raises(ProviderError, match="different ChatGPT account"):
        await sign_in(a)
    openai_.sub, openai_.scopes = "user-1", "openid profile email"
    await sign_in(a)
    assert (await chatgpt.ChatGPTAdapter(a).status())["ready"] is False


async def test_what_a_used_up_plan_says(openai_, vault):
    a = chatgpt.Account(vault)
    await sign_in(a)
    ad = chatgpt.ChatGPTAdapter(a)

    async def fails(**kw):
        with pytest.raises(ProviderError) as e:
            await ask(ad, **kw)
        return e.value
    openai_.fail = ("subscription_sharing_usage_limit_exceeded", None, 429)
    e = await fails()
    assert e.rest and e.whole and "chatgpt.com/settings/usage" in str(e) and not e.retryable
    openai_.fail = None
    openai_.reply = lambda b: {"failed": "subscription_sharing_usage_limit_exceeded"}
    e = await fails()
    assert e.rest and "limit" in str(e)
    openai_.fail = ("subscription_sharing_user_not_eligible", None, 403)
    e = await fails()
    assert e.rest and not e.retryable and "ended the sign-in" not in str(e)
    openai_.fail = ("subscription_sharing_usage_unavailable", None, 503)
    assert (await fails()).retryable
    openai_.fail = None
    assert (await fails(model="gpt-4")).gone


async def test_another_ai_takes_over_from_a_used_up_plan(kit, openai_):
    """The limit is one for all ChatGPT models, so none of the others is even tried."""
    app = await kit.boot(lambda q: "Hello from the other AI.")
    await sign_in(app.registry.chatgpt)
    rows = [p for p in await app.registry.describe() if p["id"] in ("chatgpt", "demo")]
    for p in rows:
        if p["id"] == "demo":
            p |= {"id": "other", "ready": True, "models": [{**m, "ref": m["ref"].replace("demo/", "other/")} for m in p["models"]]}
    app.registry.builtin["other"] = app.registry.builtin["demo"]
    app.auto.learn(rows)
    openai_.fail = ("subscription_sharing_usage_limit_exceeded", None, 429)
    run = await kit.chat("hi", model="auto")
    assert (await kit.settle(run))["status"] == "done"
    said = await kit.messages()
    assert len(openai_.requests) == 1 and sum("took over" in m["content"] for m in said) == 1 and said[-1]["content"] == "Hello from the other AI."
    assert not (await app.auto.pick(3)).startswith("chatgpt/")


def test_new_gpt_names_have_the_right_strength():
    assert [tier(f"{m} x") for m in ("gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna")] == [3, 3, 2, 1]


async def test_everything_picks_chatgpt_when_there_is_nothing_else(kit, openai_):
    """Nobody needs Claude: planning, building, checking and Omni Agent all run on the ChatGPT plan."""
    app = await kit.boot(lambda q: "unused")
    app.registry.builtin.pop("demo", None)
    await sign_in(app.registry.chatgpt)
    app.auto.forget()
    a: Auto = app.auto
    ready = [p["id"] for p in await app.registry.describe() if p["ready"]]
    assert "chatgpt" in ready
    a.learn([p for p in await app.registry.describe() if p["id"] == "chatgpt"])
    for n in (1, 2, 3):
        assert (await a.pick(n)).startswith("chatgpt/")
    assert (await a.pick(3, commands=True, computer=True, vision=True)).startswith("chatgpt/")


async def test_the_sign_in_page_comes_back_to_the_engine(kit, openai_):
    from omnihub.server import create
    app = await kit.boot(lambda q: "unused")
    web = create(app)
    head = {"Authorization": f"Bearer {app.config.token}"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(web, client=("127.0.0.1", 1)), base_url="http://127.0.0.1:8765") as c:
        assert (await c.get("/auth/callback?" + urlencode({"code": "x", "state": "<b>"}))).status_code == 400
        r = await c.post("/api/signin/chatgpt", headers=head)
        assert r.status_code == 200, r.text
        r = await c.get("/auth/callback", params=await visit(r.json()["url"]))
        assert r.status_code == 200 and "You are signed in" in r.text
        assert app.registry.chatgpt.plan
        assert (await c.delete("/api/keys/chatgpt", headers=head)).status_code == 200 and not app.registry.chatgpt.tokens
    async with httpx.AsyncClient(transport=httpx.ASGITransport(web, client=("192.168.1.9", 1)), base_url="http://127.0.0.1:8765") as c:
        assert (await c.get("/auth/callback?code=x&state=y")).status_code == 404
