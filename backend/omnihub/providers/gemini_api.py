"""Gemini through the google-genai SDK."""
from __future__ import annotations

import base64
import os
import re
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
from google import genai
from google.genai import errors, types

from .base import (Completion, Event, ModelInfo, ProviderAdapter, ProviderError, ReasoningDelta, Request, TextDelta,
                   Usage, is_gone, newest)

EFFORT = {"low": "LOW", "medium": "MEDIUM", "high": "HIGH", "max": "XHIGH"}


class GeminiAdapter(ProviderAdapter):
    id = "gemini"
    name = "Gemini (Google AI API)"
    coord_space = "norm1000"  # Gemini reports positions on a 0-1000 grid
    needs = "API key from aistudio.google.com"

    def __init__(self, key: Callable[[], str | None]):
        self._key = key

    def _env(self) -> str | None:
        return os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")

    def _client(self, timeout: float = 60) -> genai.Client:
        key = self._key() or self._env()
        if not key:
            raise ProviderError("Add your Google AI API key in Settings, under Models and keys.")
        return genai.Client(api_key=key, http_options=types.HttpOptions(timeout=int(timeout * 1000)))

    async def status(self) -> dict[str, Any]:
        if self._key():
            return {"ready": True, "detail": "Key saved"}
        return {"ready": bool(self._env()), "detail": "Using GEMINI_API_KEY" if self._env() else "No key yet"}

    async def models(self) -> list[ModelInfo]:
        out = []
        try:
            async for m in await self._client().aio.models.list():
                id_ = (m.name or "").removeprefix("models/")
                if "generateContent" in (m.supported_actions or []) and id_.startswith("gemini") \
                        and not any(x in id_ for x in ("tts", "image", "embedding", "audio", "live")):
                    out.append(ModelInfo(id_, m.display_name or id_))
        except errors.APIError as e:
            raise self._translate(e) from e
        return sorted(out, key=lambda m: newest(m.id))  # Google lists the oldest first

    @staticmethod
    def _translate(e: errors.APIError) -> ProviderError:
        if e.code in (401, 403) or "API key not valid" in str(e):
            return ProviderError("Google rejected the API key. Check it in Settings.")
        if e.code == 429:
            if re.search(r"limit: 0\b", str(e)):
                return ProviderError("this Google account has no quota for it.", rest=86400, quota=True)
            return ProviderError("Gemini rate limit reached.", retryable=True, rest=600)
        if is_gone(e.code, str(e.message)):
            return ProviderError("Google no longer offers it to this account.", gone=True)
        return ProviderError(f"Gemini error {e.code}: {e.message}", retryable=(e.code or 0) >= 500)

    def _contents(self, req: Request) -> list[types.Content]:
        out = []
        for m in req.messages:
            raw = m.get("raw")
            if raw and raw.get("provider") == self.id and raw.get("model") == req.model:
                out.append(types.Content.model_validate(raw["content"]))
                continue
            parts = []
            for p in m["parts"]:
                if p["type"] == "text":
                    parts.append(types.Part(text=p["text"]))
                elif p["type"] == "image":
                    parts.append(types.Part.from_bytes(data=base64.b64decode(p["data"]), mime_type=p["media_type"]))
                elif p["type"] == "tool_call":
                    # A call made by another model is retold as text: Gemini wants its own signature on real calls.
                    parts.append(types.Part(text=f"[used tool {p['name']} with {p['args']}]"))
                else:
                    text = "\n".join(c["text"] for c in p["content"] if c["type"] == "text") or "ok"
                    parts.append(types.Part(function_response=types.FunctionResponse(
                        id=p["id"] if not p["id"].startswith("gem_") else None, name=p["name"],
                        response={"error" if p["is_error"] else "result": text},
                        parts=[types.FunctionResponsePart(inline_data=types.FunctionResponseBlob(
                            data=base64.b64decode(c["data"]), mime_type=c["media_type"]))
                            for c in p["content"] if c["type"] == "image"] or None)))
            out.append(types.Content(role="model" if m["role"] == "assistant" else "user", parts=parts))
        return out

    async def stream(self, req: Request) -> AsyncIterator[Event]:
        thinking: types.ThinkingConfig | None = types.ThinkingConfig(
            include_thoughts=True, thinking_level=EFFORT[req.effort] if req.effort else None)
        contents = self._contents(req)
        client = self._client(req.timeout)
        while True:
            config = types.GenerateContentConfig(
                system_instruction=req.system or None, temperature=req.temperature, max_output_tokens=req.max_tokens,
                thinking_config=thinking,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                tools=[types.Tool(function_declarations=[types.FunctionDeclaration(
                    name=t.name, description=t.description, parameters_json_schema=t.schema) for t in req.tools])]
                if req.tools else None)
            parts: list[types.Part] = []
            usage, finish = None, None
            try:
                async for chunk in await client.aio.models.generate_content_stream(
                        model=req.model, contents=contents, config=config):
                    usage = chunk.usage_metadata or usage
                    cand = chunk.candidates[0] if chunk.candidates else None
                    if not cand:
                        continue
                    finish = cand.finish_reason or finish
                    for p in (cand.content.parts if cand.content else None) or []:
                        parts.append(p)
                        if p.text:
                            yield ReasoningDelta(p.text) if p.thought else TextDelta(p.text)
                break
            except errors.APIError as e:
                if e.code == 400 and not parts and thinking and "think" in str(e).lower():
                    # Older models know budgets only, and some do not think at all.
                    thinking = types.ThinkingConfig(include_thoughts=True) if thinking.thinking_level else None
                    continue
                raise self._translate(e) from e
            except httpx.HTTPError as e:
                raise ProviderError("Could not reach Google. Check your connection.", retryable=True) from e
        calls = [{"id": p.function_call.id or f"gem_{len(req.messages)}_{i}", "name": p.function_call.name,
                  "args": dict(p.function_call.args or {})} for i, p in enumerate(parts) if p.function_call]
        reason = finish.name if finish else "STOP"
        stop = "length" if reason == "MAX_TOKENS" else "tool_use" if calls and reason == "STOP" else \
            "end" if reason == "STOP" else "refusal"
        cached = (usage.cached_content_token_count or 0) if usage else 0
        yield Completion(
            text="".join(p.text for p in parts if p.text and not p.thought),
            tool_calls=calls if stop == "tool_use" else [], stop=stop, model=req.model,
            usage=Usage((usage.prompt_token_count or 0) - cached,
                        (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0), cached) if usage else Usage(),
            raw={"provider": self.id, "model": req.model, "content": types.Content(role="model", parts=parts).model_dump(
                mode="json", exclude_none=True)} if parts else None)
