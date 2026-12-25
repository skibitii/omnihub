"""The contract every model backend implements, plus the shared message format.

Messages are plain dicts so they can be snapshotted as JSON:
  {"role": "user"|"assistant"|"tool", "parts": [...], "raw": {...}|None}
Parts:
  {"type": "text", "text"}
  {"type": "image", "media_type", "data"}                      base64
  {"type": "tool_call", "id", "name", "args"}
  {"type": "tool_result", "id", "name", "is_error", "content": [text|image parts]}
`raw` is the provider's own form of an assistant turn. It is replayed unchanged
to the same provider so reasoning signatures stay valid.
"""
from __future__ import annotations

import abc
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

Message = dict[str, Any]


class ProviderError(RuntimeError):
    """`gone`: this account cannot use the model at all. `rest`: seconds until it makes sense to try this model again.
    `quota`: the account has none for this model, which goes for the stronger ones too. `whole`: no other model of this account can do it either."""
    def __init__(self, message: str, *, retryable: bool = False, gone: bool = False, rest: float = 0, quota: bool = False, whole: bool = False):
        super().__init__(message)
        self.retryable, self.gone, self.rest, self.quota, self.whole = retryable, gone, rest, quota, whole


GONE = re.compile(r"no longer (available|supported)|not found|not supported|does not exist|deprecated|retired|shut down|decommissioned|no endpoints", re.I)


def is_gone(status: int | None, text: str) -> bool:
    """Companies retire models, but go on listing them for a while."""
    return status in (404, 410) or (status == 400 and "model" in text.lower() and bool(GONE.search(text)))


def newest(id_: str) -> tuple[Any, ...]:
    """Sorts model names by version, highest first, and finished models before previews."""
    v = re.search(r"\d+(?:\.\d+)*", id_)
    n = [int(x) for x in v[0].split(".")] if v else [0]
    return tuple(-x for x in (n + [0, 0])[:3]), bool(re.search(r"preview|exp|beta", id_)), id_


@dataclass
class ToolSpec:
    name: str
    description: str
    schema: dict[str, Any]


@dataclass
class ModelInfo:
    id: str
    name: str
    vision: bool = True
    tools: bool = True
    local: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Usage:
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0
    cost: float | None = None  # set only when the backend reports it

    @property
    def counted(self) -> int:
        """Tokens that count toward a run's cap. Cached re-reads are left out."""
        return self.input + self.cache_write + self.output


@dataclass
class TextDelta:
    text: str


@dataclass
class ReasoningDelta:
    text: str


@dataclass
class NativeTool:
    """A tool a CLI agent ran by itself, reported so the user can see it."""
    id: str
    name: str
    args: dict[str, Any]
    state: str  # running | done | error
    detail: str = ""


@dataclass
class Notice:
    text: str


@dataclass
class Completion:
    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    stop: str = "end"  # end | tool_use | length | refusal
    raw: dict[str, Any] | None = None
    model: str = ""


Event = TextDelta | ReasoningDelta | NativeTool | Notice | Completion


@dataclass
class ToolHost:
    """How a CLI agent reaches OmniHub's own tools (an MCP endpoint for this run)."""
    url: str
    token: str


@dataclass
class Request:
    model: str
    system: str
    messages: list[Message]
    tools: list[ToolSpec] = field(default_factory=list)
    effort: str | None = None
    max_tokens: int | None = None
    temperature: float | None = None
    cwd: str | None = None
    permission: str = "ask"
    timeout: float = 900
    tool_host: ToolHost | None = None
    max_cost: float | None = None


class ProviderAdapter(abc.ABC):
    id: str
    name: str
    kind: str = "cloud"            # cloud | cli | local
    coord_space: str = "pixel"     # how the model reports click points: pixel | norm1000
    runs_own_loop: bool = False    # CLI agents call tools themselves
    uses_tool_host: bool = False   # ...through OmniHub's MCP endpoint
    supports_temperature: bool = True
    needs: str = ""                # what the user has to provide

    @abc.abstractmethod
    async def status(self) -> dict[str, Any]:
        """{"ready": bool, "detail": str}"""

    @abc.abstractmethod
    async def models(self) -> list[ModelInfo]: ...

    @abc.abstractmethod
    def stream(self, req: Request) -> AsyncIterator[Event]: ...

    def history_edited(self, raw: dict[str, Any] | None) -> dict[str, Any] | None:
        """Called on kept assistant turns after older parts of the history were changed."""
        return raw


Degrade = Callable[[dict[str, Any], str], bool]


async def with_degrade(call: Callable[[dict[str, Any]], Awaitable[Any]], kwargs: dict[str, Any],
                       bad_request: type[Exception], optional: dict[str, tuple[str, ...]]) -> Any:
    """Run `call`; when the server rejects an optional setting by name, drop it and try again.

    `optional` maps a kwarg to the words that show up in the server's complaint about it.
    """
    while True:
        try:
            return await call(kwargs)
        except bad_request as e:
            text = str(e).lower()
            hit = next((k for k, words in optional.items() if k in kwargs and any(w in text for w in words)), None)
            if hit is None:
                raise
            kwargs.pop(hit)


def flatten(messages: list[Message], *, names: bool = True) -> str:
    """A plain-text transcript, for CLIs that accept a single prompt."""
    if len(messages) == 1:
        return text_of(messages[0])
    out = ["Conversation so far:"]
    for m in messages[:-1]:
        t = text_of(m)
        if t:
            out.append(f"[{'User' if m['role'] == 'user' else 'Assistant'}]\n{t}")
    out.append("Now respond to this message:\n" + text_of(messages[-1]))
    return "\n\n".join(out)


def text_of(m: Message) -> str:
    return "\n".join(p["text"] for p in m["parts"] if p["type"] == "text" and p["text"])


def result_text(part: dict[str, Any]) -> str:
    return "\n".join(c["text"] for c in part["content"] if c["type"] == "text") or "(no output)"
