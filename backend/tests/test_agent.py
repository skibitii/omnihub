import asyncio
import os

import pytest

from omnihub.providers.base import Completion, ProviderError, Usage


def call(name, /, **args):
    return [{"id": f"c{len(args)}{name}", "name": name, "args": args}]


def script(*steps):
    it = iter(steps)
    return lambda req: next(it)


async def test_tools_run_and_diffs_are_kept(kit):
    await kit.boot(script(call("write_file", path="a/b.txt", content="one\n"), call("edit_file", path="a/b.txt", old_text="one", new_text="two"), "Done."))
    run = await kit.settle(await kit.chat())
    assert run["status"] == "done" and run["tokens"] > 0
    assert (kit.workspace / "a/b.txt").read_text() == "two\n"
    m = (await kit.messages())[-1]
    tools = [p for p in m["parts"] if p["type"] == "tool"]
    assert [t["state"] for t in tools] == ["done", "done"] and "+two" in tools[1]["diff"]["diff"] and m["content"] == "Done."
    assert [a["tool"] for a in await kit.app.db.all("SELECT * FROM audit ORDER BY id")] == ["write_file", "edit_file"]


async def test_every_step_is_snapshotted(kit):
    await kit.boot(script(call("write_file", path="x", content="1"), "ok"))
    run = await kit.chat()
    await kit.settle(run)
    assert [r["phase"] for r in kit.app.snapshots.read(run)] == [
        "start", "before_model", "after_model", "before_tool", "after_tool", "before_model", "after_model", "turn_done", "run_done"]


@pytest.mark.parametrize("path", ["../out.txt", "C:/Windows/x.txt" if os.name == "nt" else "/etc/x"])
async def test_files_outside_the_workspace_are_refused(kit, path):
    await kit.boot(script(call("write_file", path=path, content="x"), "ok"))
    await kit.settle(await kit.chat())
    part = (await kit.messages())[-1]["parts"][0]
    assert part["state"] == "error" and "outside the workspace" in part["result"]
    assert not (kit.folder / "out.txt").exists()


async def test_risky_tier_asks_for_commands_only(kit):
    app = await kit.boot(script(call("write_file", path="x", content="1"), call("run_command", command="echo hi"), "ok"))
    run = await kit.chat(permission="risky")
    ask = await kit.approval()
    assert ask["tool"] == "run_command" and (kit.workspace / "x").exists()
    assert app.approvals.answer(ask["id"], "deny", "Not now")
    assert (await kit.settle(run))["status"] == "done"
    assert "Not now" in str(kit.mock.requests[-1].messages[-1])
    assert app.approvals.answer(ask["id"], "allow") is False


async def test_ask_tier_shows_the_change_first(kit):
    app = await kit.boot(script(call("write_file", path="x", content="new"), call("write_file", path="y", content="2"), "ok"))
    run = await kit.chat(permission="ask")
    ask = await kit.approval()
    assert "+new" in ask["diff"]["diff"] and not (kit.workspace / "x").exists()
    app.approvals.answer(ask["id"], "allow_run")
    await kit.settle(run)  # the second write does not ask again
    assert (kit.workspace / "y").exists()


async def test_read_only_roles_get_no_write_tools(kit):
    await kit.boot(script(call("write_file", path="x", content="1"), "ok"))
    await kit.settle(await kit.chat(role="auditor"))
    assert {t.name for t in kit.mock.requests[0].tools} == {"read_file", "list_files", "search_files", "try_app"}
    assert not (kit.workspace / "x").exists()


async def test_bad_arguments_go_back_to_the_model(kit):
    await kit.boot(script(call("read_file"), call("read_file", __invalid_json__="{"), call("nope"), "ok"))
    assert (await kit.settle(await kit.chat()))["status"] == "done"
    text = str(kit.mock.requests[-1].messages)
    assert "Wrong arguments" in text and "not valid JSON" in text and "no tool called nope" in text


async def test_retries_only_what_can_be_retried(kit):
    app = await kit.boot(script(ProviderError("busy", retryable=True), "fine", ProviderError("bad key")))
    app.settings["limits"]["retries"] = 1
    assert (await kit.settle(await kit.chat()))["status"] == "done"
    run = await kit.settle(await kit.chat("again"))
    assert run["status"] == "error" and run["error"] == "bad key" and len(kit.mock.requests) == 3


async def test_token_cap_stops_the_run(kit):
    app = await kit.boot(lambda req: Completion(tool_calls=call("list_files"), stop="tool_use", usage=Usage(600, 0)))
    app.settings["limits"]["max_tokens_per_run"] = 1000
    run = await kit.settle(await kit.chat())
    assert run["status"] == "stopped" and "1,000 tokens" in run["error"] and len(kit.mock.requests) == 2


async def test_cost_cap_uses_known_prices(kit):
    app = await kit.boot(lambda req: Completion(tool_calls=call("list_files"), stop="tool_use", usage=Usage(1, 0, cost=0.6)))
    app.settings["limits"]["max_cost_per_run"] = 1.0
    run = await kit.settle(await kit.chat())
    assert run["status"] == "stopped" and run["cost"] == pytest.approx(1.2)


async def test_hard_cancel_kills_the_command(kit):
    app = await kit.boot(script(call("run_command", command="Start-Sleep 30; Set-Content late.txt x" if os.name == "nt" else "sleep 30; touch late.txt")))
    run = await kit.chat()
    while not any(p.get("state") == "running" for t in app.live for p in t.parts):
        await asyncio.sleep(0.02)
    await asyncio.sleep(0.5)
    async with asyncio.timeout(8):
        await app.runs.stop(run)
    assert (await app.db.get("runs", run))["status"] == "stopped" and (await kit.messages())[-1]["status"] == "stopped"


async def test_a_slow_model_times_out(kit):
    async def slow(req):
        await asyncio.sleep(30)
    app = await kit.boot(slow)
    app.settings["limits"] |= {"call_timeout_s": 1, "retries": 0}
    run = await kit.settle(await kit.chat())
    assert run["status"] == "error" and "longer than 1 seconds" in run["error"] and kit.mock.active == 0


async def test_switching_roles_keeps_who_said_what(kit):
    app = await kit.boot(lambda req: "Use a queue.")
    await kit.settle(await kit.chat("How?"))
    t = await app.db.get("threads", "t1")
    await app.db.update("threads", "t1", config=t["config"] | {"role": "qa"})
    await kit.settle(await kit.chat("Test it"))
    [m] = kit.mock.requests[-1].messages
    assert m["role"] == "user" and [p["text"] for p in m["parts"]] == ["How?", "[Lead Architect said]\nUse a queue.", "Test it"]


async def test_memories_reach_every_agent(kit):
    app = await kit.boot(lambda req: "ok")
    await app.memory.save("Name", "The dog is called Pixel")
    await kit.settle(await kit.chat())
    assert "Pixel" in kit.mock.requests[0].system


async def test_local_only_blocks_the_cloud(kit):
    app = await kit.boot(lambda req: "ok")
    await app.save_settings({"general": {"local_only": True}})
    run = await kit.settle(await kit.chat(model="anthropic/claude-opus-5-6"))
    assert run["status"] == "error" and "Local only" in run["error"]
    assert (await kit.settle(await kit.chat(id="t2")))["status"] == "done"
