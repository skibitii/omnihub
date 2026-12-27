"""HTTP and WebSocket API. Everything except the health check needs the access token."""
from __future__ import annotations

import asyncio
import base64
import hmac
import html
import io
import json
import re
import secrets
import shutil
import socket
import subprocess
import time
from urllib.parse import quote
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

import segno
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from . import __version__, exporter
from .core import App
from .db import new_id
from .mcp_client import wants_sign_in
from .drive import DriveError
from .plugins import CATALOG, GROUPS
from .providers.base import ProviderError
from .providers.local import check_gguf
from .providers.openrouter import SignIn
from . import makeapp, win
from .tools import SKIP_DIRS, inside
from .vault import VaultError
from .voice import PACKS, Listener

# The Android app and the development server are separate origins. The token, not the origin, is what grants access.
ORIGINS = ["http://app.local", "http://localhost:5173"]


class NewThread(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    config: dict[str, Any]
    workspace_id: str | None = None


class Setup(BaseModel):
    console: bool = False


class AccountIn(BaseModel):
    words: str = ""
    text: str = ""
    on: bool = False


class ThreadPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    config: dict[str, Any] | None = None
    archived: bool | None = None


class Image(BaseModel):
    media_type: Literal["image/jpeg", "image/png", "image/webp", "image/gif"]
    data: str = Field(max_length=14_000_000)


class Send(BaseModel):
    text: str = Field(min_length=1, max_length=400_000)
    images: list[Image] = Field(default_factory=list, max_length=6)


class FarIn(BaseModel):
    to: str = ""
    thread: str = ""
    text: str = ""
    title: str = ""
    config: dict[str, Any] = {}
    images: list[Image] = Field(default_factory=list, max_length=6)
    id: str = ""
    kind: str = ""
    action: str = ""
    on: bool = False


class Decision(BaseModel):
    action: Literal["approve", "changes", "feedback", "swap"]
    text: str = ""
    team: dict[str, str] | None = None


class Answer(BaseModel):
    action: Literal["allow", "allow_run", "deny"]
    note: str = ""


class Text(BaseModel):
    text: str = Field(max_length=4000)


class Typing(BaseModel):
    on: bool


class Value(BaseModel):
    value: str = Field(min_length=1, max_length=20_000)


class Words(BaseModel):
    text: str = Field(min_length=3, max_length=4000)


class Endpoint(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    base_url: str = Field(pattern=r"^https?://\S+$")
    key: str = ""


class Mcp(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    transport: Literal["stdio", "http", "sse"]
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    url: str | None = None
    env: dict[str, str] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    sign: Literal["", "browser", "key"] = ""


class Model(BaseModel):
    model: str = Field(min_length=1)


class PathIn(BaseModel):
    path: str = ""


class ExportIn(PathIn):
    files: bool = False


class ImportIn(PathIn):
    settings: bool = False


class Say(BaseModel):
    text: str
    who: str
    rate: float = 1.0


class MemoryIn(BaseModel):
    title: str | None = None
    content: str | None = Field(default=None, min_length=1, max_length=20_000)
    pinned: bool | None = None


OK = {"ok": True}
BACK = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>OmniHub</title>
<style>body{margin:0;min-height:100vh;display:grid;place-content:center;padding:24px;background:#18191c;color:#ededf0;font:17px/1.5 system-ui}h1{font-size:30px;margin:0 0 8px}p{margin:0;color:#a5a7af;max-width:42ch}</style>
<h1>{title}</h1><p>{text}</p></html>"""


def create(app: App) -> FastAPI:
    @asynccontextmanager
    async def life(_: FastAPI):
        await app.start()
        yield
        await app.stop()

    api = FastAPI(title="OmniHub", version=__version__, lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)
    api.add_middleware(CORSMiddleware, allow_origins=ORIGINS, allow_methods=["*"], allow_headers=["authorization", "content-type"])

    signin = SignIn()

    def good(token: str) -> bool:
        return hmac.compare_digest(token.encode(), app.config.token.encode())

    async def auth(req: Request) -> None:
        if not good(req.headers.get("authorization", "").removeprefix("Bearer ")):
            raise HTTPException(401, "This device is not paired. Pair it again from your PC.")

    for kind, code in ((ValueError, 400), (RuntimeError, 409), (LookupError, 404), (OSError, 400), (ProviderError, 400), (VaultError, 500)):
        api.add_exception_handler(kind, lambda _, e, code=code: JSONResponse({"detail": str(e) or type(e).__name__}, code))

    @api.get("/api/health")
    async def health() -> dict[str, Any]:
        return {"status": "ok", "version": __version__, "database": await app.db.pragma("journal_mode"),
                "synchronous": await app.db.pragma("synchronous"), "recovered_from_crash": app.dirty}

    r = APIRouter(prefix="/api", dependencies=[Depends(auth)])

    @r.get("/ping")
    async def ping():
        return OK

    @r.get("/state")
    async def state():
        return await app.state()

    # chats ---------------------------------------------------------------
    @r.post("/threads")
    async def new_thread(b: NewThread):
        now = time.time()
        t = {"id": new_id("thr"), "title": b.title, "kind": "room" if b.config.get("mode") == "pipeline" else "chat",
             "workspace_id": b.workspace_id, "config": b.config, "archived": 0, "created": now, "updated": now}
        await app.db.insert("threads", **t)
        app.emit_thread(t)
        return t

    async def thread(id_: str) -> dict[str, Any]:
        if not (t := await app.db.get("threads", id_)):
            raise HTTPException(404, "This chat no longer exists.")
        return t

    @r.patch("/threads/{id_}")
    async def patch_thread(id_: str, b: ThreadPatch):
        t = await thread(id_)
        if b.title:
            t["title"] = b.title
        if b.config:
            t["config"] |= b.config
        if b.archived is not None:
            t["archived"] = int(b.archived)
        await app.db.update("threads", id_, title=t["title"], config=t["config"], archived=t["archived"])
        if t["archived"]:
            app.bus.emit("thread.delete", id=id_)
        else:
            app.emit_thread(t)
        return t

    @r.get("/threads/{id_}/messages")
    async def messages(id_: str):
        rows = await app.db.all("SELECT * FROM messages WHERE thread_id=? ORDER BY created, rowid", id_)
        live = {t.row["id"]: t for t in app.turns(id_)}
        return [{**m, "parts": live[m["id"]].parts} if m["id"] in live else m for m in rows]

    @r.get("/threads/{id_}/artifacts")
    async def artifacts(id_: str):
        return await app.db.all("SELECT * FROM artifacts WHERE thread_id=? ORDER BY created", id_)

    @r.get("/threads/{id_}/audit")
    async def audit(id_: str):
        return await app.db.all("SELECT id,ts,actor,tool,decision,substr(result,1,300) AS result FROM audit WHERE thread_id=? "
                                "ORDER BY id DESC LIMIT 300", id_)

    @r.post("/threads/{id_}/send")
    async def send(id_: str, b: Send):
        return {"run_id": await app.runs.send(id_, b.text, [i.model_dump() for i in b.images])}

    # runs ----------------------------------------------------------------
    @r.post("/runs/{id_}/stop")
    async def stop(id_: str):
        await app.runs.stop(id_)
        return OK

    @r.post("/runs/{id_}/resume")
    async def resume(id_: str):
        return {"thread_id": await app.runs.resume(id_)}

    @r.post("/runs/{id_}/decision")
    async def decision(id_: str, b: Decision):
        await app.runs.decide(id_, b.action, b.text, b.team)
        return OK

    @r.post("/recovery/{id_}/{what}")
    async def recovery(id_: str, what: Literal["resume", "dismiss"]):
        if what == "resume":
            return {"thread_id": await app.runs.resume(id_)}
        await app.runs.stop(id_)
        await app.push_recovery()
        return {"thread_id": ""}

    @r.post("/approvals/{id_}")
    async def approve(id_: str, b: Answer):
        if not app.approvals.answer(id_, b.action, b.note):
            raise HTTPException(409, "This was already answered.")
        return OK

    @r.post("/kill")
    async def kill():
        app.pause(False)
        routine = app.routines.stop()
        ids = await asyncio.to_thread(app.desktop.kill, "You pressed Stop.")
        for x in [x for x in app.runs.active.values() if x.kind == "overlay" and x.id not in ids]:  # busy without the mouse
            app.job(app.runs.stop(x.id, "You pressed Stop."))
            ids.append(x.id)
        return {"stopped": ids, "routine": routine}

    # Omni Agent's box ----------------------------------------------------
    @r.post("/agent/typing")
    async def typing(b: Typing):
        app.desktop.hold(20 if b.on else 0)  # it does not type over a message that is being written
        return OK

    @r.post("/agent/pause")
    async def pause(b: Typing):
        return {"working": app.pause(b.on)}

    @r.get("/agent/timers")
    async def get_timers():
        return app.timers.list

    @r.delete("/agent/timers/{id_}")
    async def end_timer(id_: str):
        app.timers.remove(id_)
        return OK

    @r.post("/agent/quick")
    async def quick(b: Text):
        return await app.quick.run(b.text)

    @r.get("/agent/routines")
    async def routines():
        return app.routines.list

    @r.post("/agent/routines/{id_}/run")
    async def run_routine(id_: str):
        if not app.settings["agent"]["ready"]:
            raise HTTPException(409, "Give Omni Agent control first.")
        return {"say": await app.routines.run(id_)}

    @r.delete("/agent/routines/{id_}")
    async def end_routine(id_: str):
        app.routines.remove(id_)
        return OK

    @r.delete("/voice/me")
    async def forget_voice():
        await asyncio.to_thread(app.ears.forget)
        return OK

    @r.get("/voice/me")
    async def my_voice():
        return await asyncio.to_thread(app.ears.knows)

    @r.post("/voice/speaking")
    async def speaking(b: Typing):
        app.hearing.deaf = app.hearing.clock() + (60 if b.on else 0.4)  # it does not take its own voice for a sound of the game
        return OK

    @r.get("/agent/sounds")
    async def sounds():
        return [{"name": k, "seconds": v.get("seconds", 0)} for k, v in app.hearing.known.items()]

    @r.delete("/agent/sounds/{name}")
    async def end_sound(name: str):
        await asyncio.to_thread(app.hearing.forget, name)
        return OK

    @r.get("/voice/output")
    async def voice_output():
        try:
            return await asyncio.to_thread(win.output)
        except Exception:  # no sound device, or not Windows
            return {"name": "", "headphones": False}

    @r.get("/voice")
    async def languages():
        return app.ears.packs()

    @r.get("/voice/own")
    async def own_voices():
        return app.mouth.public()

    @r.post("/voice/own")
    async def get_own_voices():
        if not app.mouth.ready() and app.mouth.share is None:
            async def get() -> None:
                tell = lambda: app.bus.emit("voice.own", own=app.mouth.public())
                await app.mouth.get(tell)
                tell()
            app.job(get())
        return app.mouth.public()

    @r.post("/voice/say")
    async def say(b: Say):
        try:
            return {"sound": base64.b64encode(await asyncio.to_thread(app.mouth.say, b.text[:1200], b.who, b.rate)).decode()}
        except (LookupError, RuntimeError) as e:
            raise HTTPException(409, str(e)) from None

    @r.post("/voice/{pack}")
    async def get_language(pack: str):
        if pack not in PACKS or app.ears.ready(pack) or pack in app.ears.getting:
            return OK

        async def get() -> None:
            tell = lambda error="": app.bus.emit("voice.packs", packs=app.ears.packs(), error=error)
            try:
                await app.ears.get(pack, tell)
                tell()
            except Exception as e:
                tell(f"The download did not work: {str(e) or type(e).__name__}")
        app.job(get())
        return OK

    @r.post("/agent/clear")
    async def clear_marks():
        app.bus.emit("agent.marks", marks=[])
        return OK

    # models --------------------------------------------------------------
    @r.get("/providers")
    async def providers():
        found = await app.registry.describe()
        app.auto.learn(found)
        return found

    @r.post("/providers/claude-code/setup")
    async def claude_setup(b: Setup):
        if app.setting_up:
            raise HTTPException(409, "The Claude Code window is already open.")
        app.setting_up, claude = True, app.registry.all["claude-code"]

        async def work() -> None:
            try:
                await claude.setup(b.console)
                if (await claude.status())["ready"]:
                    app.bus.emit("notice", text="Claude Code is connected.")
            except OSError as e:
                app.bus.emit("notice", text=f"The Claude Code window could not be opened. {e}", level="error")
            finally:
                app.setting_up = False
                app.auto.forget()
                app.bus.emit("providers.changed")
        app.job(work())
        return OK

    @r.put("/keys/{provider}")
    async def set_key(provider: str, b: Value):
        if provider not in app.registry.all:
            raise HTTPException(404, "Unknown provider.")
        await asyncio.to_thread(app.vault.set, f"provider:{provider}", b.value.strip())
        await app.auto.renew(provider)
        app.bus.emit("providers.changed")
        return OK

    @r.delete("/keys/{provider}")
    async def delete_key(provider: str):
        if provider == "chatgpt":
            if not await app.registry.chatgpt.sign_out():
                app.bus.emit("notice", text="You are signed out here, but ChatGPT could not be told. You can also disconnect OmniHub in ChatGPT's settings.", level="info")
        await asyncio.to_thread(app.vault.delete, f"provider:{provider}")
        app.auto.forget()
        app.bus.emit("providers.changed")
        return OK

    @r.post("/signin/{provider}")
    async def sign_in(req: Request, provider: Literal["openrouter", "chatgpt"], other: bool = False):
        if not req.client or req.client.host != "127.0.0.1":
            raise HTTPException(403, "Sign in on the PC itself. The browser has to come back to it.")
        if provider == "chatgpt":
            return {"url": await asyncio.to_thread(app.registry.chatgpt.start, app.config.port, other)}
        return {"url": signin.start(app.config.port)}

    @api.get("/auth/callback")
    async def chatgpt_back(req: Request):
        if not req.client or req.client.host != "127.0.0.1":
            raise HTTPException(404, "Not found")
        try:
            await app.registry.chatgpt.finish(dict(req.query_params))
        except (ProviderError, VaultError) as e:
            return HTMLResponse(BACK.replace("{title}", "That did not work").replace("{text}", html.escape(str(e))), 400)
        await app.auto.renew("chatgpt")
        app.bus.emit("providers.changed")
        plan = app.registry.chatgpt.plan
        app.bus.emit("notice", text="You are signed in with ChatGPT." if plan else "You are signed in with ChatGPT, but OmniHub may not use your plan. Sign in again and allow it, or connect another AI.", level="info")
        return HTMLResponse(BACK.replace("{title}", "You are signed in").replace("{text}", "Close this page and go back to OmniHub. " + ("It is ready to use." if plan else "It may not use your ChatGPT plan yet.")))

    @api.get("/signin/{ticket}")
    async def signed_in(req: Request, ticket: str, code: str = ""):
        if not req.client or req.client.host != "127.0.0.1":
            raise HTTPException(404, "Not found")
        try:
            await asyncio.to_thread(app.vault.set, "provider:openrouter", await signin.finish(ticket, code))
        except ProviderError as e:
            return HTMLResponse(BACK.replace("{title}", "That did not work").replace("{text}", str(e)), 400)
        await app.auto.renew("openrouter")
        app.bus.emit("providers.changed")
        app.bus.emit("notice", text="You are signed in to OpenRouter.", level="info")
        return HTMLResponse(BACK.replace("{title}", "You are signed in").replace("{text}", "Close this page and go back to OmniHub. It is ready to use."))

    @r.post("/workflows/draft")
    async def draft(b: Words):
        return await app.auto.compose(b.text)

    @r.post("/endpoints")
    async def add_endpoint(b: Endpoint):
        id_ = re.sub(r"[^a-z0-9]+", "-", b.name.lower()).strip("-") + "-" + secrets.token_hex(2)
        if b.key.strip():
            await asyncio.to_thread(app.vault.set, f"provider:{id_}", b.key.strip())
        await app.save_settings({"endpoints": [*app.settings["endpoints"], {"id": id_, "name": b.name, "base_url": b.base_url.rstrip("/")}]})
        return {"id": id_}

    @r.delete("/endpoints/{id_}")
    async def delete_endpoint(id_: str):
        await app.save_settings({"endpoints": [e for e in app.settings["endpoints"] if e["id"] != id_]})
        await asyncio.to_thread(app.vault.delete, f"provider:{id_}")
        return OK

    def pull_job(name: str, steps: Any) -> None:
        if app.pulling:
            raise HTTPException(409, "Another download is running.")
        app.pulling = True

        async def work() -> None:
            last = 0.0
            pull: dict[str, Any] = {"model": name, "status": "Starting", "percent": None}
            try:
                async for ev in steps:
                    total = ev.get("total")
                    pull = {"model": name, "status": ev.get("status", ""), "percent": 100 * ev.get("completed", 0) / total if total else None}
                    if time.monotonic() - last > 0.25:
                        last = time.monotonic()
                        app.bus.emit("pull", pull=pull)
                app.bus.emit("pull", pull={**pull, "done": True})
                app.bus.emit("notice", text=f"{name} is ready to use.")
            except Exception as e:
                app.bus.emit("pull", pull={**pull, "done": True, "error": str(e) or type(e).__name__})
            finally:
                app.pulling = False
                app.auto.forget()
                app.bus.emit("providers.changed")
        app.job(work())

    ollama = app.registry.builtin["ollama"]

    @r.post("/ollama/pull")
    async def pull(b: Model):
        if app.registry.local_only:
            raise HTTPException(409, "Local only is on. Turn it off while you download a model.")
        pull_job(b.model, ollama.pull(b.model))
        return OK

    @r.post("/ollama/remove")
    async def remove(b: Model):
        await ollama.remove(b.model)
        return OK

    @r.post("/ollama/gguf")
    async def gguf(b: PathIn):
        path, name = await asyncio.to_thread(check_gguf, b.path.strip().strip('"'))
        pull_job(name, ollama.import_gguf(path, name))
        return OK

    # settings, plugins, memory, files --------------------------------------
    @r.patch("/settings")
    async def patch_settings(b: dict[str, Any]):
        if "mcp_servers" in b or "endpoints" in b:
            raise HTTPException(400, "Plugins and servers have their own pages.")
        return await app.save_settings(b)

    @r.get("/mcp/presets")
    async def presets():
        return {"groups": GROUPS, "plugins": CATALOG, "node": bool(shutil.which("npx"))}

    @r.post("/mcp")
    async def add_mcp(b: Mcp):
        if not (b.command if b.transport == "stdio" else b.url):
            raise HTTPException(400, "Enter the command or the web address of the server.")
        id_ = new_id("mcp")
        if b.env or b.headers:
            await asyncio.to_thread(app.vault.set, f"mcp:{id_}", json.dumps({"env": b.env, "headers": b.headers}))
        conf = {"id": id_, "name": b.name, "transport": b.transport, "enabled": True}
        conf |= {"command": b.command, "args": b.args} if b.transport == "stdio" else {"url": b.url}
        if b.transport == "http" and not b.headers and (b.sign == "browser" or await wants_sign_in(b.url or "")):
            conf["sign"] = "browser"
        await app.save_settings({"mcp_servers": [*app.settings["mcp_servers"], conf]})
        if conf.get("sign"):
            await app.mcp.apply(app.settings["mcp_servers"], id_, signing=True)
        app.push_mcp()
        return {"id": id_}

    @r.post("/mcp/{id_}/signin")
    async def signin_mcp(id_: str):
        """Opens the service's sign-in page in the browser of this PC, or tries again."""
        await app.mcp.apply(app.settings["mcp_servers"], id_, signing=True)
        app.push_mcp()
        return OK

    @r.patch("/mcp/{id_}")
    async def patch_mcp(id_: str, b: dict[str, bool]):
        await app.save_settings({"mcp_servers": [{**c, "enabled": b["enabled"]} if c["id"] == id_ else c for c in app.settings["mcp_servers"]]})
        app.push_mcp()
        return OK

    @r.delete("/mcp/{id_}")
    async def delete_mcp(id_: str):
        await app.save_settings({"mcp_servers": [c for c in app.settings["mcp_servers"] if c["id"] != id_]})
        await asyncio.to_thread(app.mcp.forget, id_)
        app.push_mcp()
        return OK

    @r.post("/memories")
    async def add_memory(b: MemoryIn):
        if not b.content:
            raise HTTPException(400, "Write something to remember.")
        await app.memory.save(b.title or b.content.strip().splitlines()[0][:60], b.content)
        return OK

    @r.patch("/memories/{id_}")
    async def patch_memory(id_: str, b: MemoryIn):
        v = b.model_dump(exclude_none=True)
        if "pinned" in v:
            v["pinned"] = int(v["pinned"])
        await app.db.update("memories", id_, **v, updated=time.time())
        await app.push("memories")
        return OK

    @r.delete("/memories/{id_}")
    async def delete_memory(id_: str):
        await app.db.delete("memories", id_)
        await app.push("memories")
        return OK

    @r.post("/workspaces")
    async def add_workspace(b: PathIn):
        p = Path(b.path.strip().strip('"')).expanduser()
        if not p.is_absolute() or not p.is_dir():
            raise HTTPException(400, "That folder does not exist.")
        p = p.resolve()
        if p == Path(p.anchor):
            raise HTTPException(400, "Choose a folder instead of a whole drive.")
        if not await app.db.one("SELECT id FROM workspaces WHERE path=?", str(p)):
            await app.db.insert("workspaces", id=new_id("wsp"), name=p.name, path=str(p), created=time.time())
        await app.push("workspaces")
        return OK

    @r.delete("/workspaces/{id_}")
    async def delete_workspace(id_: str):
        if len(await app.db.all("SELECT id FROM workspaces")) < 2:
            raise HTTPException(409, "Keep at least one workspace.")
        await app.db.delete("workspaces", id_)
        await app.push("workspaces")
        return OK

    async def space(id_: str) -> Path:
        if not await app.db.get("workspaces", id_):
            raise HTTPException(404, "This workspace was removed.")
        return await app.workspace_path(id_)

    @r.get("/workspaces/{id_}/files")
    async def files(id_: str, path: str = ""):
        root = (await space(id_)).resolve()

        def work() -> list[dict[str, Any]]:
            out = [{"name": p.name, "path": p.relative_to(root).as_posix(), "dir": p.is_dir(), "size": p.stat().st_size if p.is_file() else 0}
                   for p in inside(root, path or ".").iterdir() if p.name not in SKIP_DIRS and p.exists()]
            return sorted(out, key=lambda e: (not e["dir"], e["name"].lower()))[:2000]
        return await asyncio.to_thread(work)

    @r.get("/workspaces/{id_}/file")
    async def file(id_: str, path: str):
        p = inside(await space(id_), path)
        data = await asyncio.to_thread(lambda: p.open("rb").read(1_000_001))
        if b"\0" in data[:8000]:
            raise HTTPException(400, "This is not a text file.")
        return {"content": data[:1_000_000].decode("utf-8", "replace") + ("\n[file cut here]" if len(data) > 1_000_000 else "")}

    # one account on every device, and backups -------------------------------
    @r.post("/account/signin")
    async def account_signin(req: Request):
        if not req.client or req.client.host != "127.0.0.1":
            raise HTTPException(403, "Sign in on the PC itself. The browser has to come back to it.")
        if not app.sync.drive.available:
            raise HTTPException(400, "This copy of OmniHub is not registered with Google yet.")
        return {"url": await app.sync.sign_in(BACK)}

    # the AIs of another PC of the same person ------------------------------
    @r.post("/far/{what}")
    async def far(what: Literal["send", "answer", "stop", "forget", "allow"], b: FarIn):
        f = app.sync.far
        try:
            match what:
                case "send":
                    if not b.text.strip():
                        raise HTTPException(400, "Write something first.")
                    await f.send(b.to, b.thread, b.text, [i.model_dump() for i in b.images], b.title, b.config)
                case "answer":
                    await f.tell(b.thread, "answer", id=b.id, kind=b.kind, action=b.action, text=b.text)
                case "allow":
                    await f.allow(b.on)
                case _:
                    await f.tell(b.thread, what)
        except DriveError as e:
            raise HTTPException(502, str(e)) from e
        return OK

    @r.post("/account/{what}")
    async def account(what: Literal["unlock", "restart", "rename", "sync", "keys", "signout"], b: AccountIn):
        s = app.sync
        try:
            match what:
                case "unlock":
                    await s.unlock(b.words)
                case "restart":
                    await s.restart(b.words)
                case "rename":
                    await s.rename(b.words)
                case "keys":
                    await s.carry_keys(b.on)
                case "signout":
                    await s.sign_out(b.on)
                case _:
                    app.job(s.run() if s.key and not s.stage else s.look())
        except DriveError as e:
            raise HTTPException(502, str(e)) from e
        return OK

    @r.post("/backup")
    async def backup(b: AccountIn):
        return {"path": str(await app.sync.backup(b.words, b.on))}

    @r.post("/backup/restore")
    async def restore(b: AccountIn):
        return await app.sync.restore(b.words, b.text)

    @r.post("/export")
    async def export(b: ExportIn):
        return {"path": str(await exporter.export(app, b.path, b.files))}

    @r.post("/import")
    async def import_(b: ImportIn):
        return await exporter.import_(app, b.path, b.settings)

    # A finished file for a phone: a random link that works for 15 minutes and opens this one file only.
    shared: dict[str, tuple[Path, float]] = {}

    @r.post("/workspaces/{id_}/share")
    async def share(id_: str, path: str):
        p = inside(await space(id_), path)
        if not p.is_file():
            raise HTTPException(404, "This file was moved or deleted.")
        for k in [k for k, (_, until) in shared.items() if until < time.time()]:
            del shared[k]
        ticket = secrets.token_urlsafe(18)
        shared[ticket] = (p, time.time() + 900)
        link = f"/get/{ticket}/{quote(p.name)}"
        lan = [f"http://{ip}:{app.config.port}{link}" for ip in lan_addresses()[:1]] if app.config.host == "0.0.0.0" else []
        return {"link": link, "url": lan[0] if lan else "", "qr": qr(lan[0]) if lan else ""}

    @api.get("/get/{ticket}/{name}")
    async def get_shared(ticket: str, name: str):
        p, until = shared.get(ticket, (None, 0))
        if p is None or until < time.time() or not p.is_file():
            raise HTTPException(404, "This link has expired. Make a new one in OmniHub.")
        kind = "application/vnd.android.package-archive" if p.suffix.lower() == ".apk" else "application/octet-stream"
        return FileResponse(p, media_type=kind, filename=p.name)

    # Trying an app inside OmniHub. It is served under another host name, so it cannot reach OmniHub's own page or its access token.
    trials: dict[str, Path] = {}

    @r.post("/workspaces/{id_}/try")
    async def try_(id_: str, path: str):
        p = inside(await space(id_), path)
        if not (p / "index.html").is_file():
            raise HTTPException(404, "This app's folder was moved or deleted.")
        while len(trials) > 20:
            trials.pop(next(iter(trials)))
        ticket = secrets.token_urlsafe(18)
        trials[ticket] = p
        return {"url": f"http://localhost:{app.config.port}/try/{ticket}/index.html"}

    @api.get("/try/{ticket}/{path:path}")
    async def trial(req: Request, ticket: str, path: str):
        root = trials.get(ticket)
        if root is None or req.url.hostname != "localhost":
            raise HTTPException(404, "This preview was closed.")
        p = inside(root, path or "index.html")
        if not p.is_file():
            raise HTTPException(404, "Not found")
        return FileResponse(p, headers={"Cache-Control": "no-store"})

    @r.post("/workspaces/{id_}/install")
    async def install(req: Request, id_: str, path: str):
        p = inside(await space(id_), path)
        if p.suffix.lower() != ".exe" or not p.is_file() or not makeapp.made_here(p):
            raise HTTPException(400, "Only Windows apps made in OmniHub can be installed here.")
        await asyncio.to_thread(makeapp.install_exe, p, p.stem)
        return OK

    @r.post("/workspaces/{id_}/launch")
    async def launch(req: Request, id_: str, path: str):
        if not req.client or req.client.host != "127.0.0.1":
            raise HTTPException(403, "Only this PC can do that.")
        p = inside(await space(id_), path)
        if p.suffix.lower() != ".exe" or not p.is_file() or not makeapp.made_here(p):
            raise HTTPException(400, "Only Windows apps made in OmniHub can be opened here.")
        subprocess.Popen([str(p)], cwd=p.parent, close_fds=True)
        return OK

    # devices ---------------------------------------------------------------
    @r.get("/devices")
    async def devices():
        urls = []
        for ip in lan_addresses():
            address = f"http://{ip}:{app.config.port}"
            link = f"{address}/#pair={app.config.token}"
            urls.append({"address": address, "link": link, "qr": qr(link)})
        return {"urls": urls, "listening": app.config.host == "0.0.0.0"}

    @r.post("/devices/reset")
    async def reset_devices():
        (app.config.data_dir / "access-token").unlink(missing_ok=True)  # a new one is made at the next start
        return OK

    @r.post("/shutdown")
    async def shutdown(req: Request):
        if req.client and req.client.host != "127.0.0.1":
            raise HTTPException(403, "Only this PC can do that.")
        app.on_exit()
        return OK

    api.include_router(r)

    # OmniHub's tools for CLI agents, as a small MCP server. Each turn has its own token.
    @api.post("/mcp")
    async def mcp(req: Request):
        turn = app.hosts.get(req.headers.get("authorization", "").removeprefix("Bearer "))
        if turn is None:
            raise HTTPException(401, "This turn has ended.")
        msg = await req.json()
        if "id" not in msg:
            return Response(status_code=202)

        def reply(**x: Any) -> dict[str, Any]:
            return {"jsonrpc": "2.0", "id": msg["id"], **x}
        method, params = msg.get("method"), msg.get("params") or {}
        if method == "initialize":
            return reply(result={"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                                 "serverInfo": {"name": "omnihub", "version": __version__}})
        if method == "ping":
            return reply(result={})
        if method == "tools/list":
            return reply(result={"tools": [{"name": s.name, "description": s.description, "inputSchema": s.schema} for s in turn.toolset.specs]})
        if method == "tools/call":
            res = await turn.host_call(params["name"], params.get("arguments") or {})
            return reply(result={"isError": res.is_error, "content": [
                {"type": "text", "text": c["text"]} if c["type"] == "text" else {"type": "image", "data": c["data"], "mimeType": c["media_type"]}
                for c in res.content]})
        return reply(error={"code": -32601, "message": "Method not found"})

    @api.get("/mcp")
    async def mcp_stream():
        return Response(status_code=405)

    @api.websocket("/ws")
    async def ws(sock: WebSocket):
        await sock.accept()
        try:
            hello = await asyncio.wait_for(sock.receive_json(), 10)
        except (TimeoutError, ValueError, WebSocketDisconnect):
            return await sock.close(4401)
        if not isinstance(hello, dict) or not good(str(hello.get("token", ""))):
            return await sock.close(4401)
        q = app.bus.subscribe()

        async def pump() -> None:
            await sock.send_json({"type": "hello"})
            while True:
                batch = [await q.get()]
                if batch[0]["type"] == "message.delta":  # gather a few words, so fast models do not flood the window
                    await asyncio.sleep(0.03)
                while not q.empty():
                    batch.append(q.get_nowait())
                for ev in merge_deltas(batch):
                    await sock.send_json(ev)
        task = asyncio.create_task(pump())
        try:
            while True:
                await sock.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            app.bus.unsubscribe(q)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    @api.websocket("/voice")
    async def voice(sock: WebSocket):
        """One microphone. Sound comes in, words go out."""
        await sock.accept()
        try:
            hello = await asyncio.wait_for(sock.receive_json(), 10)
        except (TimeoutError, ValueError, WebSocketDisconnect):
            return await sock.close(4401)
        if not isinstance(hello, dict) or not good(str(hello.get("token", ""))):
            return await sock.close(4401)
        try:
            await asyncio.to_thread(app.ears.load, app.settings["voice"]["language"])
            ear = await asyncio.to_thread(Listener, app.ears, "type")
        except Exception as e:
            app.log.exception("listening failed")
            await sock.send_json({"type": "error", "text": str(e) or type(e).__name__})
            return await sock.close(1011)
        sound: asyncio.Queue[bytes] = asyncio.Queue()

        def change(m: dict[str, Any]) -> None:
            if m.get("mode") in ("type", "talk", "name", "learn"):
                if m["mode"] != ear.mode:
                    ear.prints, ear.kept = [], None
                ear.mode = m["mode"]
            if m.get("awake"):
                ear.awake = ear.clock() + min(float(m["awake"]), 30)
            a = app.settings["agent"]
            ear.know_me, ear.complete = app.settings["voice"]["know_me"], app.quick.complete
            ear.names = [a["name"], *a["sounds"], *([f"{a['name']} Agent"] if a["name"].lower() == "omni" else [])]

        async def work() -> None:
            await sock.send_json({"type": "ready"})
            other = ""
            ear.shared = lambda: other
            while True:
                pcm = await sound.get()
                while not sound.empty():
                    pcm += sound.get_nowait()
                if app.settings["agent"]["hear"] and app.settings["agent"]["ready"] and ear.mode in ("talk", "name"):
                    app.hearing.want()  # so that "that sound was Rush" can look back
                    ear.played = app.hearing.played
                else:
                    ear.played = None
                now = await asyncio.to_thread(win.also_listening) if ear.mode == "talk" and app.settings["voice"]["share"] else ""
                if now != other:
                    other = now
                    await sock.send_json({"type": "shared", "text": other})
                got = await asyncio.to_thread(ear.feed, pcm)
                if ear.mode in ("talk", "name") and ear.shown and (ear.live or ear.kept is not None):
                    app.talking = time.monotonic()  # what they want may change with the next words
                for ev in got:
                    if ev["type"] == "known":
                        app.bus.emit("notice", text=f"{app.settings['agent']['name']} knows your voice now and leaves other voices alone. You can change this in the voice settings.", level="info")
                        continue
                    await sock.send_json(ev)
        change(hello)
        task = asyncio.create_task(work())
        try:
            while not task.done():
                m = await sock.receive()
                if m["type"] == "websocket.disconnect":
                    break
                if m.get("bytes"):
                    if sound.qsize() < 300:  # half a minute behind: this PC is too busy to listen
                        sound.put_nowait(m["bytes"][:len(m["bytes"]) // 2 * 2])
                elif m.get("text"):
                    change(json.loads(m["text"]))
        except (WebSocketDisconnect, ValueError):
            pass
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    @api.get("/{path:path}")
    async def page(path: str):
        dist = app.config.dist.resolve()
        f = (dist / path).resolve()
        if path.startswith("api/") or not f.is_relative_to(dist):
            raise HTTPException(404, "Not found")
        f = f if f.is_file() else dist / "index.html"
        if not f.is_file():
            raise HTTPException(503, "The interface has not been built yet.")
        cache = "public, max-age=31536000, immutable" if "assets" in f.parts else "no-cache"
        kind = "application/vnd.android.package-archive" if f.suffix == ".apk" else None
        return FileResponse(f, media_type=kind, headers={"Cache-Control": cache, "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                                        "Referrer-Policy": "no-referrer"})
    return api


def merge_deltas(batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for ev in batch:
        last = out[-1] if out else None
        if last and ev["type"] == last["type"] == "message.delta" and ev["id"] == last["id"] and ev["kind"] == last["kind"]:
            out[-1] = {**last, "text": last["text"] + ev["text"]}
        else:
            out.append(ev)
    return out


def qr(text: str) -> str:
    buf = io.BytesIO()
    segno.make(text, error="m").save(buf, kind="svg", xmldecl=False, svgns=True, border=1, scale=4)
    return buf.getvalue().decode()


def lan_addresses() -> list[str]:
    import psutil
    found = [a.address for name, addrs in psutil.net_if_addrs().items() if (st := psutil.net_if_stats().get(name)) and st.isup
             for a in addrs if a.family == socket.AF_INET and not a.address.startswith(("127.", "169.254."))]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:  # asks the system which address it would use; sends nothing
        try:
            s.connect(("192.0.2.1", 9))
            main = s.getsockname()[0]
        except OSError:
            main = ""
    return sorted(found, key=lambda a: a != main)
