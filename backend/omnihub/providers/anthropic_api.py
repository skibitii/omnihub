"""Claude through the official Anthropic SDK."""
from __future__ import annotations

import os
import re
from collections.abc import AsyncIterator, Callable
from typing import Any

import anthropic

from .base import (Completion, Event, ModelInfo, Notice, ProviderAdapter, ProviderError, ReasoningDelta, Request,
                   TextDelta, Usage)

FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Models with safety classifiers that support the server-side refusal fallback.
FALLBACK_MODELS = re.compile(r"^claude-(fable-5|opus-5|sonnet-5-[56])")
# Models that predate adaptive thinking and the effort setting.
LEGACY = re.compile(r"^claude-(haiku-4-5|opus-4-5|sonnet-4-5|3)")


class AnthropicAdapter(ProviderAdapter):
    id = "anthropic"
    name = "Claude (Anthropic API)"
    supports_temperature = False  # the API rejects sampling settings
    needs = "API key from platform.claude.com"

    def __init__(self, key: Callable[[], str | None]):
        self._key = key
        self._limits: dict[str, int] = {}

    def _client(self) -> anthropic.AsyncAnthropic:
        key = self._key() or os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise ProviderError("Add your Anthropic API key in Settings, under Models and keys.")
        return anthropic.AsyncAnthropic(api_key=key)

    async def status(self) -> dict[str, Any]:
        if self._key():
            return {"ready": True, "detail": "Key saved"}
        if os.environ.get("ANTHROPIC_API_KEY"):
            return {"ready": True, "detail": "Using ANTHROPIC_API_KEY"}
        return {"ready": False, "detail": "No key yet"}

    async def models(self) -> list[ModelInfo]:
        out = []
        async with self._client() as c:
            async for m in c.models.list():
                self._limits[m.id] = m.max_tokens or 0
                caps = m.capabilities
                out.append(ModelInfo(m.id, m.display_name, vision=bool(caps.image_input.supported) if caps else True))
        return out

    @staticmethod
    def _part(p: dict[str, Any]) -> dict[str, Any]:
        if p["type"] == "text":
            return {"type": "text", "text": p["text"] or "(empty)"}
        if p["type"] == "image":
            return {"type": "image", "source": {"type": "base64", "media_type": p["media_type"], "data": p["data"]}}
        if p["type"] == "tool_call":
            return {"type": "tool_use", "id": p["id"], "name": p["name"], "input": p["args"]}
        return {"type": "tool_result", "tool_use_id": p["id"], "is_error": p["is_error"],
                "content": [AnthropicAdapter._part(c) for c in p["content"]]}

    def _messages(self, req: Request) -> list[dict[str, Any]]:
        out = []
        for m in req.messages:
            raw = m.get("raw")
            if raw and raw.get("provider") == self.id and raw.get("model") == req.model:
                out.append({"role": "assistant", "content": raw["content"]})
            else:
                out.append({"role": "assistant" if m["role"] == "assistant" else "user",
                            "content": [self._part(p) for p in m["parts"]]})
        return out

    def history_edited(self, raw):
        """Thinking blocks are only valid against the exact history that produced them."""
        if not raw or raw.get("provider") != self.id:
            return raw
        return {**raw, "content": [b for b in raw["content"] if b["type"] not in ("thinking", "redacted_thinking")]}

    async def stream(self, req: Request) -> AsyncIterator[Event]:
        legacy = bool(LEGACY.match(req.model))
        cap = self._limits.get(req.model) or (64_000 if legacy else 128_000)
        kwargs: dict[str, Any] = {
            "model": req.model, "max_tokens": min(req.max_tokens or 64_000, cap),
            "messages": self._messages(req), "cache_control": {"type": "ephemeral"},
        }
        if req.system:
            kwargs["system"] = req.system
        if req.tools:
            kwargs["tools"] = [{"name": t.name, "description": t.description, "input_schema": t.schema,
                                "eager_input_streaming": True} for t in req.tools]
        if not legacy:
            kwargs["thinking"] = {"type": "adaptive", "display": "summarized"}
            if req.effort:
                kwargs["output_config"] = {"effort": req.effort}
        async with self._client().with_options(timeout=req.timeout) as client:
            if FALLBACK_MODELS.match(req.model):
                kwargs |= {"betas": [FALLBACK_BETA], "fallbacks": "default"}
                api: Any = client.beta.messages
            else:
                api = client.messages
            try:
                async with api.stream(**kwargs) as stream:
                    async for ev in stream:
                        if ev.type == "content_block_delta":
                            if ev.delta.type == "text_delta":
                                yield TextDelta(ev.delta.text)
                            elif ev.delta.type == "thinking_delta" and ev.delta.thinking:
                                yield ReasoningDelta(ev.delta.thinking)
                        elif ev.type == "content_block_stop" and ev.content_block.type == "thinking":
                            yield ReasoningDelta("\n\n")
                    final = await stream.get_final_message()
            except ValueError as e:
                raise ProviderError(f"Claude sent a tool call that could not be read: {e}", retryable=True) from e
            except anthropic.AuthenticationError as e:
                raise ProviderError("Anthropic rejected the API key. Check it in Settings.") from e
            except anthropic.NotFoundError as e:
                raise ProviderError("Anthropic does not offer it to this account.", gone=True) from e
            except anthropic.RateLimitError as e:
                raise ProviderError("Anthropic rate limit reached.", retryable=True, rest=600) from e
            except anthropic.APIStatusError as e:
                raise ProviderError(f"Anthropic error {e.status_code}: {e.message}",
                                    retryable=e.status_code >= 500 or e.type == "overloaded_error") from e
            except anthropic.APIConnectionError as e:
                raise ProviderError("Could not reach Anthropic. Check your connection.", retryable=True) from e

        content = final.to_dict()["content"]
        if any(b["type"] == "fallback" for b in content):
            yield Notice(f"{req.model} declined, so {final.model} continued.")
        stop = {"tool_use": "tool_use", "max_tokens": "length", "refusal": "refusal",
                "model_context_window_exceeded": "length"}.get(final.stop_reason or "", "end")
        if final.stop_reason == "schema_enforcement_failed":
            raise ProviderError("Claude's output did not match the tool format.", retryable=True)
        u = final.usage
        yield Completion(
            text="".join(b.text for b in final.content if b.type == "text"),
            # A cut-off or refused turn can hold half a tool call, which must never run.
            tool_calls=[{"id": b.id, "name": b.name, "args": b.input} for b in final.content if b.type == "tool_use"]
            if stop == "tool_use" else [],
            usage=Usage(u.input_tokens, u.output_tokens, u.cache_read_input_tokens or 0,
                        u.cache_creation_input_tokens or 0),
            stop=stop, model=final.model,
            raw={"provider": self.id, "model": req.model, "content": content})
