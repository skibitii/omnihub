"""OpenAI (Responses API) and any OpenAI-compatible server (Chat Completions)."""
from __future__ import annotations

import json
import os
import re
from collections.abc import AsyncIterator, Callable
from typing import Any

import openai

from .base import (Completion, Event, ModelInfo, ProviderAdapter, ProviderError, ReasoningDelta, Request, TextDelta,
                   Usage, is_gone, result_text, with_degrade)

EFFORT = {"low": "low", "medium": "medium", "high": "high", "max": "xhigh"}
CHAT = re.compile(r"^(gpt-|o\d|chatgpt)")
NOT_CHAT = re.compile(r"audio|realtime|image|tts|transcribe|embed|moderation|search|instruct|live|codex-mini-latest")
OPTIONAL = {
    "reasoning": ("reasoning",), "reasoning_effort": ("reasoning_effort", "reasoning effort", "think"),
    "temperature": ("temperature",), "stream_options": ("stream_options",), "include": ("include", "encrypted"),
}


def parse_args(raw: str) -> dict[str, Any]:
    try:
        v = json.loads(raw or "{}")
    except ValueError:
        return {"__invalid_json__": raw}
    return v if isinstance(v, dict) else {"__invalid_json__": raw}


def translate(e: Exception, who: str) -> ProviderError:
    if isinstance(e, openai.AuthenticationError):
        return ProviderError(f"{who} rejected the API key. Check it in Settings.")
    if isinstance(e, openai.RateLimitError):
        hard = "insufficient_quota" in str(e)
        return ProviderError(f"{who}: {'the account is out of credit' if hard else 'rate limit reached'}.", retryable=not hard, rest=600)
    if isinstance(e, openai.APIStatusError) and e.status_code == 402:
        return ProviderError(f"{who}: the account is out of credit.", rest=600)
    if isinstance(e, openai.APIStatusError) and is_gone(e.status_code, e.message):
        return ProviderError(f"{who} does not offer it to this account.", gone=True)
    if isinstance(e, openai.APIStatusError):
        return ProviderError(f"{who} error {e.status_code}: {e.message}", retryable=e.status_code >= 500)
    if isinstance(e, openai.APIConnectionError):
        return ProviderError(f"Could not reach {who}. Check that it is running and reachable.", retryable=True)
    return ProviderError(f"{who}: {e}")


class OpenAIAdapter(ProviderAdapter):
    id = "openai"
    name = "OpenAI API"
    needs = "API key from platform.openai.com"

    def __init__(self, key: Callable[[], str | None]):
        self._key = key

    async def _connect(self, timeout: float = 60) -> openai.AsyncOpenAI:
        key = self._key() or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise ProviderError("Add your OpenAI API key in Settings, under Models and keys.")
        return openai.AsyncOpenAI(api_key=key, timeout=timeout)

    async def status(self) -> dict[str, Any]:
        if self._key():
            return {"ready": True, "detail": "Key saved"}
        if os.environ.get("OPENAI_API_KEY"):
            return {"ready": True, "detail": "Using OPENAI_API_KEY"}
        return {"ready": False, "detail": "No key yet"}

    async def models(self) -> list[ModelInfo]:
        try:
            async with await self._connect() as c:
                ids = [m.id async for m in c.models.list()]
        except openai.OpenAIError as e:
            raise translate(e, "OpenAI") from e
        return [ModelInfo(i, i) for i in sorted(ids, reverse=True) if CHAT.search(i) and not NOT_CHAT.search(i)]

    def _input(self, req: Request) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for m in req.messages:
            raw = m.get("raw")
            if raw and raw.get("provider") == self.id and raw.get("model") == req.model:
                out.extend(raw["items"])
                continue
            content = []
            for p in m["parts"]:
                if p["type"] == "text":
                    content.append({"type": "output_text" if m["role"] == "assistant" else "input_text", "text": p["text"]})
                elif p["type"] == "image":
                    content.append(self._image(p))
                elif p["type"] == "tool_call":
                    out.append({"type": "function_call", "call_id": p["id"], "name": p["name"],
                                "arguments": json.dumps(p["args"])})
                else:
                    out.append({"type": "function_call_output", "call_id": p["id"], "output": [
                        {"type": "input_text", "text": c["text"]} if c["type"] == "text" else self._image(c)
                        for c in p["content"]]})
            if content:
                out.append({"role": "assistant" if m["role"] == "assistant" else "user", "content": content})
        return out

    @staticmethod
    def _image(p: dict[str, Any]) -> dict[str, Any]:
        return {"type": "input_image", "detail": "high", "image_url": f"data:{p['media_type']};base64,{p['data']}"}

    def _shape(self, kwargs: dict[str, Any]) -> dict[str, Any]:
        return kwargs

    async def _send(self, client: openai.AsyncOpenAI, kwargs: dict[str, Any]) -> Any:
        return await client.responses.create(**kwargs)

    def _failed(self, err: Any) -> ProviderError:
        return ProviderError(f"OpenAI: {err.message if err else 'the response failed'}", retryable=True)

    def _translate(self, e: Exception) -> ProviderError:
        return translate(e, "OpenAI")

    async def stream(self, req: Request) -> AsyncIterator[Event]:
        kwargs: dict[str, Any] = {"model": req.model, "input": self._input(req), "store": False, "stream": True,
                                  "include": ["reasoning.encrypted_content"]}
        if req.system:
            kwargs["instructions"] = req.system
        if req.max_tokens:
            kwargs["max_output_tokens"] = req.max_tokens
        if req.temperature is not None:
            kwargs["temperature"] = req.temperature
        kwargs["reasoning"] = {"summary": "auto", **({"effort": EFFORT[req.effort]} if req.effort else {})}
        if req.tools:
            kwargs["tools"] = [{"type": "function", "name": t.name, "description": t.description,
                                "parameters": t.schema, "strict": False} for t in req.tools]
        kwargs, final = self._shape(kwargs), None
        try:
            async with await self._connect(req.timeout) as client:
                stream = await with_degrade(lambda k: self._send(client, k), kwargs, openai.BadRequestError, OPTIONAL)
                async for ev in stream:
                    if ev.type == "response.output_text.delta":
                        yield TextDelta(ev.delta)
                    elif ev.type == "response.reasoning_summary_text.delta":
                        yield ReasoningDelta(ev.delta)
                    elif ev.type in ("response.completed", "response.incomplete"):
                        final = ev.response
                    elif ev.type == "response.failed":
                        raise self._failed(ev.response.error)
                    elif ev.type == "error":
                        raise self._failed(ev)
        except openai.OpenAIError as e:
            raise self._translate(e) from e
        if final is None:
            raise ProviderError("OpenAI closed the stream early.", retryable=True)
        calls = [{"id": o.call_id, "name": o.name, "args": parse_args(o.arguments)}
                 for o in final.output if o.type == "function_call"]
        refused = any(c.type == "refusal" for o in final.output if o.type == "message" for c in o.content)
        done = final.status == "completed"
        u = final.usage
        cached = u.input_tokens_details.cached_tokens if u else 0
        yield Completion(
            text=final.output_text, tool_calls=calls if done else [],
            usage=Usage((u.input_tokens - cached) if u else 0, u.output_tokens if u else 0, cached),
            stop="refusal" if refused else "length" if not done else "tool_use" if calls else "end", model=final.model,
            raw={"provider": self.id, "model": req.model,
                 "items": [o.model_dump(mode="json", exclude_none=True) for o in final.output]})


class CompatAdapter(ProviderAdapter):
    """Ollama, LM Studio, llama.cpp and custom endpoints."""

    def __init__(self, id_: str, name: str, base_url: str, key: Callable[[], str | None] = lambda: None,
                 kind: str = "cloud", coord_space: str = "pixel"):
        self.id, self.name, self.kind, self.coord_space = id_, name, kind, coord_space
        self.base_url = base_url.rstrip("/")
        self._key = key

    def _client(self, timeout: float = 20) -> openai.AsyncOpenAI:
        return openai.AsyncOpenAI(api_key=self._key() or "not-needed", base_url=self.base_url, timeout=timeout, max_retries=1)

    async def status(self) -> dict[str, Any]:
        try:
            async with self._client(4) as c:
                await c.with_options(max_retries=0).models.list()
            return {"ready": True, "detail": f"Connected to {self.base_url}"}
        except openai.APIStatusError as e:
            return {"ready": e.status_code == 404, "detail": f"Server answered with error {e.status_code}"}
        except openai.OpenAIError:
            return {"ready": False, "detail": "Not running"}

    async def models(self) -> list[ModelInfo]:
        try:
            async with self._client() as c:
                return [ModelInfo(m.id, m.id, local=self.kind == "local") async for m in c.models.list()
                        if "embed" not in m.id]
        except openai.OpenAIError as e:
            raise translate(e, self.name) from e

    def _messages(self, req: Request) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = [{"role": "system", "content": req.system}] if req.system else []
        for m in req.messages:
            raw = m.get("raw")
            if raw and raw.get("provider") == self.id and raw.get("model") == req.model:
                out.append(raw["message"])
                continue
            texts = [p["text"] for p in m["parts"] if p["type"] == "text"]
            images = [p for p in m["parts"] if p["type"] == "image"]
            if m["role"] == "assistant":
                calls = [{"id": p["id"], "type": "function", "function": {"name": p["name"], "arguments": json.dumps(p["args"])}}
                         for p in m["parts"] if p["type"] == "tool_call"]
                out.append({"role": "assistant", "content": "\n".join(texts) or (None if calls else ""),
                            **({"tool_calls": calls} if calls else {})})
                continue
            for p in m["parts"]:
                if p["type"] == "tool_result":
                    out.append({"role": "tool", "tool_call_id": p["id"], "content": result_text(p)})
                    images += [c for c in p["content"] if c["type"] == "image"]
            if images:  # tool messages cannot carry pictures here, so they follow as a user message
                out.append({"role": "user", "content": [
                    {"type": "text", "text": "\n".join(texts) or "Current screen:"},
                    *({"type": "image_url", "image_url": {"url": f"data:{i['media_type']};base64,{i['data']}"}} for i in images)]})
            elif texts:
                out.append({"role": "user", "content": "\n".join(texts)})
        return out

    async def stream(self, req: Request) -> AsyncIterator[Event]:
        kwargs: dict[str, Any] = {"model": req.model, "messages": self._messages(req), "stream": True,
                                  "stream_options": {"include_usage": True}}
        if req.max_tokens:
            kwargs["max_tokens"] = req.max_tokens
        if req.temperature is not None:
            kwargs["temperature"] = req.temperature
        if req.effort:
            kwargs["reasoning_effort"] = "high" if req.effort == "max" else req.effort
        if req.tools:
            kwargs["tools"] = [{"type": "function", "function": {
                "name": t.name, "description": t.description, "parameters": t.schema}} for t in req.tools]
        text, calls, usage, finish, model = "", {}, Usage(), "", req.model
        thoughts: list[dict[str, Any]] = []
        try:
            async with self._client(req.timeout) as client:
                stream = await with_degrade(lambda k: client.chat.completions.create(**k), kwargs,
                                            openai.BadRequestError, OPTIONAL)
                async for chunk in stream:
                    if chunk.usage:
                        usage = Usage(chunk.usage.prompt_tokens, chunk.usage.completion_tokens)
                        if isinstance(cost := (chunk.usage.model_extra or {}).get("cost"), (int, float)):
                            usage.cost = float(cost)
                    if not chunk.choices:
                        continue
                    ch, model = chunk.choices[0], chunk.model or model
                    finish = ch.finish_reason or finish
                    extra = ch.delta.model_extra or {}
                    if think := extra.get("reasoning_content") or extra.get("reasoning"):
                        yield ReasoningDelta(str(think))
                    for t in extra.get("reasoning_details") or []:
                        same = next((x for x in thoughts if (x.get("type"), x.get("index")) == (t.get("type"), t.get("index"))), None)
                        if same is None or t.get("index") is None:
                            thoughts.append(dict(t))
                        else:
                            same |= {k: (same.get(k) or "") + v if k in ("text", "summary", "data") else v for k, v in t.items() if v is not None}
                    if ch.delta.content:
                        text += ch.delta.content
                        yield TextDelta(ch.delta.content)
                    for tc in ch.delta.tool_calls or []:
                        c = calls.setdefault(tc.index, {"id": "", "name": "", "args": ""})
                        c["id"] = tc.id or c["id"]
                        if tc.function:
                            c["name"] += tc.function.name or ""
                            c["args"] += tc.function.arguments or ""
        except openai.OpenAIError as e:
            raise translate(e, self.name) from e
        tool_calls = [{"id": c["id"] or f"call_{i}_{len(req.messages)}", "name": c["name"], "args": parse_args(c["args"])}
                      for i, c in sorted(calls.items())]
        cut = finish == "length"
        raw = None
        if thoughts and not cut:  # some models refuse to go on without their own notes
            raw = {"provider": self.id, "model": req.model, "message": {
                "role": "assistant", "content": text or None, "reasoning_details": thoughts,
                **({"tool_calls": [{"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": json.dumps(c["args"])}}
                                   for c in tool_calls]} if tool_calls else {})}}
        yield Completion(text=text, tool_calls=[] if cut else tool_calls, usage=usage, model=model, raw=raw,
                         stop="length" if cut else "tool_use" if tool_calls else "end")
