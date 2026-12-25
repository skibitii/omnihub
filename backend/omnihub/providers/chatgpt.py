"""ChatGPT: people use the ChatGPT plan they already have, without an API key.

This is OpenAI's "Sign in with ChatGPT" for open-source apps that run on the user's own machine
(https://developers.openai.com/siwc/token-sharing-open-source). The browser comes back to this PC with a code that only
this program can trade for a session. The session stays in the system credential store, and every request goes straight
from here to OpenAI. An app that is sold needs a client of its own from OpenAI: set CLIENT to it.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import uuid
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
import openai

from ..vault import Vault
from .base import ModelInfo, ProviderError, Request
from .openai_api import OpenAIAdapter

AUTH = os.environ.get("OMNIHUB_OPENAI_AUTH", "https://auth.openai.com").rstrip("/")
API = os.environ.get("OMNIHUB_OPENAI_API", "https://api.openai.com/v1").rstrip("/")
RESOURCE = "https://api.openai.com/v1"
CLIENT = "dynamic_agent_client"  # OpenAI hands out a client of its own for each person who signs in
PLAN = "chatgpt.tokens.use.direct"
SCOPES = f"openid profile email offline_access resource.invoke {PLAN}"
BACK = "/auth/callback"  # OpenAI only lets the port change between two sign-ins
SAVED = "chatgpt"
GROUP = "omnihub"  # OpenAI wants tools in a named group when a plan pays for the request
ENDED = {"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired", "refresh_token_invalidated", "refresh_token_reused"}
AGAIN = "ChatGPT ended the sign-in. Sign in again in Settings, under Models."
LIMIT = "Your ChatGPT plan has reached its usage limit, or the one you set for OmniHub. Manage it at https://chatgpt.com/settings/usage."


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class Account:
    """The sign-in. Accounts that were used before are remembered without their tokens, as OpenAI asks for."""

    def __init__(self, vault: Vault):
        self.vault = vault
        self.pending: dict[str, dict[str, Any]] = {}
        self.lock = asyncio.Lock()
        self._data: dict[str, Any] | None = None

    @property
    def data(self) -> dict[str, Any]:
        if self._data is None:
            self._data = self.vault.get_json(SAVED)
        return self._data

    def _save(self, **change: Any) -> None:
        new = {**self.data, **change}
        self.vault.set(SAVED, json.dumps(new))
        self._data = new

    @property
    def tokens(self) -> dict[str, Any]:
        return self.data.get("tokens") or {}

    @property
    def email(self) -> str:
        return (self.data.get("accounts") or {}).get(self.tokens.get("client", ""), {}).get("email") or ""

    @property
    def plan(self) -> bool:
        return PLAN in self.tokens.get("scopes", [])

    # signing in ------------------------------------------------------------
    def start(self, port: int, other: bool = False) -> str:
        """The address of the sign-in page. `other`: not the account that was used last."""
        if not self.data.get("host"):
            self._save(host=f"urn:uuid:{uuid.uuid4()}")
        accounts = self.data.get("accounts") or {}
        client = "" if other else self.tokens.get("client") or self.data.get("last") or ""
        client = client if client in accounts else ""
        state, nonce, verifier = (secrets.token_urlsafe(n) for n in (24, 24, 48))
        redirect = f"http://127.0.0.1:{port}{BACK}"
        self.pending = {k: v for k, v in self.pending.items() if v["until"] > time.time()} | {
            state: {"nonce": nonce, "verifier": verifier, "redirect": redirect, "client": client, "until": time.time() + 900}}
        ask = {"client_id": client or CLIENT, "ext_agent_host_id": self.data["host"], "response_type": "code", "redirect_uri": redirect,
               "scope": SCOPES, "resource": RESOURCE, "state": state, "nonce": nonce, "code_challenge_method": "S256",
               "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest())}
        if not client:
            ask["agent_name_hint"] = "OmniHub"
        else:
            if self.tokens.get("client") == client and self.tokens.get("id"):
                ask["id_token_hint"] = self.tokens["id"]
            if email := accounts[client].get("email"):
                ask["login_hint"] = email
        return f"{AUTH}/api/accounts/authorize?" + urlencode(ask)

    async def finish(self, query: dict[str, str]) -> None:
        p = self.pending.pop(query.get("state", ""), None)
        if p is None or p["until"] < time.time():
            raise ProviderError("This sign-in has expired. Start it again in OmniHub.")
        if query.get("iss", AUTH).rstrip("/") != AUTH:
            raise ProviderError("The sign-in could not be verified, so nothing was connected. Try it again.")
        if query.get("error") == "access_denied":
            raise ProviderError("The sign-in was cancelled. Nothing was connected.")
        client = p["client"] or query.get("client_id", "")
        if not query.get("code") or not client or client == CLIENT or query.get("client_id", client) != client:
            raise ProviderError("ChatGPT did not finish the sign-in. Start it again in OmniHub.")
        async with httpx.AsyncClient(timeout=30) as c:
            got = await self._trade(c, {"grant_type": "authorization_code", "client_id": client, "code": query["code"],
                                        "code_verifier": p["verifier"], "redirect_uri": p["redirect"], "resource": RESOURCE})
            who = await self._check(c, str(got.get("id_token") or ""), client, p["nonce"])
        accounts = self.data.get("accounts") or {}
        if client in accounts and accounts[client]["sub"] != who["sub"]:
            raise ProviderError("That was a different ChatGPT account. Choose \"Use another account\" to connect it.")
        accounts = {**accounts, client: {"sub": who["sub"], "email": who.get("email") or ""}}
        async with self.lock:
            await asyncio.to_thread(self._save, accounts=accounts, last=client, tokens=self._tokens(client, got, {}))

    @staticmethod
    def _tokens(client: str, got: dict[str, Any], old: dict[str, Any]) -> dict[str, Any]:
        return {"client": client, "access": got["access_token"], "refresh": got.get("refresh_token") or old.get("refresh", ""),
                "id": got.get("id_token") or old.get("id", ""), "until": time.time() + float(got.get("expires_in") or 3600),
                "scopes": str(got["scope"]).split() if got.get("scope") else old.get("scopes", [])}

    async def _trade(self, c: httpx.AsyncClient, form: dict[str, str]) -> dict[str, Any]:
        try:
            r = await c.post(f"{AUTH}/api/accounts/oauth/token", data=form)
            got = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise ProviderError("ChatGPT's sign-in could not be reached. Check the connection.", retryable=True) from e
        if r.status_code == 200 and isinstance(got, dict) and got.get("access_token"):
            return got
        err = got.get("error") if isinstance(got, dict) else None
        code = err.get("code") if isinstance(err, dict) else err
        if r.status_code >= 500:
            raise ProviderError("ChatGPT's sign-in has a problem right now. Try again in a minute.", retryable=True)
        e = ProviderError(AGAIN, whole=True)
        e.ended = code in ENDED  # type: ignore[attr-defined]
        raise e

    @staticmethod
    async def _check(c: httpx.AsyncClient, token: str, client: str, nonce: str) -> dict[str, Any]:
        """Makes sure that the answer is OpenAI's, and meant for this sign-in."""
        try:
            kid = jwt.get_unverified_header(token).get("kid")
            keys = (await c.get(f"{AUTH}/.well-known/jwks.json")).json()["keys"]
            key = jwt.PyJWK(next(k for k in keys if k.get("kid") == kid), algorithm="RS256").key
            who = jwt.decode(token, key, algorithms=["RS256"], audience=client, issuer=AUTH, leeway=120, options={"require": ["exp", "iat", "sub"]})
        except (jwt.PyJWTError, httpx.HTTPError, ValueError, KeyError, StopIteration) as e:
            raise ProviderError("The sign-in could not be verified, so nothing was connected. Try it again.") from e
        if not hmac.compare_digest(str(who.get("nonce", "")).encode(), nonce.encode()):
            raise ProviderError("The sign-in could not be verified, so nothing was connected. Try it again.")
        return who

    # using it ----------------------------------------------------------------
    async def token(self, refused: str = "") -> str:
        """A key that works for the next minutes. `refused` is one that OpenAI just turned down."""
        async with self.lock:  # each refresh key works once, so two requests must not renew at the same time
            t = self.tokens
            if not t.get("access"):
                raise ProviderError("Sign in with ChatGPT first. It is in Settings, under Models.", whole=True)
            if t["until"] > time.time() + 120 and t["access"] != refused:
                return t["access"]
            try:
                async with httpx.AsyncClient(timeout=30) as c:
                    got = await self._trade(c, {"grant_type": "refresh_token", "client_id": t["client"], "refresh_token": t["refresh"], "resource": RESOURCE})
            except ProviderError as e:
                if getattr(e, "ended", False):
                    await asyncio.to_thread(self._save, tokens={})
                raise
            await asyncio.to_thread(self._save, tokens=self._tokens(t["client"], got, t))
            return self.tokens["access"]

    async def sign_out(self) -> bool:
        """Ends the session here and at OpenAI. False when OpenAI could not be told."""
        async with self.lock:
            t, told = self.tokens, True
            if t.get("refresh"):
                told = False
                async with httpx.AsyncClient(timeout=10) as c:
                    for wait in (0, 1, 3):
                        await asyncio.sleep(wait)
                        try:
                            r = await c.post(f"{AUTH}/api/accounts/oauth/revoke", data={"token": t["refresh"], "token_type_hint": "refresh_token", "client_id": t["client"]})
                        except httpx.HTTPError:
                            continue
                        told = r.status_code == 200
                        if r.status_code < 500:
                            break
            await asyncio.to_thread(self._save, tokens={})
            return told


def explain(code: str | None, status: int | None, text: str, param: str | None = None) -> ProviderError:
    code = code or ""
    if code == "subscription_sharing_usage_limit_exceeded":
        return ProviderError(LIMIT, rest=900, whole=True)
    if code == "subscription_sharing_user_not_eligible":
        return ProviderError("This ChatGPT account cannot use its plan in other apps. A work account may need its admin to allow it.", rest=3600, whole=True)
    if code in ("subscription_sharing_usage_unavailable", "subscription_sharing_user_unavailable"):
        return ProviderError("ChatGPT could not check your plan just now.", retryable=True, rest=60, whole=True)
    if code == "subscription_sharing_unsupported_capability" and param == "model":
        return ProviderError("ChatGPT does not offer it to this account.", gone=True)
    if status == 401 or code == "subscription_sharing_invalid_user":
        return ProviderError(AGAIN, whole=True)
    if status == 403:
        return ProviderError("OpenAI did not allow this ChatGPT account to be used here." + (f" {text[:200]}" if text else ""), rest=3600, whole=True)
    if status == 429:
        return ProviderError("ChatGPT: rate limit reached.", retryable=True, rest=600)
    return ProviderError(f"ChatGPT: {text[:300] or 'the request failed'}", retryable=status is None or status >= 500, gone=status == 404)


class ChatGPTAdapter(OpenAIAdapter):
    id = "chatgpt"
    name = "ChatGPT"
    needs = "A ChatGPT account"

    def __init__(self, account: Account):
        self.account = account

    async def status(self) -> dict[str, Any]:
        a = self.account
        if not await asyncio.to_thread(lambda: a.tokens.get("access")):
            return {"ready": False, "detail": "Not signed in"}
        if not a.plan:
            return {"ready": False, "detail": "Signed in, but OmniHub may not use the plan yet"}
        return {"ready": True, "detail": f"Signed in as {a.email}" if a.email else "Signed in"}

    async def _connect(self, timeout: float = 60) -> openai.AsyncOpenAI:
        return openai.AsyncOpenAI(api_key=await self.account.token(), base_url=API, timeout=timeout, max_retries=0)

    async def models(self) -> list[ModelInfo]:
        async def get(key: str) -> httpx.Response:
            return await c.get(f"{API}/models", headers={"Authorization": f"Bearer {key}"})
        try:
            async with httpx.AsyncClient(timeout=30) as c:
                key = await self.account.token()
                r = await get(key)
                if r.status_code == 401:
                    r = await get(await self.account.token(refused=key))
                body = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise ProviderError("Could not reach ChatGPT. Check the connection.", retryable=True) from e
        if r.status_code != 200:
            err = body.get("error") if isinstance(body.get("error"), dict) else {}
            raise explain(err.get("code"), r.status_code, str(err.get("message") or body.get("detail") or ""))
        return [ModelInfo(m["slug"], m.get("display_name") or m["slug"], vision="image" in (m.get("input_modalities") or ["image"]))
                for m in body.get("models", []) if m.get("visibility") == "list"]

    def _input(self, req: Request) -> list[dict[str, Any]]:
        return [{**i, "namespace": GROUP} if i.get("type") == "function_call" else i for i in super()._input(req)]

    def _shape(self, kwargs: dict[str, Any]) -> dict[str, Any]:
        """What OpenAI accepts when a plan pays: no limit on the length, no temperature, and tools in a named group."""
        out = {k: v for k, v in kwargs.items() if k not in ("max_output_tokens", "temperature")}
        if out.get("tools"):
            out["tools"] = [{"type": "namespace", "name": GROUP, "description": "What you can do in OmniHub, the app you work in.", "tools": out["tools"]}]
        return out

    async def _send(self, client: openai.AsyncOpenAI, kwargs: dict[str, Any]) -> Any:
        try:
            return await client.responses.create(**kwargs)
        except openai.AuthenticationError:
            fresh = await self.account.token(refused=client.api_key)
            return await client.with_options(api_key=fresh).responses.create(**kwargs)

    def _failed(self, err: Any) -> ProviderError:
        return explain(getattr(err, "code", None), None, getattr(err, "message", "") or "")

    def _translate(self, e: Exception) -> ProviderError:
        if isinstance(e, openai.APIStatusError):
            body = e.body if isinstance(e.body, dict) else {}
            return explain(e.code, e.status_code, str(body.get("message") or body.get("detail") or e.message), e.param)
        return ProviderError("Could not reach ChatGPT. Check the connection.", retryable=True)
