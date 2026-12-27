"""The hidden folder that Google Drive gives each app inside the person's own account (scope drive.appdata). OmniHub sees nothing else in their Drive.
https://developers.google.com/workspace/drive/api/guides/appdata and .../identity/protocols/oauth2/native-app"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import html
import json
import os
import secrets
import time
from collections.abc import Callable
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from .vault import Vault

# The app's own registration at Google (type "Desktop app"). For such apps Google does not treat the second value as a secret, because it is in every copy.
# Finished builds have it in google.json. Who builds OmniHub from the source registers their own.
_FILE = Path(__file__).with_name("google.json")
_OWN = json.loads(_FILE.read_text(encoding="utf-8")) if _FILE.exists() else {}
CLIENT = os.environ.get("OMNIHUB_GOOGLE_CLIENT") or _OWN.get("client", "")
CLIENT_KEY = os.environ.get("OMNIHUB_GOOGLE_KEY") or _OWN.get("key", "")
_TEST = os.environ.get("OMNIHUB_GOOGLE_TEST", "")
AUTH = _TEST + "/auth" if _TEST else "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = _TEST + "/token" if _TEST else "https://oauth2.googleapis.com/token"
REVOKE = _TEST + "/revoke" if _TEST else "https://oauth2.googleapis.com/revoke"
API = _TEST or "https://www.googleapis.com"
SCOPE = "https://www.googleapis.com/auth/drive.appdata"
NAME = "sync"  # in the vault
SMALL = 4_000_000


class DriveError(RuntimeError):
    pass


class SignedOut(DriveError):
    """The person has to sign in again."""


class Drive:
    def __init__(self, vault: Vault):
        self.vault = vault
        self._renew = asyncio.Lock()
        self._door: asyncio.Server | None = None

    @property
    def available(self) -> bool:
        return bool(CLIENT)

    def data(self) -> dict[str, Any]:
        return self.vault.get_json(NAME)

    def save(self, **change: Any) -> None:
        self.vault.set(NAME, json.dumps({**self.data(), **change}))

    # signing in ----------------------------------------------------------
    async def begin(self, page: str, done: Callable[[str], Any]) -> str:
        """The address of Google's page. `done` hears the email address, or raises nothing when the person gives up."""
        if self._door:
            self._door.close()
        state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)

        async def visit(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                line = (await asyncio.wait_for(reader.readline(), 5)).decode("ascii", "replace").split(" ")
                u = urlsplit(line[1] if len(line) > 1 else "")
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                if line[0] != "GET" or u.path != "/" or not secrets.compare_digest(q.get("state", ""), state):
                    status, text = "404 Not Found", "Not found"
                else:
                    door.close()
                    try:
                        if not q.get("code"):
                            raise DriveError("The sign-in was cancelled.")
                        email = await self._finish(q["code"], verifier, redirect)
                        text = page.replace("{title}", "You are signed in").replace("{text}", "Close this page and go back to OmniHub.")
                        done(email)
                    except DriveError as e:
                        text = page.replace("{title}", "That did not work").replace("{text}", html.escape(str(e)))
                    status = "200 OK"
                raw = text.encode()
                writer.write(f"HTTP/1.1 {status}\r\nContent-Type: text/html; charset=utf-8\r\nCache-Control: no-store\r\nContent-Length: {len(raw)}\r\nConnection: close\r\n\r\n".encode() + raw)
                await writer.drain()
            except (TimeoutError, OSError):
                pass
            finally:
                writer.close()

        door = self._door = await asyncio.start_server(visit, "127.0.0.1", 0)
        redirect = f"http://127.0.0.1:{door.sockets[0].getsockname()[1]}/"
        asyncio.get_running_loop().call_later(900, door.close)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return AUTH + "?" + urlencode({"client_id": CLIENT, "redirect_uri": redirect, "response_type": "code", "scope": f"openid email {SCOPE}", "state": state,
                                       "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent select_account"})

    async def _finish(self, code: str, verifier: str, redirect: str) -> str:
        got = await self._trade({"grant_type": "authorization_code", "code": code, "code_verifier": verifier, "redirect_uri": redirect})
        if SCOPE not in got.get("scope", "").split() or not got.get("refresh_token"):
            raise DriveError("OmniHub needs the permission for its own folder in your Google Drive. Sign in again and tick it.")
        part = got.get("id_token", "..").split(".")[1]  # it comes straight from Google over a safe connection
        try:
            email = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))).get("email", "")
        except ValueError:
            email = ""
        await asyncio.to_thread(self.save, refresh=got["refresh_token"], access=got["access_token"], until=time.time() + got.get("expires_in", 3600))
        return email

    async def _trade(self, form: dict[str, str]) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=30) as c:
                r = await c.post(TOKEN, data={**form, "client_id": CLIENT, **({"client_secret": CLIENT_KEY} if CLIENT_KEY else {})})
                got = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise DriveError("Google could not be reached. Check the connection.") from e
        if r.is_success and got.get("access_token"):
            return got
        if got.get("error") == "invalid_grant":
            raise SignedOut("Google ended the sign-in. Sign in again.")
        raise DriveError("Google did not finish the sign-in. Try it again.")

    async def _token(self, refused: str = "") -> str:
        async with self._renew:
            d = await asyncio.to_thread(self.data)
            if not d.get("refresh"):
                raise SignedOut("Sign in first.")
            if d.get("access") and d["access"] != refused and d.get("until", 0) > time.time() + 60:
                return d["access"]
            got = await self._trade({"grant_type": "refresh_token", "refresh_token": d["refresh"]})
            await asyncio.to_thread(self.save, access=got["access_token"], until=time.time() + got.get("expires_in", 3600))
            return got["access_token"]

    async def sign_out(self) -> None:
        d = await asyncio.to_thread(self.data)
        await asyncio.to_thread(self.vault.delete, NAME)
        if d.get("refresh"):
            try:
                async with httpx.AsyncClient(timeout=15) as c:
                    await c.post(REVOKE, data={"token": d["refresh"]})
            except httpx.HTTPError:
                pass  # the person can also end it in their Google account

    # files ---------------------------------------------------------------
    async def _ask(self, method: str, url: str, **k: Any) -> httpx.Response:
        refused, extra = "", k.pop("headers", {})
        for turn in range(4):
            refused_now = await self._token(refused)
            try:
                async with httpx.AsyncClient(timeout=120) as c:
                    r = await c.request(method, url, headers={**extra, "Authorization": f"Bearer {refused_now}"}, **k)
            except httpx.HTTPError as e:
                raise DriveError("Google Drive could not be reached. It goes on as soon as there is a connection.") from e
            if r.is_success or r.status_code == 404:
                return r
            why = r.text
            if r.status_code == 401 and not refused:
                refused = refused_now
                continue
            if "storageQuotaExceeded" in why:
                raise DriveError("Your Google Drive is full, so nothing more could be saved there.")
            if turn < 3 and (r.status_code in (429, 500, 502, 503, 504) or "ateLimitExceeded" in why):
                await asyncio.sleep(2 ** turn)
                continue
            if r.status_code == 401:
                raise SignedOut("Google ended the sign-in. Sign in again.")
            break
        raise DriveError(f"Google Drive answered with an error ({r.status_code}).")

    async def files(self) -> list[dict[str, Any]]:
        out, page = [], ""
        while True:
            r = (await self._ask("GET", f"{API}/drive/v3/files", params={"spaces": "appDataFolder", "pageSize": 1000, "fields": "nextPageToken,files(id,name,createdTime,appProperties)",
                                                                       **({"pageToken": page} if page else {})})).json()
            out += r.get("files", [])
            if not (page := r.get("nextPageToken", "")):
                return out

    async def read(self, id_: str) -> str | None:
        r = await self._ask("GET", f"{API}/drive/v3/files/{id_}", params={"alt": "media"})
        return None if r.status_code == 404 else r.text

    async def write(self, name: str, text: str, about: dict[str, str], id_: str = "") -> str:
        meta: dict[str, Any] = {"appProperties": about, **({} if id_ else {"name": name, "parents": ["appDataFolder"]})}
        method, url = ("PATCH", f"{API}/upload/drive/v3/files/{id_}") if id_ else ("POST", f"{API}/upload/drive/v3/files")
        if len(text) < SMALL:
            line = secrets.token_hex(16)
            body = (f"--{line}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(meta)}\r\n--{line}\r\nContent-Type: text/plain\r\n\r\n{text}\r\n--{line}--").encode()
            r = await self._ask(method, url, params={"uploadType": "multipart", "fields": "id"}, content=body, headers={"Content-Type": f"multipart/related; boundary={line}"})
        else:
            r = await self._ask(method, url, params={"uploadType": "resumable", "fields": "id"}, json=meta, headers={"X-Upload-Content-Type": "text/plain"})
            if r.status_code != 404:
                r = await self._ask("PUT", r.headers["location"], content=text.encode(), headers={"Content-Type": "text/plain"})
        return await self.write(name, text, about) if r.status_code == 404 and id_ else r.json()["id"]

    async def post(self, to: str) -> tuple[list[dict[str, Any]], float]:
        """What other devices left for this one, and what time it is at Google: the clocks of two devices may differ."""
        r = await self._ask("GET", f"{API}/drive/v3/files", params={"spaces": "appDataFolder", "pageSize": 200, "fields": "files(id,name,createdTime,appProperties)",
                                                                    "q": f"appProperties has {{ key='to' and value='{to}' }}"})
        return ([{**f, "v": (f.get("appProperties") or {}).get("v", "")} for f in r.json().get("files", [])],
                parsedate_to_datetime(r.headers["date"]).timestamp() if r.headers.get("date") else time.time())

    async def remove(self, id_: str) -> bool:
        """False when somebody else had already removed it."""
        return (await self._ask("DELETE", f"{API}/drive/v3/files/{id_}")).status_code != 404
