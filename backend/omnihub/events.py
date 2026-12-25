"""In-process publish/subscribe. Every open window gets every event."""
from __future__ import annotations

import asyncio
import itertools
from typing import Any


class EventBus:
    def __init__(self) -> None:
        self._subs: set[asyncio.Queue] = set()
        self._seq = itertools.count(1)

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=5000)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    def emit(self, type_: str, **data: Any) -> None:
        ev = {"type": type_, "seq": next(self._seq), **data}
        for q in list(self._subs):
            try:
                q.put_nowait(ev)
            except asyncio.QueueFull:
                # A stalled window: drop it, and it reloads its state on reconnect.
                self._subs.discard(q)
                while not q.empty():
                    q.get_nowait()
                q.put_nowait({"type": "resync"})
