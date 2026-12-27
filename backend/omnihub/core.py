"""The application object: owns every service and the state the interface shows."""
from __future__ import annotations

import asyncio
import copy
import logging
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import __version__, workflows
from .computer import Desktop
from .auto import Auto
from .config import Config
from .db import Database, new_id
from .defaults import SETTINGS, SPEEDS, TALK, THINK
from .engine import Approvals, Turn
from .events import EventBus
from .mcp_client import McpManager
from .providers.registry import Registry
from .quick import Quick
from .routines import Routines
from .rules import RuleSet
from .runs import Runs, public_run
from .sound import Hearing
from .memory import Memory
from .speech import CHARACTER, Mouth
from .sync import Sync
from .snapshots import SessionMarker, SnapshotStore
from .timers import Timers
from .uia import Controls
from .vault import Vault
from .voice import PACKS, Ears, words


class App:
    def __init__(self, config: Config, *, vault: Vault | None = None, desktop: Desktop | None = None):
        self.config = config
        self.log = logging.getLogger("omnihub")
        self.db = Database(config.db_path)
        self.bus = EventBus()
        self.vault = vault or Vault()
        self.registry = Registry(self.vault)
        self.snapshots = SnapshotStore(config.snapshots)
        self.marker = SessionMarker(config.data_dir / "session.json")
        self.desktop = desktop or Desktop()
        self.approvals = Approvals(self)
        self.runs = Runs(self)
        self.hosts: dict[str, Turn] = {}
        self.settings: dict[str, Any] = copy.deepcopy(SETTINGS)
        self.closing = False
        self.talking = 0.0  # when somebody was last in the middle of saying something to the helper
        self.url = f"http://127.0.0.1:{config.port}"
        self.jobs: set[asyncio.Task] = set()
        self.pulling = False
        self.auto = Auto(self)
        self.ears = Ears(config.data_dir)
        self.timers = Timers(self)
        self.controls = Controls()
        self.hearing = self.desktop.sound = Hearing(config.data_dir)
        self.routines = Routines(self)
        self.paused, self.go = False, asyncio.Event()
        self.go.set()
        self.quick = Quick(self)
        self.memory = Memory(self)
        self.mouth = Mouth(config.data_dir)
        self.sync = Sync(self)
        self.dirty = False
        self.live: set[Turn] = set()
        self.on_exit: Callable[[], None] = lambda: None
        self.mcp: McpManager

    # life cycle ----------------------------------------------------------
    async def start(self) -> None:
        self.dirty = self.marker.begin()
        await self.db.open()
        for key, default in SETTINGS.items():
            saved = await self.db.get_setting(key)
            if saved is not None:
                self.settings[key] = {**default, **saved} if isinstance(default, dict) else saved
        self.registry.gone = await self.db.get_setting("gone_models") or {}
        self.auto.no_quota = await self.db.get_setting("no_quota") or {}
        if not await self.db.one("SELECT id FROM workspaces"):
            folder = Path(os.environ.get("OMNIHUB_WORKSPACE") or self.config.workspaces / "My workspace")
            folder.mkdir(parents=True, exist_ok=True)
            await self.db.insert("workspaces", id=new_id("wsp"), name="My workspace", path=str(folder), created=time.time())
        await self.runs.recover()
        self.mcp = McpManager(self.vault, str(await self.workspace_path(None)))
        self.mcp.on_change = self.push_mcp
        loop = asyncio.get_running_loop()
        self.tell = lambda kind, **x: loop.call_soon_threadsafe(lambda: self.bus.emit(kind, **x))

        def killed(reason: str, ids: list[str]) -> None:
            for i in ids:
                loop.call_soon_threadsafe(lambda i=i: self.job(self.runs.stop(i, reason)))
        self.desktop.on_kill = killed
        self.desktop.on_user = lambda busy: loop.call_soon_threadsafe(self.hands, busy)
        self.desktop.on_click = lambda x, y: loop.call_soon_threadsafe(self.clicked, x, y)
        await self.apply_settings()
        self.hearing.on_known = self.runs.heard
        self.hearing.on_reflex = self.runs.reflex
        self.timers.start()
        self.routines.start()
        await self.sync.start()
        if self.settings["agent"]["ready"]:
            self.quick.apps()

    async def stop(self) -> None:
        self.closing = True
        await self.sync.stop()
        self.desktop.kill("OmniHub is closing.")
        await asyncio.gather(*(self.runs.stop(i) for i in list(self.runs.active)))
        for t in self.jobs:
            t.cancel()
        await self.mcp.close()
        self.registry.llama.stop()
        self.hearing.stop()
        self.desktop.close()
        self.controls.close()
        await self.db.close()
        self.marker.end()

    def pause(self, on: bool) -> bool:
        """Freezes the helper where it is, until its name is called or somebody writes to it. True if there was something to freeze."""
        busy = any(x.kind == "overlay" for x in self.runs.active.values()) or self.routines.busy()
        on = on and busy
        if on == self.paused:
            return busy
        self.paused = self.desktop.paused = on
        if on:
            self.go.clear()
            for x in self.runs.active.values():
                if x.kind == "overlay" and x.lease:
                    x.lease.nudge.set()  # ends a long wait or a reaction early
        else:
            self.go.set()
        self.bus.emit("patch", patch={"paused": on})
        return busy

    def hands(self, busy: bool) -> None:
        """The user took the mouse, or gave it back."""
        self.bus.emit("agent.user", busy=busy)
        self.bus.emit("control.end" if busy else "control.begin")

    def clicked(self, x: int, y: int) -> None:
        if lease := next(iter(self.desktop._leases.values()), None):
            left, top, w, h = self.desktop.rect(lease)
            self.bus.emit("agent.click", x=(x - left) / w, y=(y - top) / h)

    async def helper(self, text: str, title: str) -> str:
        """Gives Omni Agent something to do, in a new talk."""
        now = time.time()
        chat = {"id": new_id("thr"), "title": title[:60], "kind": "chat", "workspace_id": None, "archived": 0, "created": now, "updated": now,
                "config": {"mode": "overlay", "role": "omni", "model": "auto", "effort": "auto", "permission": self.settings["general"]["permission"], "pipeline": "", "team": {}}}
        await self.db.insert("threads", **chat)
        self.emit_thread(chat)
        return await self.runs.send(chat["id"], text, [])

    def manner(self) -> str:
        """How Omni Agent talks, when the voice the user picked has a character of its own."""
        v = self.settings["voice"]
        return "\n\n" + CHARACTER[v["speaker"]] if v["character"] and v["speak"] != "off" and v["speaker"] in CHARACTER else ""

    setting_up = False  # the window that installs Claude Code or signs in to it is open

    def job(self, coro: Any) -> asyncio.Task:
        t = asyncio.create_task(coro)
        self.jobs.add(t)
        t.add_done_callback(self.jobs.discard)
        return t

    async def apply_settings(self) -> None:
        s = self.settings
        self.registry.local_only = self.mcp.local_only = s["general"]["local_only"]
        self.registry.prices = s["prices"]
        self.registry.set_endpoints(s["endpoints"])
        self.desktop.set_hotkeys(s["computer"]["kill_hotkeys"])
        self.auto.forget()
        await self.mcp.apply(s["mcp_servers"])

    async def save_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        new = {**self.settings}
        for key, value in patch.items():
            if key not in SETTINGS:
                raise ValueError(f"Unknown setting: {key}")
            if type(value) is not type(SETTINGS[key]):
                raise ValueError(f"{key} has the wrong format.")
            new[key] = {**new[key], **value} if key in ("general", "limits", "computer", "agent", "voice") else value
        check_settings(new)
        changed = {k for k in patch if new[k] != self.settings[k]}
        self.settings = new
        for k in changed:
            await self.db.set_setting(k, new[k])
        if changed & {"general", "endpoints", "mcp_servers", "prices", "computer"}:
            await self.apply_settings()
        if not new["agent"]["hear"]:
            self.hearing.stop()
        self.bus.emit("settings.update", settings=self.public_settings())
        if changed & {"endpoints", "prices"} or patch.get("general", {}).get("local_only") is not None:
            self.bus.emit("providers.changed")
            self.push_mcp()
        return self.public_settings()

    def public_settings(self) -> dict[str, Any]:
        return {k: v for k, v in self.settings.items() if k != "mcp_servers"}

    # shared state --------------------------------------------------------
    def turns(self, thread_id: str) -> list[Turn]:
        return [t for t in self.live if t.run.thread_id == thread_id]

    def role(self, id_: str | None) -> dict[str, Any]:
        roles = self.settings["roles"]
        return next((r for r in roles if r["id"] == id_), roles[0])

    async def workspace_path(self, id_: str | None) -> Path:
        row = (id_ and await self.db.get("workspaces", id_)) or await self.db.one("SELECT * FROM workspaces ORDER BY created LIMIT 1")
        path = Path(row["path"])
        if not path.is_dir():
            raise RuntimeError(f"The workspace folder {path} does not exist any more.")
        return path

    LISTS = {"memories": "SELECT * FROM memories ORDER BY updated DESC", "workspaces": "SELECT * FROM workspaces ORDER BY created"}

    async def push(self, name: str) -> None:
        self.bus.emit("patch", patch={name: await self.db.all(self.LISTS[name])})

    def push_mcp(self) -> None:
        self.bus.emit("patch", patch={"mcp": self.mcp.describe()})

    async def recovery(self) -> list[dict[str, Any]]:
        rows = await self.db.all("SELECT r.*, t.title FROM runs r JOIN threads t ON t.id=r.thread_id WHERE r.status='interrupted' "
                                 "AND NOT EXISTS (SELECT 1 FROM runs n WHERE n.thread_id=r.thread_id AND n.created>r.created) ORDER BY r.updated DESC")
        return [{"run_id": r["id"], "thread_id": r["thread_id"], "title": r["title"], "kind": r["kind"],
                 "stage": r["state"].get("stage"), "when": r["updated"]} for r in rows]

    async def push_recovery(self) -> None:
        self.bus.emit("patch", patch={"recovery": await self.recovery()})

    def emit_thread(self, t: dict[str, Any]) -> None:
        self.bus.emit("thread.update", thread={k: t[k] for k in ("id", "title", "kind", "workspace_id", "config", "updated")})

    async def state(self) -> dict[str, Any]:
        runs = await self.db.all("SELECT * FROM runs WHERE id IN (SELECT id FROM runs ORDER BY created DESC LIMIT 300) "
                                 "OR status IN ('running','awaiting_human') ORDER BY created")
        return {"version": __version__,
                "threads": await self.db.all("SELECT id,title,kind,workspace_id,config,updated FROM threads WHERE archived=0 ORDER BY updated DESC LIMIT 500"),
                **{k: await self.db.all(q) for k, q in self.LISTS.items()}, "settings": self.public_settings(),
                "runs": [public_run(r) for r in runs], "approvals": [i for _, i in self.approvals.open.values()],
                "recovery": await self.recovery(), "mcp": self.mcp.describe(), "paused": self.paused, "account": self.sync.describe(), "damaged_db": bool(self.db.quarantined)}


def check_settings(s: dict[str, Any]) -> None:
    RuleSet(**s["global_rules"])
    for r in s["model_rules"].values():
        RuleSet(**r)
    if not s["roles"]:
        raise ValueError("Keep at least one role.")
    ids = set()
    for r in s["roles"]:
        if not r.get("id") or not str(r.get("name", "")).strip() or r["id"] in ids:
            raise ValueError("Every role needs its own id and a name.")
        if r.get("tools") not in ("none", "read", "exec", "all"):
            raise ValueError(f"{r['name']} has an unknown access level.")
        RuleSet(**(r.get("rules") or {}))
        ids.add(r["id"])
    workflows.check(s["pipelines"])
    for p in s["pipelines"]:
        for a in (a for st in p["stages"] for a in st.get("agents", [])):
            if a["role"] not in ids:
                raise ValueError(f"The workflow {p['name']} uses a role that was removed.")
    for group in ("limits", "computer"):
        for k, default in SETTINGS[group].items():
            v = s[group][k]
            if isinstance(default, (int, float)) and not isinstance(default, bool) and (not isinstance(v, (int, float)) or v < 0):
                raise ValueError(f"{k.replace('_', ' ')} must be a number of 0 or more.")
    if s["agent"]["speed"] not in SPEEDS:
        raise ValueError("Unknown speed.")
    if s["agent"]["talk"] not in TALK or s["agent"]["think"] not in THINK:
        raise ValueError("Unknown choice for the helper.")
    if not words(s["agent"]["name"]) or len(s["agent"]["name"]) > 30:
        raise ValueError("Give it a name of up to 30 letters.")
    if s["voice"]["language"] not in PACKS:
        raise ValueError("Unknown language.")
    if not any(h.strip() for h in s["computer"]["kill_hotkeys"]):
        raise ValueError("Keep at least one stop shortcut.")
