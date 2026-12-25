"""Local models: Ollama, LM Studio and .gguf files."""
from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import re
import socket
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx

from .base import ModelInfo, ProviderError
from .cli import NO_WINDOW, find_cli, kill_tree
from .openai_api import CompatAdapter


class OllamaAdapter(CompatAdapter):
    needs = "Ollama from ollama.com"

    def __init__(self, host: str = "http://127.0.0.1:11434"):
        super().__init__("ollama", "Ollama", f"{host}/v1", kind="local")
        self.host = host
        self._vision: dict[str, bool] = {}

    def _http(self, timeout: float | None = 10) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.host, timeout=timeout)

    async def status(self) -> dict[str, Any]:
        try:
            async with self._http(3) as c:
                v = (await c.get("/api/version")).json()["version"]
            return {"ready": True, "detail": f"Running, version {v}"}
        except (httpx.HTTPError, KeyError, ValueError):
            exe = find_cli("ollama", r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")
            return {"ready": False, "detail": "Installed, but not running" if exe else "Not installed"}

    async def models(self) -> list[ModelInfo]:
        out = []
        async with self._http() as c:
            for m in (await c.get("/api/tags")).raise_for_status().json().get("models", []):
                name = m["name"]
                if name not in self._vision:
                    try:
                        caps = (await c.post("/api/show", json={"model": name})).json().get("capabilities", [])
                    except (httpx.HTTPError, ValueError):
                        caps = []
                    if caps and "completion" not in caps:
                        continue
                    self._vision[name] = "vision" in caps
                out.append(ModelInfo(name, name, vision=self._vision[name], local=True, extra={"size": m.get("size", 0)}))
        return out

    async def _ndjson(self, path: str, body: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        async with self._http(None) as c, c.stream("POST", path, json=body) as r:
            if r.status_code >= 400:
                raise ProviderError(f"Ollama: {(await r.aread()).decode('utf-8', 'replace')[:300]}")
            async for line in r.aiter_lines():
                if line.strip():
                    ev = json.loads(line)
                    if ev.get("error"):
                        raise ProviderError(f"Ollama: {ev['error']}")
                    yield ev

    async def pull(self, model: str) -> AsyncIterator[dict[str, Any]]:
        async for ev in self._ndjson("/api/pull", {"model": model}):
            yield ev

    async def remove(self, model: str) -> None:
        async with self._http() as c:
            (await c.request("DELETE", "/api/delete", json={"model": model})).raise_for_status()

    async def import_gguf(self, path: Path, name: str) -> AsyncIterator[dict[str, Any]]:
        def digest() -> str:
            h = hashlib.sha256()
            with open(path, "rb") as f:
                while block := f.read(8 * 1024 * 1024):
                    h.update(block)
            return "sha256:" + h.hexdigest()

        async def body() -> AsyncIterator[bytes]:
            with open(path, "rb") as f:
                while block := await asyncio.to_thread(f.read, 4 * 1024 * 1024):
                    yield block

        yield {"status": "Reading the file"}
        sha = await asyncio.to_thread(digest)
        async with self._http(None) as c:
            if (await c.head(f"/api/blobs/{sha}")).status_code != 200:
                yield {"status": "Copying the file into Ollama"}
                (await c.post(f"/api/blobs/{sha}", content=body(),
                              headers={"Content-Length": str(path.stat().st_size)})).raise_for_status()
        async for ev in self._ndjson("/api/create", {"model": name, "files": {path.name: sha}}):
            yield ev


class LlamaCppServer:
    """Runs one .gguf at a time with llama-cpp-python's server, for people without Ollama."""

    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.port = 0
        self.model = ""

    @staticmethod
    def available() -> bool:
        return all(importlib.util.find_spec(m) for m in ("llama_cpp", "uvicorn", "sse_starlette"))

    async def start(self, path: Path) -> None:
        self.stop()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.model = path.stem
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "llama_cpp.server", "--model", str(path), "--model_alias", self.model,
             "--host", "127.0.0.1", "--port", str(self.port), "--n_ctx", "8192"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        async with httpx.AsyncClient() as c:
            for _ in range(240):
                if self.proc.poll() is not None:
                    raise ProviderError("llama.cpp could not load this file.")
                try:
                    if (await c.get(f"http://127.0.0.1:{self.port}/v1/models", timeout=1)).status_code == 200:
                        return
                except httpx.HTTPError:
                    await asyncio.sleep(0.5)
        self.stop()
        raise ProviderError("llama.cpp took too long to load this file.")

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            kill_tree(self.proc.pid)
        self.proc = None


def check_gguf(raw: str) -> tuple[Path, str]:
    path = Path(raw).expanduser()
    if not path.is_file():
        raise ProviderError("That file does not exist.")
    with open(path, "rb") as f:
        if f.read(4) != b"GGUF":
            raise ProviderError("That is not a GGUF model file.")
    return path, re.sub(r"[^a-z0-9._-]+", "-", path.stem.lower()).strip("-.") or "local-model"
