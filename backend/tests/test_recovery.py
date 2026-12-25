import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from omnihub.db import Database
from omnihub.snapshots import SessionMarker, SnapshotStore

BACKEND = Path(__file__).resolve().parents[1]


async def test_database_survives_power_loss_settings(tmp_path):
    db = Database(tmp_path / "a.db")
    await db.open()
    assert await db.pragma("journal_mode") == "wal"
    assert await db.pragma("synchronous") == 2  # FULL
    await db.close()


def test_committed_rows_survive_a_killed_process(tmp_path):
    code = """
import asyncio, sys, pathlib
from omnihub.db import Database
async def main():
    db = Database(pathlib.Path(sys.argv[1])); await db.open()
    for i in range(10**6):
        await db.set_setting(f"k{i}", i); print(i, flush=True)
asyncio.run(main())"""
    p = subprocess.Popen([sys.executable, "-c", code, str(tmp_path / "a.db")], cwd=BACKEND, stdout=subprocess.PIPE, text=True)
    last = 0
    while last < 40:
        last = int(p.stdout.readline())
    p.kill()
    rest = p.stdout.read().split()
    last = int(rest[-1]) if rest and rest[-1].isdigit() else last
    p.wait()

    async def check():
        db = Database(tmp_path / "a.db")
        await db.open()
        assert db.quarantined is None
        assert await db.get_setting(f"k{last}") == last
        await db.close()
    asyncio.run(check())


async def test_snapshots_are_checked_and_atomic(tmp_path):
    s = SnapshotStore(tmp_path)
    for i in range(20):
        await s.write("r", "x", {"i": i})
    assert [r["state"]["i"] for r in s.read("r")] == list(range(8, 20))
    raw = s.path("r").read_text().splitlines()
    s.path("r").write_text("\n".join([*raw[:-1], raw[-1].replace("19", "99")]) + '\n{"half a li')
    assert s.latest("r")["state"]["i"] == 18
    assert not list(tmp_path.glob("*.tmp"))


def test_session_marker_detects_a_crash(tmp_path):
    m = SessionMarker(tmp_path / "s.json")
    assert m.begin() is False
    assert SessionMarker(tmp_path / "s.json").begin() is True  # the first one never ended
    m.end()
    assert SessionMarker(tmp_path / "s.json").begin() is False


async def crash(kit):
    """Loses the app the way a power cut does: nothing is closed and no status is saved."""
    app = kit.app
    app.db_path = app.config.db_path
    for r in app.runs.active.values():
        r.save = r.snapshot = nothing
        for t in app.live:
            t.save = t.snapshot = nothing
        r.task.cancel()
    await asyncio.sleep(0.05)
    app.desktop._pool.shutdown(wait=False)
    await app.db._con.close()
    app.db._con = None


async def nothing(*a, **k):
    pass


async def test_interrupted_chat_is_offered_and_resumed(kit):
    async def hang(req):
        await asyncio.sleep(60)
    app = await kit.boot(hang)
    run = await kit.chat("write a poem")
    while not kit.mock.active:
        await asyncio.sleep(0.01)
    turn = next(iter(app.live))
    turn.delta("text", "Roses are")
    await turn.save()
    await crash(kit)

    app = await kit.boot(lambda req: "red.")
    assert app.dirty
    [offer] = await app.recovery()
    assert offer["run_id"] == run
    assert (await kit.messages())[-1]["status"] == "interrupted"
    assert (await kit.messages())[-1]["content"] == "Roses are"
    await app.runs.resume(run)
    assert (await kit.settle(run))["status"] == "done"
    assert "cut off" in kit.mock.requests[0].messages[-1]["parts"][-1]["text"]
    assert await app.recovery() == []


async def test_chat_is_rebuilt_when_the_database_is_destroyed(kit):
    await kit.boot(lambda req: "The answer is 42.")
    await kit.settle(await kit.chat("What is the answer?"))
    await kit.app.stop()
    path = kit.app.config.db_path
    path.write_bytes(b"garbage" * 1000)
    app = await kit.boot()
    assert app.db.quarantined and app.db.quarantined.exists()
    assert [m["content"] for m in await kit.messages()] == ["What is the answer?", "The answer is 42."]


async def test_closing_during_a_run_keeps_it_recoverable(kit):
    async def hang(req):
        await asyncio.sleep(60)
    await kit.boot(hang)
    run = await kit.chat()
    await asyncio.sleep(0.1)
    await kit.app.stop()
    app = await kit.boot()
    assert not app.dirty
    assert [r["run_id"] for r in await app.recovery()] == [run]
    await app.runs.stop(run)
    assert await app.recovery() == []


def test_server_killed_mid_run_recovers_over_http(tmp_path):
    """The real program, killed hard, then started again."""
    import httpx
    port = "8931"
    env = {**os.environ, "OMNIHUB_DATA": str(tmp_path / "d"), "OMNIHUB_PORT": port, "OMNIHUB_TOKEN": "x" * 24}

    def start():
        p = subprocess.Popen([sys.executable, "-m", "omnihub"], cwd=BACKEND, env=env)
        for _ in range(150):
            try:
                return p, httpx.get(f"http://127.0.0.1:{port}/api/health").json()
            except httpx.HTTPError:
                time.sleep(0.1)
        raise AssertionError("did not start")
    c = httpx.Client(base_url=f"http://127.0.0.1:{port}/api", headers={"Authorization": "Bearer " + "x" * 24}, timeout=20)
    p, health = start()
    try:
        assert health["status"] == "ok" and health["recovered_from_crash"] is False
        cfg = {"mode": "chat", "role": "architect", "model": "demo/scripted", "permission": "risky"}
        t = c.post("/threads", json={"title": "long", "config": cfg}).json()["id"]
        c.post(f"/threads/{t}/send", json={"text": "word " * 80}).raise_for_status()
        time.sleep(0.5)
        p.kill()
        p.wait()
        p, health = start()
        assert health["recovered_from_crash"] is True
        [offer] = c.get("/state").json()["recovery"]
        c.post(f"/recovery/{offer['run_id']}/resume").raise_for_status()
        for _ in range(100):
            if c.get("/state").json()["runs"][-1]["status"] == "done":
                break
            time.sleep(0.1)
        assert c.get("/state").json()["runs"][-1]["status"] == "done"
        c.post("/shutdown")
        assert p.wait(15) == 0
        assert json.loads((tmp_path / "d" / "session.json").read_text())["clean"] is True
    finally:
        p.kill()


async def test_stopping_in_the_middle_of_a_save_blocks_nothing(kit):
    app = await kit.boot()
    for n in range(60):
        task = asyncio.create_task(app.db.set_setting("x", n))
        for _ in range(n % 12):
            await asyncio.sleep(0)
        if n % 3:
            await asyncio.sleep(n / 40_000)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    await asyncio.wait_for(app.db.set_setting("x", "after"), 5)
    assert await app.db.get_setting("x") == "after"
