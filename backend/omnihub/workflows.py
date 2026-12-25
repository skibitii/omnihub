"""Workflows people make themselves: plain steps with a teammate and a task, without any template syntax.

A stage is {"id", "title", "prompt", "agents": [{"role", "output", "model"}], "back_to"} or {"id", "title", "human": true}.
"""
from __future__ import annotations

import json
import re
import secrets
from typing import Any

from pydantic import BaseModel, Field, ValidationError

ROUNDS = 2

COMPOSER = """You turn a description into a workflow for a team of AI teammates. Reply with one JSON object and nothing else.

{"name": "2 to 4 words",
 "steps": [{"title": "2 to 4 words", "who": ["<role id>"], "model": "<model id, or empty>", "task": "what this teammate does", "back_to": "<title of an earlier step, or empty>"},
           {"title": "2 to 4 words", "you": true}]}

- 1 to 8 steps, in order. Each step gets the user's request and the reports of all earlier steps.
- A step with "you": true stops until the user has looked at the work and approved it or asked for changes. Use it only where the user wants to look or approve. It is never the first step.
- Several people in "who" work on the step at the same time. Only one of them may have access "all".
- Only roles with access "all" can create or change files.
- Set "model" only when the user names an AI for a step. Otherwise leave it empty.
- Set "back_to" only for a step that checks work: when it finds problems, the work goes back to that earlier step.
- The workflow is used again for many requests, so a task never names one specific project, unless the user did.
- Apps for Android, programs for Windows and websites are written as a folder of HTML, CSS and JavaScript by one step with access "all", which tries them with try_app and makes the result with build_apk, build_windows_app or build_website. A program is never a website or a local server. Say so in its task when the workflow is about apps.
- The user reads what the last step writes, so end with a step that replies to them."""


class Step(BaseModel):
    title: str = Field(min_length=1, max_length=60)
    who: list[str] = Field(default_factory=list, max_length=4)
    model: str = ""
    task: str = ""
    back_to: str = ""
    you: bool = False


class Draft(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    steps: list[Step] = Field(min_length=1, max_length=12)


def read(text: str, roles: list[dict[str, Any]], models: set[str]) -> dict[str, Any]:
    """Checks a model's answer and makes a workflow of it. Raises ValueError when it is not usable."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON in the answer")
    try:
        d = Draft(**json.loads(text[start:end + 1]))
    except (TypeError, ValueError, ValidationError) as e:
        raise ValueError(str(e)) from None
    known = {r["id"] for r in roles}
    stages: list[dict[str, Any]] = []
    for n, s in enumerate(d.steps, 1):
        if s.you:
            if stages:
                stages.append({"id": f"s{n}", "title": s.title, "human": True})
            continue
        who = list(dict.fromkeys(w for w in s.who if w in known)) or [roles[0]["id"]]
        back = next((x["id"] for x in stages if x["title"].lower() == s.back_to.lower() and x.get("agents")), "")
        stages.append({"id": f"s{n}", "title": s.title, "prompt": s.task, "back_to": back,
                       "agents": [{"role": w, "output": f"s{n}_{i}", "model": s.model if s.model in models else ""} for i, w in enumerate(who)]})
    if not stages:
        raise ValueError("no steps")
    return {"id": "wf-" + secrets.token_hex(4), "name": d.name, "plain": True, "stages": stages}


def check(pipes: Any) -> None:
    """Refuses settings the engine could not run."""
    if not isinstance(pipes, list) or not pipes:
        raise ValueError("Keep at least one workflow.")
    for p in pipes:
        stages = p.get("stages") if isinstance(p, dict) else None
        if not stages or not p.get("id") or not str(p.get("name", "")).strip():
            raise ValueError("Every workflow needs a name and at least one step.")
        if stages[0].get("human") or any(not s.get("human") and not s.get("agents") for s in stages):
            raise ValueError("Every step needs somebody to do it, and your check-in cannot come first.")
        if len({s.get("id") for s in stages}) != len(stages):
            raise ValueError("Two steps have the same id.")


def before(stages: list[dict[str, Any]], i: int, builders: set[str]) -> dict[str, Any] | None:
    """Where the work goes when a person asks for changes: the last step before this one that makes something."""
    earlier = [s for s in reversed(stages[:i]) if s.get("agents")]
    return next((s for s in earlier if any(a["role"] in builders and not a.get("tools") for a in s["agents"])), None) \
        or next((s for s in earlier if not s.get("back_to")), None) or (earlier[0] if earlier else None)


# Shared with the Android app through device_defaults.py.
SAY = {
    "request": "The user asked for:\n{text}",
    "report": 'From the step "{title}" by {name}:\n{text}',
    "feedback": "The user looked at the work and wants this changed:\n{text}",
    "part": 'Your part now, the step "{title}":\n{text}',
    "again": "This step was done before. Improve what is there instead of starting over.",
    "preview": "The user looks at the work before it is installed. When you pack an app, set install to false.",
    "check": "List only real problems, each with how to see it, and say what you could not check. End with one line: VERDICT: FIX if something "
             "is missing, broken, or would bother a normal user, otherwise VERDICT: PASS",
    "last": "This is the last step, and what you write is what the user reads. Start with the result. Claim only what the reports show. Keep it short.",
    "report_back": "Do only your part, and do it completely. Do not ask questions; choose the most sensible option and say which one you chose. "
                   "Finish with a short report the next teammate can work from.",
    "nothing": "Do this step for what the user asked.",
}


def brief(state: dict[str, Any], stage: dict[str, Any], names: dict[str, str]) -> str:
    """What a teammate is told: the request, what was done so far, and their own task."""
    v, stages = state["vars"], state["pipeline"]["stages"]

    def say(key: str, **values: str) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: values[m[1]], SAY[key])
    bits = [say("request", text=v["request"])]
    bits += [say("report", title=s["title"], name=names.get(a["role"], a["role"]), text=v[a["output"]][:20000])
             for s in stages for a in s.get("agents", []) if a["output"] in v]
    if v.get("feedback") not in (None, "None"):
        bits.append(say("feedback", text=v["feedback"]))
    bits.append(say("part", title=stage["title"], text=stage.get("prompt") or SAY["nothing"]))
    if any(s.get("human") for s in stages[stages.index(stage):]):
        bits.append(SAY["preview"])
    if stage.get("back_to"):
        bits.append(SAY["check"])
    elif stage is stages[-1]:
        bits.append(SAY["last"])
    else:
        bits += [*([SAY["again"]] if any(a["output"] in v for a in stage["agents"]) else []), SAY["report_back"]]
    return "\n\n".join(bits)
