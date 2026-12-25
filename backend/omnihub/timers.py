"""Timers and alarms the user asks Omni Agent for. They survive a restart."""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from .db import new_id


class Timers:
    def __init__(self, app: Any):
        self.app = app
        self.file = app.config.data_dir / "timers.json"
        self.list: list[dict[str, Any]] = []

    def start(self) -> None:
        try:
            self.list = [t for t in json.loads(self.file.read_text("utf-8")) if not t["done"]]
        except (OSError, ValueError, KeyError, TypeError):
            self.list = []
        for t in self.list:
            self.app.job(self._wait(t))

    def add(self, seconds: float, label: str) -> dict[str, Any]:
        t = {"id": new_id("tim"), "label": label.strip()[:60], "ends": time.time() + seconds, "done": False}
        self.list.append(t)
        self._changed()
        self.app.job(self._wait(t))
        return t

    def remove(self, id_: str) -> bool:
        n = len(self.list)
        self.list = [t for t in self.list if t["id"] != id_]
        self._changed()
        return len(self.list) < n

    async def _wait(self, t: dict[str, Any]) -> None:
        while (left := t["ends"] - time.time()) > 0:  # in steps, because a sleeping PC stops the clock of asyncio
            await asyncio.sleep(min(left, 5))
        if t in self.list:
            t["done"] = True
            self._changed()

    def _changed(self) -> None:
        try:
            self.file.write_text(json.dumps(self.list), "utf-8")
        except OSError:
            self.app.log.warning("The timers could not be saved.")
        self.app.bus.emit("agent.timers", timers=[dict(t) for t in self.list])
