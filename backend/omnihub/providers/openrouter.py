"""OpenRouter: one account for the models of many companies. People sign in with their browser, so nobody has to copy a key.

The sign-in is OAuth with PKCE (https://openrouter.ai/docs/guides/overview/auth/oauth): the browser comes back to this PC
with a code, and only the program that started the sign-in can trade that code for a key.
"""
from __future__ import annotations

import base64
import hashlib
import os
import secrets
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode

import httpx
import openai

from .base import ModelInfo, ProviderError
from .openai_api import CompatAdapter, translate

SITE = os.environ.get("OMNIHUB_OPENROUTER", "https://openrouter.ai").rstrip("/")
MAKERS = ("anthropic/", "openai/", "google/")  # Auto chooses from these; the rest can be picked by hand


class SignIn:
    def __init__(self) -> None:
        self.open: dict[str, tuple[str, float]] = {}

    def start(self, port: int) -> str:
        ticket, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        self.open = {k: v for k, v in self.open.items() if v[1] > time.time()} | {ticket: (verifier, time.time() + 900)}
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return f"{SITE}/auth?" + urlencode({"callback_url": f"http://localhost:{port}/signin/{ticket}", "code_challenge": challenge, "code_challenge_method": "S256"})

    async def finish(self, ticket: str, code: str) -> str:
        verifier, until = self.open.pop(ticket, ("", 0.0))
        if until < time.time() or not code:
            raise ProviderError("This sign-in has expired. Start it again in OmniHub.")
        try:
            async with httpx.AsyncClient(timeout=30) as c:
                r = await c.post(f"{SITE}/api/v1/auth/keys", json={"code": code, "code_verifier": verifier, "code_challenge_method": "S256"})
                key = r.json().get("key") if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError) as e:
            raise ProviderError("OpenRouter could not be reached. Check the connection and sign in again.") from e
        if not key:
            raise ProviderError("OpenRouter did not accept the sign-in. Start it again in OmniHub.")
        return str(key)


class OpenRouterAdapter(CompatAdapter):
    def __init__(self, key: Callable[[], str | None]):
        super().__init__("openrouter", "OpenRouter", f"{SITE}/api/v1", key)
        self.needs = "An OpenRouter account"

    async def status(self) -> dict[str, Any]:
        return {"ready": True, "detail": "Signed in"} if self._key() else {"ready": False, "detail": "Not signed in"}

    async def models(self) -> list[ModelInfo]:
        try:
            async with self._client() as c:
                me = (await c.get("/key", cast_to=dict[str, Any])).get("data", {})
                rows = [m async for m in c.models.list()]
        except openai.OpenAIError as e:
            raise translate(e, self.name) from e
        return pick(rows, bool(me.get("is_free_tier")))


def pick(rows: list[Any], free_only: bool) -> list[ModelInfo]:
    """Models that can use tools, newest first. Without credit, Auto keeps to the free ones."""
    out = []
    for m in sorted(rows, key=lambda m: -(getattr(m, "created", 0) or 0)):
        x = m.model_extra or {}
        about = x.get("architecture") or {}
        if "tools" not in (x.get("supported_parameters") or []) or "text" not in (about.get("output_modalities") or ["text"]):
            continue
        free = m.id.endswith(":free")
        auto = free if free_only else not free and ":" not in m.id and m.id.startswith(MAKERS)
        out.append(ModelInfo(m.id, x.get("name") or m.id, vision="image" in (about.get("input_modalities") or []), extra={"auto": auto}))
    return out
