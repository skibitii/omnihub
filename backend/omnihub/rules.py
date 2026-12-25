"""Cascading rules, merged in a fixed order: global, then role, then model.

Text is appended layer by layer (a layer can choose to replace what came before).
Single values take the last layer that sets them. allowed_tools takes the last
layer that sets it, but blocked_tools adds up, so a global block always holds.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Effort = Literal["low", "medium", "high", "max"]


class RuleSet(BaseModel):
    prompt: str = ""
    prompt_mode: Literal["append", "replace"] = "append"
    allowed_tools: list[str] | None = None
    blocked_tools: list[str] = Field(default_factory=list)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=1)
    effort: Effort | None = None


class EffectiveRules(BaseModel):
    system: str = ""
    allowed_tools: list[str] | None = None
    blocked_tools: list[str] = Field(default_factory=list)
    temperature: float | None = None
    max_tokens: int | None = None
    effort: Effort | None = None
    sources: dict[str, str] = Field(default_factory=dict)

    def permits(self, tool: str) -> bool:
        if any(_match(p, tool) for p in self.blocked_tools):
            return False
        return self.allowed_tools is None or any(_match(p, tool) for p in self.allowed_tools)


def _match(pattern: str, tool: str) -> bool:
    return tool.startswith(pattern[:-1]) if pattern.endswith("*") else tool == pattern


def merge(global_: RuleSet, role: RuleSet, model: RuleSet, *, role_prompt: str = "") -> EffectiveRules:
    out = EffectiveRules()
    texts: list[str] = []
    for name, layer in (("global", global_), ("role", role), ("model", model)):
        if layer.prompt_mode == "replace" and layer.prompt.strip():
            texts.clear()
        if name == "role" and role_prompt.strip():
            texts.append(role_prompt.strip())
        if layer.prompt.strip():
            texts.append(layer.prompt.strip())
        for key in ("allowed_tools", "temperature", "max_tokens", "effort"):
            if (v := getattr(layer, key)) is not None:
                setattr(out, key, v)
                out.sources[key] = name
        for t in layer.blocked_tools:
            if t not in out.blocked_tools:
                out.blocked_tools.append(t)
    out.system = "\n\n".join(texts)
    return out


def role_rules(role: dict[str, Any]) -> RuleSet:
    return RuleSet(**(role.get("rules") or {}))
