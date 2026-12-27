"""Writing to the AIs of a PC from the person's other devices, from anywhere. It goes through the same locked folder as sync.py, and the makers of OmniHub have no part in it.

  dev_<id>  a PC that takes messages: its name
  ask_<x>   to a PC: a message, an answer to a question, "stop", or "send me that finished file"
  ans_<x>   back to the device that sent ask_<x>: how far it is

Whoever deletes an ask first has it: the PC takes it that way, and the sender takes it back that way when nobody answers. So nothing is done hours later by a PC that was off.
frontend/src/device/sync.ts has the sender's side for Android."""
from __future__ import annotations

import asyncio
import base64
import json
import platform
import re
import secrets
import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .drive import DriveError, SignedOut
from .locked import Wrong, pack, seal, unseal

if TYPE_CHECKING:
    from .sync import Sync

LISTEN, NEAR, STEP = 12, 4, 3  # seconds between looks: as a PC that takes messages, while something is under way, and at the work itself
GIVE_UP, TOO_OLD, SILENT = 75, 110, 200  # seconds: the sender takes it back, a PC no longer takes it, the PC is not heard of any more
PICTURES, FILE = 8_000_000, 25_000_000
DEV, ASK = re.compile(r"dev_(\w{4,40})"), re.compile(r"ask_[0-9a-f]{16}")
ANDROID = "an Android phone, tablet or laptop paired with this Windows PC"
OVER = ("done", "error", "stopped", "interrupted")


def age(f: dict[str, Any], now: float) -> float:
    try:
        return now - datetime.fromisoformat(f["createdTime"].replace("Z", "+00:00")).timestamp()
    except (KeyError, ValueError):
        return 1e9


class Far:
    def __init__(self, sync: Sync):
        self.sync, self.app = sync, sync.app
        self.saved: dict[str, Any] = {}
        self.pcs: dict[str, dict[str, str]] = {}  # the other PCs that take messages
        self.tasks: set[asyncio.Task[None]] = set()
        self.wake = asyncio.Event()

    @property
    def me(self) -> str:
        return self.saved["id"]

    @property
    def out(self) -> dict[str, dict[str, Any]]:
        """What this device sent and has no last word on yet."""
        return self.saved.setdefault("out", {})

    def home(self) -> dict[str, str]:
        return {"id": self.me, "name": platform.node() or "Windows PC", "kind": "pc"}

    def describe(self) -> dict[str, Any]:
        far: dict[str, Any] = {}
        for i, o in sorted(self.out.items(), key=lambda x: x[1]["at"]):
            far[o["thread"]] = {"id": i, "name": o["name"], "sent": o["text"], "state": o["state"], "text": o.get("note", ""), "question": o.get("question")}
        return {"me": self.saved.get("id", ""), "remote": bool(self.saved.get("remote")), "pcs": [{"id": i, "name": p["name"]} for i, p in self.pcs.items()], "far": far}

    async def keep(self, **change: Any) -> None:
        self.saved |= change
        await self.app.db.set_setting("far", self.saved)

    async def start(self) -> None:
        self.saved = await self.app.db.get_setting("far") or {}
        self.pcs = self.saved.get("pcs", {})
        if not self.saved.get("id"):
            await self.keep(id=secrets.token_hex(6))
        self._go(self._watch())
        for name, job in list(self.saved.get("jobs", {}).items()):  # OmniHub was closed while it worked for another device
            self._go(self._follow(name, job))

    async def stop(self) -> None:
        for t in self.tasks:
            t.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    def _go(self, coro: Any) -> None:
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)

    @property
    def able(self) -> bool:
        s = self.sync
        return bool(s.key and s.saved.get("on") and not s.stage and not self.app.settings["general"]["local_only"])

    # who takes messages ----------------------------------------------------
    async def allow(self, on: bool) -> None:
        await self.keep(remote=on)
        self.sync.push()
        self.wake.set()
        self.app.job(self.sync.run())  # it tells the others

    async def meet(self, key: bytes, there: dict[str, dict[str, Any]]) -> None:
        """Part of every round of sync.py: says that this PC takes messages, and learns which others do."""
        name, mine = platform.node() or "Windows PC", there.pop(f"dev_{self.me}", None)
        if self.saved.get("remote"):
            if not mine or self.saved.get("told") != [mine["v"], name]:
                v = secrets.token_hex(6)
                await self.sync.drive.write(f"dev_{self.me}", seal(key, pack({"name": name}), f"dev_{self.me}|{v}"), {"v": v}, mine["id"] if mine else "")
                await self.keep(told=[v, name])
        elif mine:
            await self.sync.drive.remove(mine["id"])
        pcs = {}
        for n, f in sorted(there.items(), key=lambda x: x[1].get("createdTime", "")):
            id_ = n[4:]
            if self.pcs.get(id_, {}).get("v") == f["v"]:
                pcs[id_] = self.pcs[id_]
            elif raw := await self.sync.drive.read(f["id"]):
                try:
                    pcs[id_] = {"name": str(json.loads(unseal(key, raw, f"{n}|{f['v']}"))["name"])[:60], "v": f["v"]}
                except (Wrong, ValueError, KeyError, TypeError):
                    pass
        pcs = {id_: p for id_, p in {p["name"]: (id_, p) for id_, p in pcs.items()}.values()}  # a PC that was set up anew: only what it is now
        if pcs != self.pcs:
            self.pcs = pcs
            await self.keep(pcs=pcs)

    async def leave(self) -> None:
        """Signing out: nobody can write to this PC any more."""
        for f in await self.sync.drive.files() if self.saved.get("remote") else []:
            if f["name"] == f"dev_{self.me}":
                await self.sync.drive.remove(f["id"])
        self.pcs = {}
        await self.keep(remote=False, told=None, out={}, jobs={}, pcs={})

    # looking for post --------------------------------------------------------
    async def _watch(self) -> None:
        pause = 1
        while True:
            busy = any(o["state"] not in ("off", "error") for o in self.out.values())
            try:
                async with asyncio.timeout(NEAR if busy else LISTEN * pause):
                    await self.wake.wait()
            except TimeoutError:
                pass
            self.wake.clear()
            if not self.able or not (busy or self.saved.get("remote")):
                continue
            try:
                await self.look()
                pause = 1
            except DriveError as e:
                pause = min(pause * 2, 10)
                if isinstance(e, SignedOut):
                    self.sync.trouble(e)
            except Exception as e:  # noqa: BLE001 - one bad letter must not end this
                self.app.log.warning("messages from other devices: %s", e)

    async def look(self) -> None:
        files, now = await self.sync.drive.post(self.me)
        for f in sorted(files, key=lambda x: x.get("createdTime", "")):
            if ASK.fullmatch(f["name"]):
                await self._take(f, now)
        answers = {f["name"]: f for f in files if f["name"].startswith("ans_")}
        for i, o in list(self.out.items()):
            await self._hear(i, o, answers.pop(f"ans_{i}", None))
        for f in answers.values():
            if age(f, now) > 86400:
                await self.sync.drive.remove(f["id"])

    async def _open(self, f: dict[str, Any]) -> dict[str, Any] | None:
        raw, key = await self.sync.drive.read(f["id"]), self.sync.key
        try:
            d = json.loads(unseal(key, raw, f"{f['name']}|{f['v']}")) if raw and key else None
        except (Wrong, ValueError):
            return None
        return d if isinstance(d, dict) else None

    async def _post(self, name: str, to: str, what: dict[str, Any], id_: str = "") -> str:
        if not self.sync.key:
            raise DriveError("Sign in first.")
        v = secrets.token_hex(6)
        return await self.sync.drive.write(name, seal(self.sync.key, pack(what), f"{name}|{v}"), {"v": v, "to": to}, id_)

    # as the PC that does the work ----------------------------------------------
    async def _take(self, f: dict[str, Any], now: float) -> None:
        name, done = f["name"][4:], self.saved.get("done", [])
        if age(f, now) > TOO_OLD or not self.saved.get("remote"):
            if age(f, now) > 86400:
                await self.sync.drive.remove(f["id"])
            return  # its sender takes it back
        d = await self._open(f)
        if not d or name in done or d.get("to") != self.me or not await self.sync.drive.remove(f["id"]):
            return
        await self.keep(done=[*done[-300:], name])
        back = str(d.get("from", ""))
        try:
            match d.get("what"):
                case "send":
                    self._go(self._work(name, back, d))
                case "file":
                    self._go(self._bring(name, back, d))
                case "answer":
                    await self._answer(d)
                case "stop":
                    for r in [r for r in self.app.runs.active.values() if r.thread_id == d.get("thread")]:
                        await self.app.runs.stop(r.id)
                    for r in await self.app.db.all("SELECT id FROM runs WHERE thread_id=? AND status='awaiting_human'", str(d.get("thread"))):
                        await self.app.runs.stop(r["id"])
        except (RuntimeError, ValueError, LookupError) as e:  # answered here in the meantime, for example
            self.app.log.info("from another device: %s", e)

    async def _answer(self, d: dict[str, Any]) -> None:
        id_, action = str(d.get("id")), str(d.get("action"))
        if d.get("kind") == "check":
            row = await self.app.db.get("runs", id_)
            if row and row["thread_id"] == d.get("thread"):
                await self.app.runs.decide(id_, action, str(d.get("text", "")), None)
        elif action in ("allow", "allow_run", "deny") and (item := self.app.approvals.open.get(id_)) and item[1]["thread_id"] == d.get("thread"):
            self.app.approvals.answer(id_, action)

    async def _thread(self, d: dict[str, Any]) -> str:
        """The chat it belongs to. A new one is made with what this PC allows, never with what the other device says."""
        app, id_ = self.app, str(d["thread"])
        if not re.fullmatch(r"thr_\w{1,40}", id_):
            raise ValueError("This chat is unknown here.")
        t = await app.db.get("threads", id_)
        if t and t["config"].get("mode") == "overlay":
            raise ValueError(f"{app.settings['agent']['name']} only takes this on the PC itself. Start a new chat instead.")
        android = {"device": ANDROID if d.get("android") else ""}
        if t:
            await app.db.update("threads", id_, archived=0, config={**t["config"], **android})
            return id_
        want, now = d.get("config") or {}, time.time()
        mode = want.get("mode") if want.get("mode") in ("auto", "chat", "pipeline") else "auto"
        space = await app.db.one("SELECT id FROM workspaces ORDER BY created")
        t = {"id": id_, "title": str(d.get("title") or d["text"])[:200], "kind": "room" if mode == "pipeline" else "chat", "workspace_id": space["id"], "archived": 0, "created": now, "updated": now,
             "config": {"mode": mode, "role": str(want.get("role", "")), "model": "auto", "effort": "auto", "permission": app.settings["general"]["permission"],
                        "pipeline": str(want.get("pipeline", "")), "team": {}, **android}}
        await app.db.insert("threads", **t)
        app.emit_thread(t)
        return id_

    async def _work(self, name: str, back: str, d: dict[str, Any]) -> None:
        job: dict[str, Any] = {"to": back, "thread": str(d.get("thread"))}
        try:
            job["file"] = await self._post(f"ans_{name}", back, {"state": "working", "text": ""})
            await self._same()  # what was written in this chat elsewhere comes first
            id_ = await self._thread(d)
            pictures = [{"media_type": str(i["media_type"]), "data": str(i["data"])} for i in (d.get("images") or [])[:6] if str(i.get("media_type")).startswith("image/")]
            job["run"] = await self.app.runs.send(id_, str(d["text"]), pictures)
        except (RuntimeError, ValueError, LookupError, TypeError, AttributeError) as e:
            await self._post(f"ans_{name}", back, {"state": "error", "text": str(e) or "That did not work."}, job.get("file", ""))
            return
        await self.keep(jobs={**self.saved.get("jobs", {}), name: job})
        await self._follow(name, job)

    async def _state(self, job: dict[str, Any]) -> dict[str, Any]:
        app, row = self.app, await self.app.db.get("runs", job["run"])
        if not row:
            return {"state": "error", "text": "This chat no longer exists there."}
        if q := next((i for _, i in app.approvals.open.values() if i["run_id"] == row["id"]), None):
            return {"state": "question", "text": "", "question": {**{k: q[k] for k in ("id", "run_id", "thread_id", "role", "tool", "title", "risk")}, "kind": "approval", "args": q["args"]}}
        if row["id"] not in app.runs.active:
            if row["status"] == "awaiting_human":
                return {"state": "question", "text": "", "question": {"id": row["id"], "kind": "check"}}
            if row["status"] in OVER:
                return {"state": row["status"], "text": row["error"] or ""}
        parts = [p for t in app.turns(job["thread"]) for p in t.parts]
        now = next((p.get("title") if p["type"] == "tool" else p["text"].strip()[-200:] for p in reversed(parts) if p["type"] == "tool" or (p["type"] == "text" and p["text"].strip())), "")
        return {"state": "working", "text": now or ""}

    async def _same(self) -> None:
        """A whole round of saving that begins now."""
        for _ in range(200):
            if not self.sync.lock.locked():
                break
            await asyncio.sleep(.3)
        await self.sync.run()

    async def _follow(self, name: str, job: dict[str, Any]) -> None:
        """Tells the other device how far it is, until it is finished."""
        told: dict[str, Any] = {}
        when, trouble = 0.0, 0
        while True:
            now = await self._state(job)
            over = now["state"] in OVER
            wait = 5 if now["state"] == told.get("state") == "working" else 0
            if (now != told and time.time() - when >= wait) or time.time() - when > 60:
                try:
                    if over or (now["state"] == "question" and now["question"]["kind"] == "check" and now != told):
                        await self._same()  # the chat itself first, so it is there when the other device hears of it
                    job["file"] = await self._post(f"ans_{name}", job["to"], now, job.get("file", ""))
                    told, when, trouble = now, time.time(), 0
                except DriveError:
                    trouble += 1
                    if trouble > 200:
                        over, told = True, now
                    await asyncio.sleep(10)
            if over and told == now:
                break
            await asyncio.sleep(STEP)
        await self.keep(jobs={k: v for k, v in self.saved.get("jobs", {}).items() if k != name})

    async def _bring(self, name: str, back: str, d: dict[str, Any]) -> None:
        """A finished app for the device that asked. Only files that OmniHub itself handed over in this very chat."""
        id_ = await self._post(f"ans_{name}", back, {"state": "working", "text": ""})
        try:
            rows = await self.app.db.all("SELECT parts FROM messages WHERE thread_id=?", str(d.get("thread")))
            file = next((p["file"] for r in rows for p in r["parts"] if p.get("type") == "tool" and p.get("file") and p["file"]["path"] == d.get("path")), None)
            if not file:
                raise ValueError("That file is not from this chat.")
            from .tools import inside
            p: Path = inside(await self.app.workspace_path(file.get("workspace_id")), file["path"])
            if not p.is_file():
                raise ValueError("That file is no longer there.")
            if p.stat().st_size > FILE:
                raise ValueError("That file is too big to send. Get it on the same Wi-Fi instead.")
            now = {"state": "file", "text": "", "name": p.name, "data": base64.b64encode(await asyncio.to_thread(p.read_bytes)).decode()}
        except (ValueError, OSError, PermissionError) as e:
            now = {"state": "error", "text": str(e)}
        await self._post(f"ans_{name}", back, now, id_)

    # as the device that asks ------------------------------------------------------
    async def send(self, to: str, thread: str, text: str, images: list[dict[str, str]], title: str, config: dict[str, Any]) -> None:
        if to not in self.pcs:
            raise ValueError("That PC does not take messages from other devices.")
        if sum(len(i["data"]) for i in images) > PICTURES:
            raise ValueError("These pictures are too big to send. Take fewer.")
        i = secrets.token_hex(8)
        file = await self._post(f"ask_{i}", to, {"what": "send", "to": to, "from": self.me, "thread": thread, "text": text, "images": images, "title": title, "config": config})
        for k in [k for k, o in self.out.items() if o["thread"] == thread and o["state"] in ("off", "error")]:
            del self.out[k]
        self.out[i] = {"to": to, "name": self.pcs[to]["name"], "thread": thread, "text": text, "state": "sending", "at": time.time(), "heard": time.time(), "file": file}
        await self._told()

    async def tell(self, thread: str, what: str, **more: Any) -> None:
        """An answer, or stop."""
        i, o = next(((i, o) for i, o in reversed(self.out.items()) if o["thread"] == thread), ("", None))
        if not o:
            return
        if what == "forget" or (what == "stop" and o["state"] in ("sending", "off", "error", "lost") and (o["state"] != "sending" or await self.sync.drive.remove(o["file"]))):
            self.out.pop(i, None)
        else:
            await self._post(f"ask_{secrets.token_hex(8)}", o["to"], {"what": what, "to": o["to"], "from": self.me, "thread": thread, **more})
            o |= {"state": "working", "question": None, "note": ""}
        await self._told()

    async def _told(self) -> None:
        await self.keep()
        self.sync.push()
        self.wake.set()

    async def _hear(self, i: str, o: dict[str, Any], f: dict[str, Any] | None) -> None:
        was = json.dumps(o)
        if o["state"] in ("off", "error"):
            return
        if f and f["v"] != o.get("v"):
            if not (d := await self._open(f)):
                return
            o |= {"v": f["v"], "heard": time.time(), "state": d["state"], "note": str(d.get("text", ""))[:600], "question": d.get("question")}
            if d["state"] in OVER:
                await self.sync.drive.remove(f["id"])
                await self._same()
                if d["state"] == "error":
                    o["state"] = "error"
                else:
                    self.out.pop(i, None)
        elif not f and o["state"] == "sending" and time.time() - o["at"] > GIVE_UP:
            if await self.sync.drive.remove(o["file"]):
                o["state"] = "off"
            else:  # somebody took it at the last moment
                o |= {"state": "working", "heard": time.time()}
        elif o["state"] in ("working", "question") and time.time() - o["heard"] > SILENT:
            o["state"] = "lost"
        if json.dumps(o) != was or i not in self.out:
            await self.keep()
            self.sync.push()
