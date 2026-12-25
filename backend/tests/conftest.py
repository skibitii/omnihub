import asyncio
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from omnihub.computer import Desktop  # noqa: E402
from omnihub.config import Config  # noqa: E402
from omnihub.core import App  # noqa: E402
from omnihub.providers.mock import MockAdapter  # noqa: E402


class FakeVault:
    """Tests never touch the real credential store."""
    def __init__(self):
        self.data = {}

    def get(self, n):
        return self.data.get(n)

    def set(self, n, v):
        self.data[n] = v

    def delete(self, n):
        self.data.pop(n, None)

    def has(self, n):
        return n in self.data

    def get_json(self, n):
        import json
        return json.loads(self.data.get(n, "{}"))


class FakeIO:
    """Records input instead of sending it to this computer."""
    def __init__(self):
        self.log, self.color, self.at_corner, self.game_input = [], 0, False, False

    def grab(self, monitor):
        return Image.new("RGB", (1920, 1080), (self.color,) * 3), 0, 0

    def move(self, x, y):
        self.log.append(("move", x, y))

    def look(self, dx, dy):
        self.log.append(("look", dx, dy))

    def where(self):
        return next(((x[1], x[2]) for x in reversed(self.log) if x[0] == "move"), (10, 10))

    def button(self, name, down):
        self.log.append(("button", name, down))

    def scroll(self, dx, dy):
        self.log.append(("scroll", dx, dy))

    def key(self, name, down):
        self.log.append(("key", name, down))

    def text(self, chunk):
        self.log.append(("text", chunk))

    def corner(self):
        return self.at_corner


class Silence:
    """A sound device for tests. What the computer really plays is never listened to."""
    waiting: list = []

    def read(self):
        import numpy as np
        return self.waiting.pop(0) if self.waiting else np.zeros((0, 2), np.float32)

    def moved(self):
        return False

    def close(self):
        pass


class Kit:
    def __init__(self, folder):
        self.folder = folder
        self.workspace = folder / "work"
        self.workspace.mkdir(exist_ok=True)
        self.io = FakeIO()
        self.vault = FakeVault()
        self.app = None

    async def boot(self, script=None):
        self.app = App(Config(data_dir=self.folder / "data", token="t" * 20), vault=self.vault, desktop=Desktop(self.io))
        self.speaker = Silence()
        self.speaker.waiting = []
        self.app.hearing.source = lambda: self.speaker
        self.mock = self.app.registry.builtin["demo"] = MockAdapter(script)
        await self.app.start()
        if not await self.app.db.get("workspaces", "w"):
            await self.app.db.insert("workspaces", id="w", name="work", path=str(self.workspace), created=0)
        self.events = self.app.bus.subscribe()
        return self.app

    async def chat(self, text="hi", id="t1", **config):
        cfg = {"mode": "chat", "role": "architect", "model": "demo/scripted", "effort": "auto", "permission": "bypass", "pipeline": "build",
               "team": {}, **config}
        if not await self.app.db.get("threads", id):
            await self.app.db.insert("threads", id=id, title=text, kind="chat", workspace_id="w", config=cfg, archived=0, created=1, updated=1)
        return await self.app.runs.send(id, text, [])

    async def settle(self, run_id, seconds=20):
        async with asyncio.timeout(seconds):
            while run_id in self.app.runs.active:
                await asyncio.sleep(0.01)
        return await self.app.db.get("runs", run_id)

    async def approval(self):
        async with asyncio.timeout(10):
            while not self.app.approvals.open:
                await asyncio.sleep(0.01)
        return next(iter(self.app.approvals.open.values()))[1]

    async def messages(self, id="t1"):
        return await self.app.db.all("SELECT * FROM messages WHERE thread_id=? ORDER BY created, rowid", id)


@pytest.fixture
async def kit(tmp_path):
    k = Kit(tmp_path)
    yield k
    if k.app and k.app.db._con:
        await k.app.stop()
