"""Finds the right adapter for a model reference such as "anthropic/claude-opus-5-6"."""
from __future__ import annotations

import asyncio
import ipaddress
import time
from typing import Any
from urllib.parse import urlparse

from ..vault import Vault
from .anthropic_api import AnthropicAdapter
from .base import ProviderAdapter, ProviderError
from .chatgpt import Account, ChatGPTAdapter
from .cli import AntigravityAdapter, ClaudeCodeAdapter
from .gemini_api import GeminiAdapter
from .local import LlamaCppServer, OllamaAdapter
from .mock import MockAdapter
from .openai_api import CompatAdapter, OpenAIAdapter
from .openrouter import OpenRouterAdapter

KEYED = ("anthropic", "openai", "gemini")

# USD per million tokens: input, output, cache read, cache write. Used for estimates and cost caps.
# Other models can be priced by the user in Settings; until then only the token cap applies to them.
PRICES: dict[str, tuple[float, float, float, float]] = {
    "claude-fable-5-2": (8, 40, .2, 10), "claude-fable-5-1": (10, 50, .25, 12.5), "claude-fable-5": (10, 50, 1, 12.5),
    "claude-opus-5-6": (4, 20, .2, 5), "claude-opus-5-5": (4, 20, .2, 5), "claude-opus-5": (5, 25, .5, 6.25),
    "claude-opus-4-8": (5, 25, .5, 6.25), "claude-opus-4-7": (5, 25, .5, 6.25), "claude-opus-4-6": (5, 25, .5, 6.25),
    "claude-sonnet-5-6": (2, 10, .1, 2.5), "claude-sonnet-5-5": (2, 10, .1, 2.5), "claude-sonnet-5": (2, 10, .2, 2.5),
    "claude-sonnet-4-6": (3, 15, .3, 3.75), "claude-haiku-5-5": (.1, .5, .01, .125), "claude-haiku-4-5": (1, 5, .1, 1.25),
}


def is_private_url(url: str) -> bool:
    host = urlparse(url).hostname or ""
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private
    except ValueError:
        return False


class Registry:
    def __init__(self, vault: Vault):
        self.vault = vault
        self.local_only = False
        self.prices: dict[str, list[float]] = {}
        self.gone: dict[str, float] = {}  # models this account cannot use, and when that was found out
        self.llama = LlamaCppServer()
        key = lambda name: (lambda: vault.get(f"provider:{name}"))  # noqa: E731
        self.chatgpt = Account(vault)
        self.builtin: dict[str, ProviderAdapter] = {a.id: a for a in (
            ChatGPTAdapter(self.chatgpt), OpenRouterAdapter(key("openrouter")), AnthropicAdapter(key("anthropic")), OpenAIAdapter(key("openai")), GeminiAdapter(key("gemini")),
            ClaudeCodeAdapter(), AntigravityAdapter(), OllamaAdapter(),
            CompatAdapter("lmstudio", "LM Studio", "http://127.0.0.1:1234/v1", kind="local"))}
        self.builtin["lmstudio"].needs = "LM Studio with its local server turned on"
        self.builtin["demo"] = MockAdapter(delay=0.02)
        self.custom: dict[str, ProviderAdapter] = {}

    def set_endpoints(self, endpoints: list[dict[str, Any]]) -> None:
        self.custom = {}
        for e in endpoints:
            id_ = e["id"]
            self.custom[id_] = CompatAdapter(
                id_, e["name"], e["base_url"], lambda id_=id_: self.vault.get(f"provider:{id_}"),
                kind="local" if is_private_url(e["base_url"]) else "cloud", coord_space=e.get("coord_space", "pixel"))

    @property
    def all(self) -> dict[str, ProviderAdapter]:
        extra = {}
        if self.llama.proc:
            extra["gguf"] = CompatAdapter("gguf", "GGUF file (llama.cpp)", f"http://127.0.0.1:{self.llama.port}/v1", kind="local")
        return {**self.builtin, **self.custom, **extra}

    def allowed(self, a: ProviderAdapter) -> bool:
        return not self.local_only or a.kind == "local"

    def resolve(self, ref: str) -> tuple[ProviderAdapter, str]:
        if not ref or "/" not in ref:
            raise ProviderError("Choose a model first. Open Settings, then Models and keys, to connect one.")
        pid, model = ref.split("/", 1)
        a = self.all.get(pid)
        if a is None:
            raise ProviderError(f"The provider for {ref} is no longer set up.")
        if not self.allowed(a):
            raise ProviderError(f"{a.name} needs the internet, and Local only is on.")
        return a, model

    def cost(self, ref: str, usage: Any) -> float | None:
        """Cost in USD, or None when the price is unknown."""
        if usage.cost is not None:
            return usage.cost
        a = self.all.get(ref.split("/", 1)[0])
        if a and a.kind == "local":
            return 0.0
        p = self.prices.get(ref)
        if p:
            inp, out, *rest = p
            read, write = (rest + [inp, inp])[:2] if len(rest) < 2 else rest[:2]
        elif ref.startswith("anthropic/") and (row := PRICES.get(ref.split("/", 1)[1])):
            inp, out, read, write = row
            if "haiku-5-5" in ref and usage.input + usage.cache_read + usage.cache_write > 100_000:
                inp, out, read, write = (5 * v for v in row)  # long prompts cost more on this model
        else:
            return None
        return (usage.input * inp + usage.output * out + usage.cache_read * read + usage.cache_write * write) / 1e6

    async def describe(self) -> list[dict[str, Any]]:
        async def one(a: ProviderAdapter) -> dict[str, Any]:
            info: dict[str, Any] = {"id": a.id, "name": a.name, "kind": a.kind, "needs": a.needs, "models": [],
                                    "allowed": self.allowed(a), "keyed": a.id in KEYED or a.id in self.custom,
                                    "custom": a.id in self.custom, "own_loop": a.runs_own_loop,
                                    "computer": not a.runs_own_loop or a.uses_tool_host}
            if not self.allowed(a):
                return {**info, "ready": False, "detail": "Off while Local only is on"}
            try:
                info |= await asyncio.wait_for(a.status(), 35)
                if info["ready"]:
                    info["models"] = [row for row in ({"ref": f"{a.id}/{m.id}", "name": m.name, "vision": m.vision, "local": m.local,
                                       **m.extra} for m in await asyncio.wait_for(a.models(), 65))
                        if self.gone.get(row["ref"], 0) < time.time() - 7 * 86400]
            except Exception as e:  # one broken provider must not hide the others
                info |= {"ready": False, "detail": str(e) or type(e).__name__}
            return info
        return list(await asyncio.gather(*(one(a) for a in self.all.values())))
