"""The same chats, memories and settings on every device a person signs in on, and backup files. Everything is locked with their passphrase before it leaves (locked.py).
frontend/src/device/sync.ts does the same on Android, with the same shapes."""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import secrets
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .db import new_id
from .drive import Drive, DriveError, SignedOut
from .far import DEV, Far
from .locked import Wrong, new_lock, open_lock, pack, seal, unseal
from .providers.registry import KEYED

if TYPE_CHECKING:
    from .core import App

KEY = "sync-key"  # in the vault: what opens the data on this PC, so the passphrase is only asked for once
OURS = re.compile(r"^(settings|keys|mem_\w{1,40}|thr_\w{1,40})$")
SAME = {"general": ("enter", "notify"), "agent": ("speed", "instructions", "name", "sounds", "talk", "think", "calm", "hat"), "voice": ("language", "speak", "rate", "character")}
MESSAGE = ("id", "run_id", "kind", "role_id", "role_name", "model", "content", "parts", "usage", "status", "created")
ARTIFACT = ("id", "run_id", "name", "kind", "content", "created")
LOOK, ASK = 30, 300  # seconds between looking for changes here, and asking whether there are new ones elsewhere


def mark(value: Any) -> str:
    return hashlib.sha256(pack(value).encode()).hexdigest()[:16]


def version() -> str:
    return f"{int(time.time() * 1000):013d}-{secrets.token_hex(3)}"


def bare(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Without the picked models: those depend on what a device is connected to."""
    out = []
    for x in items:
        x = {k: v for k, v in x.items() if k != "model"}
        if "stages" in x:
            x["stages"] = [{**s, **({"agents": bare(s["agents"])} if "agents" in s else {})} for s in x["stages"]]
        out.append(x)
    return out


def picked(new: list[dict[str, Any]], mine: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The models this device had picked, put back."""
    old = {x.get("id") or x.get("role"): x for x in mine}
    out = []
    for x in new:
        o = old.get(x.get("id") or x.get("role"), {})
        x = {**x, **({"model": o["model"]} if o.get("model") else {})}
        if "stages" in x:
            was = {s["id"]: s for s in o.get("stages", [])}
            x["stages"] = [{**s, **({"agents": picked(s["agents"], was.get(s["id"], {}).get("agents", []))} if "agents" in s else {})} for s in x["stages"]]
        out.append(x)
    return out


class Records:
    """What there is to keep, piece by piece."""
    def __init__(self, app: App):
        self.app = app

    async def marks(self, keys: bool, only: str = "") -> dict[str, str]:
        """A short sign for every piece, or for one. It changes when the piece does."""
        app, busy = self.app, {x.thread_id for x in self.app.runs.active.values()}
        out = {"settings": mark(self.settings())} if only in ("", "settings") else {}
        if keys and only in ("", "keys"):
            out["keys"] = mark(await self.keys())
        for m in await app.db.all("SELECT * FROM memories WHERE ?1='' OR id=?1", only):
            out[m["id"]] = mark([m["title"], m["content"], bool(m["pinned"])])
        for t in await app.db.all("SELECT t.id, t.title, t.updated, count(m.id) AS n, max(m.created) AS last, (SELECT max(updated) FROM runs r WHERE r.thread_id=t.id) AS ran "
                                  "FROM threads t LEFT JOIN messages m ON m.thread_id=t.id WHERE t.archived=0 AND (?1='' OR t.id=?1) GROUP BY t.id", only):
            if t["n"]:
                out[t["id"]] = "busy" if t["id"] in busy else mark([t["title"], t["updated"], t["n"], t["last"], t["ran"]])
        return out

    def settings(self) -> dict[str, Any]:
        s = self.app.settings
        return {**{k: s[k] for k in ("global_rules", "model_rules", "limits", "endpoints")}, "roles": bare(s["roles"]), "pipelines": bare(s["pipelines"]),
                **{k: {f: s[k][f] for f in names} for k, names in SAME.items()},
                "plugins": [{"name": c["name"], "transport": "http", "url": c["url"], "sign": c.get("sign", "")} for c in s["mcp_servers"] if c["transport"] == "http"]}

    async def keys(self) -> dict[str, str]:
        ids = [*KEYED, "openrouter", *(e["id"] for e in self.app.settings["endpoints"])]
        return {i: v for i in ids if (v := await asyncio.to_thread(self.app.vault.get, f"provider:{i}"))}

    async def read(self, id_: str) -> Any:
        db = self.app.db
        if id_ == "settings":
            return self.settings()
        if id_ == "keys":
            return await self.keys()
        if id_.startswith("mem_"):
            m = await db.get("memories", id_)
            return {**{k: m[k] for k in ("title", "content", "source", "created", "updated")}, "pinned": bool(m["pinned"])}
        t = await db.get("threads", id_)
        t["config"] = {"home": self.app.sync.far.home(), **t["config"]}  # where its files are
        return {"thread": {k: t[k] for k in ("title", "kind", "config", "created", "updated")},
                "messages": [{k: m[k] for k in MESSAGE} for m in await db.all("SELECT * FROM messages WHERE thread_id=? ORDER BY created, rowid", id_)],
                "artifacts": [{k: a[k] for k in ARTIFACT} for a in await db.all("SELECT * FROM artifacts WHERE thread_id=? ORDER BY created", id_)]}

    async def put(self, id_: str, new: Any, both: bool, first: bool, backup: bool = False) -> bool:
        """Takes over what came from elsewhere. both: it was changed here too. first: this device never saw it. True when this device now knows more than the other."""
        if id_ == "settings":
            return await self._put_settings(new, both, first or backup, backup)
        if id_ == "keys":
            return await self._put_keys(new, both or first)
        if id_.startswith("mem_"):
            return await self._put_memory(id_, new, both, backup)
        return await self._put_chat(id_, new, both, backup)

    async def _put_settings(self, new: dict[str, Any], both: bool, join: bool, backup: bool) -> bool:
        app, mine = self.app, self.settings()
        if both and not join:
            return True  # the latest change was made here
        if join:
            for k, by in (("roles", "id"), ("pipelines", "id"), ("endpoints", "id"), ("plugins", "url")):
                have = {x[by] for x in new.get(k, [])}
                new = {**new, k: [*new.get(k, []), *(x for x in mine[k] if x[by] not in have)]}
            new = {**new, "model_rules": {**mine["model_rules"], **new.get("model_rules", {})}}
        s = app.settings
        patch = {k: new[k] for k in ("global_rules", "model_rules", "limits", "endpoints") if k in new} | {k: {f: v for f, v in new.get(k, {}).items() if f in names} for k, names in SAME.items()}
        patch |= {k: picked(new[k], s[k]) for k in ("roles", "pipelines") if k in new}
        want = {p["url"]: p for p in new.get("plugins", []) if re.match(r"https?://", str(p.get("url", "")))}
        keep = [c for c in s["mcp_servers"] if c["transport"] != "http" or c["url"] in want]
        for url, p in want.items():
            if not any(c.get("url") == url for c in keep):  # a backup file never starts a plugin by itself
                keep.append({"id": new_id("mcp"), "name": str(p["name"])[:60], "transport": "http", "url": url, "enabled": not backup, **({"sign": "browser"} if p.get("sign") else {})})
        gone = [c["id"] for c in s["mcp_servers"] if c not in keep]
        await app.save_settings({**patch, "mcp_servers": keep})
        for i in gone:
            await asyncio.to_thread(app.mcp.forget, i)
        app.push_mcp()
        return join and mark(self.settings()) != mark(new)

    async def _put_keys(self, new: dict[str, str], join: bool) -> bool:
        app, mine = self.app, await self.keys()
        for i, v in new.items():
            if mine.get(i) != v and re.fullmatch(r"[\w.-]{1,80}", i) and isinstance(v, str) and not (join and i in mine):
                await asyncio.to_thread(app.vault.set, f"provider:{i}", v)
                await app.auto.renew(i)
        if not join:
            for i in set(mine) - set(new):
                await asyncio.to_thread(app.vault.delete, f"provider:{i}")
        app.auto.forget()
        app.bus.emit("providers.changed")
        return join and await self.keys() != new

    async def _put_memory(self, id_: str, new: dict[str, Any], both: bool, backup: bool) -> bool:
        db, old = self.app.db, await self.app.db.get("memories", id_)
        row = {"title": str(new["title"]), "content": str(new["content"]), "pinned": int(bool(new["pinned"])), "source": str(new.get("source", "user")), "updated": float(new["updated"])}
        if old and (both or backup) and old["updated"] >= row["updated"]:
            return True
        if old:
            await db.update("memories", id_, **row)
        else:
            await db.insert("memories", id=id_, created=float(new.get("created") or row["updated"]), **row)
        await self.app.push("memories")
        return False

    async def _put_chat(self, id_: str, new: dict[str, Any], both: bool, backup: bool) -> bool:
        """Two devices can go on with the same chat. Then it gets the messages of both."""
        app, db, t = self.app, self.app.db, new["thread"]
        old = await db.get("threads", id_)
        title, when = str(t["title"])[:200], float(t["updated"])
        if old:
            title = old["title"] if both and old["updated"] >= when else title
            await db.update("threads", id_, title=title, updated=max(old["updated"], when), archived=0)
        else:
            allowed = app.settings["general"]["permission"]
            config = {**t["config"], "model": "auto", "team": {}, "permission": "ask" if backup and allowed == "bypass" else allowed}
            for k in ("device", "place", *(["home"] if backup else [])):
                config.pop(k, None)
            space = await db.one("SELECT id FROM workspaces ORDER BY created")
            await db.insert("threads", id=id_, title=title, kind="room" if t.get("kind") == "room" else "chat", workspace_id=space["id"], config=config, archived=0,
                            created=float(t.get("created") or when), updated=when)
        app.emit_thread(await db.get("threads", id_))
        have = {m["id"]: m for m in await db.all("SELECT * FROM messages WHERE thread_id=?", id_)}
        for m in new["messages"]:
            row = {k: m.get(k) for k in MESSAGE} | {"thread_id": id_, "content": m.get("content") or "", "status": "interrupted" if m.get("status") == "streaming" else m.get("status") or "done"}
            was = have.get(m["id"])
            if was and (both or all(was[k] == row[k] for k in ("content", "status", "parts"))):
                continue
            if was:
                await db.update("messages", m["id"], **{k: v for k, v in row.items() if k != "id"})
            else:
                await db.insert("messages", **row)
            app.bus.emit("message.new", message=row)
        arts = {a["id"] for a in await db.all("SELECT id FROM artifacts WHERE thread_id=?", id_)}
        for a in new.get("artifacts", []):
            if a["id"] not in arts:
                await db.insert("artifacts", **{k: a.get(k) for k in ARTIFACT}, thread_id=id_)
        return bool(set(have) - {m["id"] for m in new["messages"]} or arts - {a["id"] for a in new.get("artifacts", [])} or (both and old and title != t["title"]))

    async def drop(self, id_: str) -> None:
        if id_.startswith("mem_"):
            await self.app.db.delete("memories", id_)
            await self.app.push("memories")
        elif id_.startswith("thr_"):
            await self.app.db.update("threads", id_, archived=1)
            self.app.bus.emit("thread.delete", id=id_)


class Sync:
    def __init__(self, app: App):
        self.app, self.records, self.drive = app, Records(app), Drive(app.vault)
        self.far = Far(self)
        self.devs: dict[str, dict[str, Any]] = {}
        self.key: bytes | None = None
        self.saved: dict[str, Any] = {}
        self.stage, self.busy, self.error, self.step, self.asked = "", False, "", "", 0.0
        self.lock = asyncio.Lock()
        self.task: asyncio.Task[None] | None = None

    # what the settings page shows -----------------------------------------
    def describe(self) -> dict[str, Any]:
        s = self.saved
        state = "out" if not s.get("on") else "again" if self.stage == "again" else self.stage or "on"
        return {"available": self.drive.available, "state": state, "email": s.get("email", ""), "last": s.get("last", 0), "keys": bool(s.get("keys")),
                "busy": self.busy, "step": self.step, "error": self.error, "folder": str(self.app.config.data_dir), **self.far.describe()}

    def push(self) -> None:
        self.app.bus.emit("patch", patch={"account": self.describe()})

    async def _keep(self, **change: Any) -> None:
        self.saved = {**self.saved, **change}
        await self.app.db.set_setting("sync", self.saved)

    async def start(self) -> None:
        self.saved = await self.app.db.get_setting("sync") or {}
        if self.saved.get("on"):
            raw = await asyncio.to_thread(self.app.vault.get, KEY)
            self.key = bytes.fromhex(raw) if raw else None
            self.stage = "" if self.key else "locked"
        await self.far.start()
        self.task = asyncio.create_task(self._watch())

    async def stop(self) -> None:
        await self.far.stop()
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def _watch(self) -> None:
        await asyncio.sleep(5)
        while True:
            if self.key and self.saved.get("on") and not self.stage and not self.app.settings["general"]["local_only"]:
                try:
                    seen = self.saved.get("seen", {})
                    marks = await self.records.marks(bool(self.saved.get("keys")))
                    changed = any(m != "busy" and seen.get(i, ["", ""])[1] != m for i, m in marks.items()) or bool(set(seen) - set(marks))
                    if time.time() - self.asked > (60 if changed and self.error else 0 if changed else ASK):
                        await self.run()
                except Exception as e:  # noqa: BLE001 - it must go on tomorrow, whatever is wrong today
                    self.error = str(e)
                    self.push()
            await asyncio.sleep(LOOK)

    # signing in and out ---------------------------------------------------
    async def sign_in(self, page: str) -> str:
        def done(email: str) -> None:
            self.app.job(self._arrived(email))
        return await self.drive.begin(page, done)

    async def _arrived(self, email: str) -> None:
        if self.saved.get("email") not in (None, "", email):  # somebody else's folder: nothing of the last one counts
            await self.far.keep(remote=False, told=None, out={}, jobs={})
            self.key = None
            self.saved = {}
            await asyncio.to_thread(self.app.vault.delete, KEY)
        await self._keep(on=True, email=email)
        self.stage, self.error = "" if self.key else "locked", ""
        await self.look()

    async def look(self) -> None:
        """Is there already something in the person's folder?"""
        self.busy = True
        self.push()
        try:
            _, lock = await self._files()
            self.stage = "" if lock and self.key and lock["id"] == self.saved.get("lock") else "locked" if lock else "new"
        except DriveError as e:
            self._failed(e)
        finally:
            self.busy = False
            self.push()
        if not self.stage:
            await self.run()

    def _failed(self, e: Exception) -> None:
        self.error = str(e)
        if isinstance(e, SignedOut):
            self.stage = "again"

    def trouble(self, e: Exception) -> None:
        self._failed(e)
        self.push()

    async def unlock(self, words: str) -> None:
        """The passphrase. The first device chooses it, every other one has to know it."""
        async with self.lock:
            _, lock = await self._files()
            if lock:
                key = await asyncio.to_thread(open_lock, words, lock)
            else:
                key, lock = await asyncio.to_thread(new_lock, words)
                await self.drive.write("key", pack(lock), {"v": lock["id"]})
                _, now = await self._files()
                if now and now["id"] != lock["id"]:
                    raise ValueError("Another device chose a passphrase at the same moment. Enter that one.")
            await self._open(key, lock)
        self.app.job(self.run())

    async def _open(self, key: bytes, lock: dict[str, Any]) -> None:
        await asyncio.to_thread(self.app.vault.set, KEY, key.hex())
        self.key, self.stage, self.error = key, "", ""
        await self._keep(lock=lock["id"], **({} if self.saved.get("lock") == lock["id"] else {"seen": {}}))
        self.push()

    async def rename(self, words: str) -> None:
        """Another passphrase for the same data. Devices that are already signed in go on without it."""
        if not self.key:
            raise ValueError("Enter your passphrase first.")
        async with self.lock:
            files = [f for f in await self.drive.files() if f["name"] == "key"]
            _, lock = await asyncio.to_thread(new_lock, words, self.key)
            lock["id"] = self.saved["lock"]  # it is still the same data
            await self.drive.write("key", pack(lock), {"v": lock["id"]}, files[0]["id"] if files else "")

    async def restart(self, words: str) -> None:
        """For a forgotten passphrase: empties the folder and fills it again from this device."""
        async with self.lock:
            key, lock = await asyncio.to_thread(new_lock, words)
            for f in await self.drive.files():
                await self.drive.remove(f["id"])
            await self.drive.write("key", pack(lock), {"v": lock["id"]})
            await self._open(key, lock)
            await self._keep(seen={})
        self.app.job(self.run())

    async def sign_out(self, erase: bool) -> None:
        async with self.lock:
            if erase:
                for f in await self.drive.files():
                    await self.drive.remove(f["id"])
            try:
                await self.far.leave()
            except DriveError:  # without a connection its name stays there, but this PC no longer looks
                await self.far.keep(remote=False, told=None, out={}, jobs={})
            await self.drive.sign_out()
            await asyncio.to_thread(self.app.vault.delete, KEY)
            self.key, self.stage, self.error, self.saved = None, "", "", {}
            await self.app.db.set_setting("sync", {})
        self.push()

    async def carry_keys(self, on: bool) -> None:
        await self._keep(keys=on)
        self.push()
        self.app.job(self.run())

    # keeping everything the same -------------------------------------------
    async def _files(self) -> tuple[dict[str, dict[str, Any]], dict[str, Any] | None]:
        """The newest file of every piece, and the lock. Two devices can have made the same one at the same moment."""
        out: dict[str, dict[str, Any]] = {}
        locks, self.devs = [], {}
        for f in await self.drive.files():
            v = (f.get("appProperties") or {}).get("v", "")
            if DEV.fullmatch(f["name"]):
                self.devs[f["name"]] = {**f, "v": v}
            if f["name"] == "key":
                locks.append(f)
            elif OURS.match(f["name"]):
                f["v"], f["dead"] = v, (f.get("appProperties") or {}).get("d") == "1"
                old = out.get(f["name"])
                if old:
                    await self.drive.remove(min(old, f, key=lambda x: x["v"])["id"])
                    f = max(old, f, key=lambda x: x["v"])
                out[f["name"]] = f
        for f in sorted(locks, key=lambda x: (x.get("createdTime", ""), x["id"])):
            if raw := await self.drive.read(f["id"]):
                return out, json.loads(raw)
        return out, None

    async def run(self) -> None:
        if not self.key or self.lock.locked():
            return
        async with self.lock:
            self.busy, self.error, self.asked = True, "", time.time()
            self.push()
            try:
                await self._run(self.key)
            except (DriveError, Wrong) as e:
                self._failed(e)
            finally:
                self.busy, self.step = False, ""
                self.push()

    async def _run(self, key: bytes) -> None:
        there, lock = await self._files()
        if not lock or lock["id"] != self.saved.get("lock"):  # started over on another device
            self.stage = "locked" if lock else "new"
            return
        await self.far.meet(key, self.devs)
        seen: dict[str, list[str]] = dict(self.saved.get("seen", {}))
        here = await self.records.marks(bool(self.saved.get("keys")))
        todo = [i for i in {**here, **there, **seen} if here.get(i) != "busy"]
        order = {"settings": "0", "keys": "1"}
        todo.sort(key=lambda i: order.get(i) or ("2" if i.startswith("mem_") else "3"))
        work = [i for i in todo if self._what(i, here, there, seen)]
        broken = 0
        for n, i in enumerate(work, 1):
            what, far = self._what(i, here, there, seen), there.get(i)
            self.step = f"{n} of {len(work)}"
            if n % 5 == 1:
                self.push()
            more = what == "up"
            if what in ("down", "both"):
                raw = await self.drive.read(far["id"])
                try:
                    if raw is None:
                        continue
                    new = json.loads(unseal(key, raw, f"{i}|{far['v']}"))
                    more = await self.records.put(i, new, what == "both", i not in seen)
                    if i == "keys" and not self.saved.get("keys"):
                        await self._keep(keys=True)
                except (Wrong, ValueError, KeyError, TypeError, AttributeError):
                    broken += 1
                    continue
                now = (await self.records.marks(True, i)).get(i, "")
                if now == "busy":
                    continue
                seen[i] = [far["v"], now]
            elif what == "drop":
                await self.records.drop(i)
                if i == "keys":
                    await self._keep(keys=False)
                seen.pop(i, None)
            elif what == "bury":
                v = version()
                await self.drive.write(i, "", {"v": v, "d": "1"}, far["id"])
                seen.pop(i, None)
            elif what == "forget":
                seen.pop(i, None)
            if more:
                v, now = version(), (await self.records.marks(True, i)).get(i, "")
                await self.drive.write(i, seal(key, pack(await self.records.read(i)), f"{i}|{v}"), {"v": v, "d": "0"}, far["id"] if far else "")
                seen[i] = [v, now]
            await self._keep(seen=seen)
        await self._keep(last=time.time())
        if broken:
            self.error = f"{broken} {'thing' if broken == 1 else 'things'} from another device could not be opened. The rest is up to date."

    @staticmethod
    def _what(i: str, here: dict[str, str], there: dict[str, dict[str, Any]], seen: dict[str, list[str]]) -> str:
        """No clocks: what counts is who changed something since this device last looked."""
        far, was = there.get(i), seen.get(i)
        changed, news = i in here and (not was or was[1] != here[i]), bool(far) and (not was or was[0] != far["v"])
        if i in here:
            if not far or far["dead"]:
                return "up" if changed or not far else "drop"
            return "both" if changed and news else "up" if changed else "down" if news else ""
        if not far or far["dead"]:
            return "forget" if was else ""
        return "down" if news else "bury"

    # a backup is one file ----------------------------------------------------
    async def backup(self, words: str, keys: bool) -> Path:
        key, lock = await asyncio.to_thread(new_lock, words)
        items = []
        for i in await self.records.marks(keys):
            items.append({"id": i, "data": seal(key, pack(await self.records.read(i)), i)})
        out = self.app.config.exports / f"OmniHub backup {time.strftime('%Y-%m-%d %H%M%S')}.omnihub"
        out.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(out.write_text, pack({"omnihub": "backup", "lock": lock, "items": items}), "utf-8")
        return out

    async def restore(self, words: str, text: str) -> dict[str, int]:
        try:
            d = json.loads(text)
            if d["omnihub"] != "backup":
                raise ValueError
            lock, items = d["lock"], [(x["id"], x["data"]) for x in d["items"] if OURS.match(x["id"])]
        except (ValueError, KeyError, TypeError) as e:
            raise ValueError("This is not an OmniHub backup.") from e
        key = await asyncio.to_thread(open_lock, words, lock)
        n, busy = {"chats": 0, "memories": 0}, {x.thread_id for x in self.app.runs.active.values()}
        for i, data in items:
            if i in busy:
                continue
            await self.records.put(i, json.loads(unseal(key, data, i)), True, True, backup=True)
            if k := "chats" if i.startswith("thr_") else "memories" if i.startswith("mem_") else "":
                n[k] += 1
        return n
