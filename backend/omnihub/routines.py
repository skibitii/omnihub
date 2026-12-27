"""Things Omni Agent has learned: a name and the steps behind it. They run without an AI, on request or at a set time."""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import time
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from . import tools, uia, win
from .computer import keys_of
from .db import new_id
from .voice import words

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
# what a step may be, and what it needs
KINDS = {"open_app": "name", "open_url": "url", "press": "button", "fill": "field", "type": "text", "keys": "keys", "wait": "seconds", "volume": "percent", "ask": "text"}


def plain(name: str) -> str:
    return " ".join(words(name))


def check(steps: list[dict[str, Any]]) -> None:
    if not 1 <= len(steps) <= 30:
        raise ValueError("A routine needs 1 to 30 steps.")
    for s in steps:
        need = KINDS.get(s.get("do", ""))
        if not need:
            raise ValueError(f"Unknown step: {s.get('do')}. Possible are {', '.join(KINDS)}.")
        if s.get(need) in (None, ""):
            raise ValueError(f"A step with do={s['do']} needs {need}.")
        if s["do"] == "open_url" and urlparse(s["url"]).scheme.lower() not in tools.URL_SCHEMES:
            raise ValueError("Only web pages and links to apps can be opened.")
        if s["do"] == "press" and uia.final(s["button"]):
            raise ValueError(f"A routine may not press {s['button']!r} by itself. Leave that step out, the user does it.")


def when(at: str, days: list[str]) -> dict[str, Any] | None:
    if not at:
        return None
    if not (m := re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", at.strip())):
        raise ValueError("Give the time like 07:30.")
    nums = sorted({DAYS.index(d.lower()) for d in days if d.lower() in DAYS})
    return {"at": f"{int(m[1]):02}:{m[2]}", "days": nums or list(range(7))}


class Routines:
    def __init__(self, app: Any):
        self.app = app
        self.file = app.config.data_dir / "routines.json"
        self.list: list[dict[str, Any]] = []
        self.task: asyncio.Task | None = None

    def start(self) -> None:
        try:
            self.list = [r for r in json.loads(self.file.read_text("utf-8")) if r["id"] and r["name"] and r["steps"]]
        except (OSError, ValueError, KeyError, TypeError):
            self.list = []
        self.app.job(self._clock())

    def named(self, name: str) -> dict[str, Any] | None:
        n = plain(name)
        return next((r for r in self.list if n and plain(r["name"]) == n), None)

    def save(self, name: str, steps: list[dict[str, Any]], at: str = "", days: list[str] | None = None) -> dict[str, Any]:
        """A name that exists already is replaced."""
        if not plain(name) or len(name) > 60:
            raise ValueError("Give it a short name.")
        check(steps)
        old = self.named(name)
        r = {"id": old["id"] if old else new_id("rou"), "name": name.strip(), "steps": steps, "when": when(at, days or []), "ran": ""}
        self.list = [r if x is old else x for x in self.list] if old else [*self.list, r]
        self._changed()
        return r

    def remove(self, id_: str) -> bool:
        n = len(self.list)
        self.list = [r for r in self.list if r["id"] != id_]
        self._changed()
        return len(self.list) < n

    def _changed(self) -> None:
        try:
            self.file.write_text(json.dumps(self.list, ensure_ascii=False), "utf-8")
        except OSError:
            self.app.log.warning("The routines could not be saved.")
        self.app.bus.emit("agent.routines", routines=[dict(r) for r in self.list])

    async def _clock(self) -> None:
        while True:
            await asyncio.sleep(10)
            now = datetime.now()
            for r in self.list:
                w, today = r["when"], f"{now:%Y-%m-%d}"
                if not w or now.weekday() not in w["days"] or r["ran"] == today:
                    continue
                h, m = map(int, w["at"].split(":"))
                late = now.hour * 60 + now.minute - h * 60 - m
                if 0 <= late <= 10:  # after that the moment has passed
                    r["ran"] = today
                    self._changed()
                    if self.app.settings["agent"]["ready"]:
                        self.app.bus.emit("agent.note", text=await self.run(r["id"]))

    # running -------------------------------------------------------------
    async def run(self, id_: str) -> str:
        r = next((x for x in self.list if x["id"] == id_), None)
        if not r:
            raise LookupError("This routine no longer exists.")
        if self.task and not self.task.done():
            return "I'm still busy with the last one."
        if self.app.quick.busy():
            return "I'm still busy. Say stop first."
        self.task = self.app.job(self._steps(r))
        return f"{r['name']}: on it."

    def busy(self) -> bool:
        return bool(self.task and not self.task.done())

    def stop(self) -> bool:
        if self.busy():
            self.task.cancel()
            return True
        return False

    async def _steps(self, r: dict[str, Any]) -> None:
        done = 0
        try:
            for s in r["steps"]:
                await self.app.go.wait()
                await self._step(s, r)
                done += 1
            self.app.bus.emit("agent.note", text=f"{r['name']} is done." if r["steps"][-1]["do"] != "ask" else "")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self.app.log.warning("routine %s stopped: %s", r["name"], e)
            self.app.bus.emit("agent.note", text=f"{r['name']} stopped at step {done + 1}: {e}")

    async def _step(self, s: dict[str, Any], r: dict[str, Any]) -> None:
        a, desk, th = self.app, self.app.desktop, asyncio.to_thread
        if s["do"] == "open_app":
            app = tools.pick_app(s["name"], await th(tools.start_apps))
            if not app:
                raise RuntimeError(f"{s['name']} is not installed.")
            await th(subprocess.Popen, ["explorer.exe", f"shell:AppsFolder\\{app['AppID']}"])
            await self._settled()
        elif s["do"] == "open_url":
            if a.registry.local_only:
                raise RuntimeError("Local only is on.")
            await th(os.startfile, s["url"])
            await self._settled()
        elif s["do"] in ("press", "fill"):
            await self._control(s)
        elif s["do"] == "type":
            await desk.write(s["text"])
        elif s["do"] == "keys":
            await desk.tap(keys_of(s["keys"]))
            await asyncio.sleep(0.25)
        elif s["do"] == "wait":
            await asyncio.sleep(max(0.0, min(float(s["seconds"]), 600)))
        elif s["do"] == "volume":
            await th(win.volume, max(0, min(int(s["percent"]), 100)))
        elif s["do"] == "ask":
            await a.helper(s["text"], r["name"])

    async def _settled(self) -> None:
        """Until the new window is there and has stopped changing its title."""
        await asyncio.sleep(0.4)
        last, same = None, 0
        for _ in range(16):
            now = await asyncio.to_thread(win.front)
            key = now and (now["id"], now["title"])
            same, last = (same + 1 if key == last else 0), key
            if same >= 3:
                return
            await asyncio.sleep(0.25)

    async def _control(self, s: dict[str, Any]) -> None:
        name = (s.get("button") or s.get("field")).lower()
        for _ in range(20):  # pages take a moment
            w = await asyncio.to_thread(win.front)
            found = await asyncio.to_thread(self.app.controls.read, w["id"], "") if w else []
            want = [x for x in found if not x["off"] and (x["kind"] in uia.FIELDS if s["do"] == "fill" else x["kind"] != "text")]
            hit = next((x for x in want if x["name"].lower() == name), None) or next((x for x in want if name in x["name"].lower()), None)
            if hit:
                if "on" in s and hit.get("on", False) == s["on"]:
                    return
                if uia.final(hit["name"]):
                    raise RuntimeError(f"{hit['name']} is yours to press.")
                at = await asyncio.to_thread(self.app.controls.use, hit["id"], s["do"], s.get("text") or "")
                if at:
                    raise RuntimeError(f"{hit['name']} only works with the mouse.")
                await asyncio.sleep(0.4)
                return
            await asyncio.sleep(0.5)
        raise RuntimeError(f"I can't find {s.get('button') or s.get('field')}.")
