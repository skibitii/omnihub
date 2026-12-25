"""A scripted provider for tests and the demo mode. It never calls a real model."""
from __future__ import annotations

import asyncio
import copy
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from typing import Any

from .base import Completion, Event, ModelInfo, ProviderAdapter, ProviderError, Request, TextDelta, Usage, text_of

Script = Callable[[Request], Any]


class MockAdapter(ProviderAdapter):
    id = "demo"
    name = "Demo (scripted replies, not a real model)"
    kind = "local"

    def __init__(self, script: Script | None = None, delay: float = 0.0):
        self.script = script
        self.delay = delay
        self.requests: list[Request] = []
        self.active = 0
        self.peak = 0

    async def status(self) -> dict[str, Any]:
        return {"ready": True, "detail": "Scripted replies for trying out the interface"}

    async def models(self) -> list[ModelInfo]:
        return [ModelInfo("scripted", "Scripted demo", local=True), ModelInfo("scripted-2", "Scripted demo two", local=True)]

    async def stream(self, req: Request) -> AsyncIterator[Event]:
        """The script returns text, a list of tool calls, a Completion, or an exception to raise."""
        self.requests.append(replace(req, messages=copy.deepcopy(req.messages)))
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            out = self.script(req) if self.script else \
                f"This is a scripted demo reply. You said: {text_of(req.messages[-1])[:400]}"
            if asyncio.iscoroutine(out):
                out = await out
            if isinstance(out, Exception):
                raise out
            if isinstance(out, list):
                out = Completion(tool_calls=out, stop="tool_use")
            if isinstance(out, str):
                out = Completion(text=out)
            if not isinstance(out, Completion):
                raise ProviderError("bad script")
            for w in out.text.split(" ") if out.text else []:
                await asyncio.sleep(self.delay)
                yield TextDelta(w + " ")
            if not out.usage.counted:
                out.usage = Usage(input=10, output=max(len(out.text) // 4, 1))
            out.model = req.model
            yield out
        finally:
            self.active -= 1
