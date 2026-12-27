"""Auto mode: decides who does the work, on which of the connected AIs, and in which order.

A fast model reads the request and writes a small plan. The plan is checked here, because a model's answer is only
a suggestion, and there is a plain built-in plan for when no usable answer comes back.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field, ValidationError

from . import workflows
from .providers.base import Completion, ProviderError, Request, flatten

if TYPE_CHECKING:
    from .core import App
    from .runs import Run

STRONG = re.compile(r"opus|fable|mythos|ultra|(^|[-_ ])pro([-_ ]|$)|gpt-\d+(\.\d+)?$|gpt-[\d.]+-(astra|sol)\b|(^|/)o\d+$|neon", re.I)
LIGHT = re.compile(r"haiku|(?<!ge)mini|nano|lite|tiny|small|instant|gpt-[\d.]+-luna\b|[:-][1-4]b\b", re.I)
SKIP = re.compile(r"embed|audio|tts|whisper|image|realtime|moderation|transcribe|search|orchestrator|dall|sora|veo|live|gpt-[\d.]+-(pro|cyber)|rosalind|(^|/)o\d+-pro|deep-research", re.I)
BUILD = re.compile(r"\b(build|make|create|implement|develop|code|program|refactor|rewrite|fix|debug|add|convert|design|generate|set ?up|improve|update|upgrade|change|finish|continue|merge|combine|test|work on|get .{1,40} working)\b", re.I)
ASKING = re.compile(r"(?i)^\W*(so |and |hey |ok(ay)? |well )*(how|what|whats|why|who|when|where|which|is|are|was|were|do|does|did|has|have|should|tell me|explain|describe|summari[sz]e|write|list|compare|translate|give me)\b")
VERDICT = re.compile(r"VERDICT\W{0,6}(PASS|FIX)", re.I)
FIX_ROUNDS = 2

PLANNER = """You plan work for a team of AI teammates. You do not do the work. Reply with one JSON object and nothing else.

{"kind": "answer" | "team" | "computer",
 "summary": "one short sentence for the user: what will happen",
 "steps": [{"title": "2 to 4 words", "role": "<role id>", "model": "<model id>", "effort": "low" | "medium" | "high",
            "task": "complete instructions for this teammate", "together": false}],
 "reviewer": "<model id>"}

Choosing the kind:
- answer: questions, explanations, writing, ideas, and small changes to one or two files. Exactly one step. A teammate with access "none" can only write a reply. When anything has to be made, changed, improved, fixed, tested or continued, the step needs a role with access "all", also when the request is unclear or refers to earlier work.
- team: work with several distinct parts, such as building an app, a game or a site. 2 to 5 steps.
- computer: only when the user clearly wants a program or the screen itself operated with the mouse and keyboard. Exactly one step.
Use the smallest plan that does the job well.

Choosing people and models:
- Only roles with access "all" can create or change files. Give such a step a strong model that can run commands.
- Match the model to the step: strong models for building and hard thinking, light ones for simple text.
- If several providers are connected, spread the steps over them, and pick a reviewer from another provider than the builder.
- "together": true means the step may run at the same time as the step before it. Use it only for steps that do not need each other.
- Testing, fixing what the test finds, and the final reply are added automatically. Do not plan steps for them.
- The user's own words decide what is made. APK or Android app: an Android app with build_apk. EXE, program or Windows app: a Windows program with build_windows_app. Website, web page or landing page: a website with build_website. Never swap one for another: a program has its own window and is never a website, a local server or a page in the browser. An app with no device named is for the device they are on: {device}. Several can be made from one folder.
- In all three, one step with access "all" writes it as a folder of HTML, CSS and JavaScript, tries it with try_app, and makes the result with that tool. Say the tool in its task. If a Windows program needs real information about the PC or its files, say in the task to use pc_access.
- Each task must make sense on its own. Never drop something the user asked for, never add features they did not ask for, and never invent limits or rules that would get in a normal user's way.
- Apps should look finished and be pleasant to use. Say in the task what makes this one good, in one sentence."""


class Step(BaseModel):
    title: str = Field(min_length=1)
    role: str
    model: str = ""
    effort: Literal["low", "medium", "high"] | None = None
    task: str = Field(min_length=1)
    together: bool = False


class Plan(BaseModel):
    kind: Literal["answer", "team", "computer"]
    summary: str = ""
    steps: list[Step] = Field(min_length=1, max_length=8)
    reviewer: str = ""


def tier(name: str) -> int:
    """3 strong, 2 middle, 1 light. Only a rough guide from the name; the planner sees the names too."""
    return 1 if LIGHT.search(name) else 3 if STRONG.search(name) else 2


def verdict(text: str) -> str | None:
    found = VERDICT.findall(text)
    return found[-1].upper() if found else None


def provider(ref: str) -> str:
    return ref.split("/", 1)[0]


class Auto:
    def __init__(self, app: App):
        self.app = app
        self.found: list[dict[str, Any]] = []
        self.when = 0.0
        self.resting: dict[str, float] = {}
        self.no_quota: dict[str, list[float]] = {}  # per provider: from which strength on, and until when

    # which models there are ------------------------------------------------
    def learn(self, providers: list[dict[str, Any]]) -> None:
        """Keeps a short list per provider: the first models of each strength."""
        out: list[dict[str, Any]] = []
        for p in providers:
            if p["id"] == "demo" or not p["ready"]:
                continue
            seen: dict[int, int] = {}
            for m in p["models"]:
                name = f"{m['ref'].split('/', 1)[1]} {m['name']}"
                t = tier(name)
                if not m.get("auto", True) or SKIP.search(name) or seen.get(t, 0) >= 2:
                    continue
                seen[t] = seen.get(t, 0) + 1
                out.append({"ref": m["ref"], "name": m["name"], "provider": p["id"], "tier": t, "local": p["kind"] == "local",
                            "vision": m["vision"], "computer": p["computer"], "commands": p["computer"]})
        self.found, self.when = out, time.monotonic()

    async def lost(self, ref: str, e: Exception) -> None:
        """Remembers a model that cannot be used, so nobody runs into it twice."""
        a = self.app.registry.all.get(provider(ref))
        if not isinstance(e, ProviderError) or not a or a.kind == "local":
            return
        if e.gone:
            self.app.registry.gone[ref] = time.time()
            self.found = [m for m in self.found if m["ref"] != ref]
            await self.app.db.set_setting("gone_models", self.app.registry.gone)
            self.app.bus.emit("providers.changed")
        elif e.whole and not e.rest:  # the sign-in ended
            self.forget()
            self.app.bus.emit("providers.changed")
        elif e.rest:
            self.resting[ref] = until = time.time() + e.rest
            if e.whole:
                self.no_quota[a.id] = [1, until]
                await self.app.db.set_setting("no_quota", self.no_quota)
                return
            if e.quota:
                strength = next((m["tier"] for m in self.found if m["ref"] == ref), tier(ref.split("/", 1)[1]))
                before, end = self.no_quota.get(a.id, (3, 0))
                self.no_quota[a.id] = [min(strength, before) if end > time.time() else strength, until]
                await self.app.db.set_setting("no_quota", self.no_quota)

    def rests(self, m: dict[str, Any]) -> bool:
        strength, until = self.no_quota.get(m["provider"], (0, 0))
        return self.resting.get(m["ref"], 0) > time.time() or (until > time.time() and m["tier"] >= strength)

    async def renew(self, pid: str) -> None:
        """A new key can open models the old one could not use."""
        self.app.registry.gone = {k: v for k, v in self.app.registry.gone.items() if provider(k) != pid}
        self.resting = {k: v for k, v in self.resting.items() if provider(k) != pid}
        self.no_quota.pop(pid, None)
        await self.app.db.set_setting("gone_models", self.app.registry.gone)
        await self.app.db.set_setting("no_quota", self.no_quota)
        self.forget()

    def forget(self) -> None:
        self.when = 0.0

    async def models(self) -> list[dict[str, Any]]:
        if not self.when or time.monotonic() - self.when > (600 if self.found else 10):  # someone without an AI is just about to connect one
            self.learn(await self.app.registry.describe())
        return [m for m in self.found if (a := self.app.registry.all.get(m["provider"])) and self.app.registry.allowed(a)]

    async def pick(self, want: int = 3, *, commands: bool = False, computer: bool = False, vision: bool = False,
                   avoid: set[str] = frozenset(), never: set[str] = frozenset(), like: str = "") -> str:
        """The best fit. `avoid` holds providers to use only when nothing else is there, `never` holds models that just failed.
        `like` is the model that was wanted: Google's are also there through Antigravity, with a quota of their own."""
        twin = like.replace("gemini/", "antigravity/", 1) if like.startswith("gemini/") and not vision else ""  # it gets no pictures
        options = [m for m in await self.models() if m["ref"] not in never and (m["computer"] or not computer)]
        if not options:
            return ""
        return min(options, key=lambda m: (self.rests(m), commands and not m["commands"], vision and not m["vision"], m["ref"] != twin, m["provider"] in avoid,
                                           m["local"], abs(m["tier"] - want), -m["tier"]))["ref"]

    def pinned(self, run: Run, role: dict[str, Any]) -> str:
        """What the user chose: for this chat, for this role, or as the default. Empty when it is up to OmniHub."""
        chat, own = run.config.get("model"), role.get("model")
        if run.kind == "overlay":  # Omni Agent has its own choice, because not every AI can use a screen
            own = self.app.settings["agent"]["model"]
            return own if own != "auto" else chat if chat and chat != "auto" else ""
        for ref in (run.config.get("team", {}).get(role["id"]), *((own, chat) if run.kind == "pipeline" else (chat, own)),
                    self.app.settings["general"]["default_model"]):
            if ref and ref != "auto" and not (ref.startswith("demo/") and ref != chat and self.found):  # real AIs replace the demo
                return ref
        return ""

    async def model_for(self, run: Run, role: dict[str, Any], suggested: str = "", *, computer: bool = False, vision: bool = False,
                        avoid: set[str] = frozenset()) -> str:
        if ref := self.pinned(run, role):
            return ref
        commands = role.get("tools") in ("all", "exec") and run.config.get("permission") != "bypass"
        known = {m["ref"]: m for m in await self.models()}
        if (m := known.get(suggested)) and not self.rests(m) and (m["computer"] or not computer) and (m["commands"] or not commands):
            return suggested
        quick = run.kind == "overlay" and self.app.settings["agent"]["speed"] == "fast"
        # Measured in a game: Claude's strongest model starts moving as soon as its lighter ones, and needs fewer looks.
        if quick and (await self.pick(3, computer=True, avoid=avoid)).startswith(("claude-code/", "anthropic/")):
            quick = False
        ref = await self.pick(2 if quick else 3 if role.get("tools") == "all" or computer else 2, commands=commands, computer=computer, vision=vision, avoid=avoid,
                              like=suggested if role.get("tools") != "all" else "")  # building needs OmniHub's own tools
        if not ref:
            raise ProviderError("No AI is connected that can do this. Open Settings, then Models, to connect one.")
        return ref

    # planning --------------------------------------------------------------
    async def plan(self, run: Run, text: str, history: list[dict[str, Any]], images: bool) -> dict[str, Any]:
        models, roles = await self.models(), self.app.settings["roles"]
        plan = None
        lead = roles[0]
        fixed = self.pinned(run, {"id": ""})
        tries = [fixed] if fixed else [r for r in dict.fromkeys([await self.pick(1), await self.pick(2, avoid={provider(await self.pick(1))})]) if r]
        if not tries:
            raise ProviderError("No AI is connected yet. Open Settings, then Models, to connect one.")
        listing = "\n".join(f"- {r['id']}: {r['name']}. Access: {r['tools']}. {r.get('prompt', '')[:160]}" for r in roles)
        ais = "\n".join(f"- {m['ref']}: {m['name']}, {('light', 'middle', 'strong')[m['tier'] - 1]}"
                        + ("" if m["commands"] else ", cannot run commands or use the screen") + (", runs on this PC" if m["local"] else "")
                        for m in [m for m in models if not self.rests(m)] or models) or f"- {fixed}"
        try:
            files = ", ".join(sorted(p.name + ("/" if p.is_dir() else "") for p in run.workspace.iterdir())[:40]) or "empty"
        except OSError:
            files = "empty"
        ask = (f"Roles:\n{listing}\n\nModels:\n{ais}\n\nWorkspace folder: {files}\n\n{flatten(history)[-9000:]}"
               + ("\n\n(The user attached an image.)" if images else "") + "\n\nPlan the user's last message. JSON only.")
        for ref in tries:
            try:
                plan = self.read(await self._ask(run, ref, ask))
                break
            except (ProviderError, ValueError, TimeoutError) as e:
                await self.lost(ref, e)
                self.app.log.warning("planner %s: %s", ref, e)
        return await self.check(run, plan or self.simple(text, lead), text, images)

    async def compose(self, text: str) -> dict[str, Any]:
        """Writes a workflow from a description in the user's own words."""
        models, roles = await self.models(), self.app.settings["roles"]
        fixed = self.app.settings["general"]["default_model"]
        if fixed.startswith("demo/") and models:  # real AIs replace the demo
            fixed = ""
        tries = [fixed] if fixed else [r for r in dict.fromkeys([await self.pick(2), await self.pick(3)]) if r]
        if not tries:
            raise ProviderError("No AI is connected yet. Open Settings, then Models, to connect one.")
        ask = ("Roles:\n" + "\n".join(f"- {r['id']}: {r['name']}. Access: {r['tools']}. {r.get('prompt', '')[:160]}" for r in roles)
               + "\n\nModels:\n" + "\n".join(f"- {m['ref']}: {m['name']}" for m in [m for m in models if not self.rests(m)] or models) + f"\n\nThe user's description:\n{text}\n\nJSON only.")
        for ref in tries:
            try:
                return workflows.read((await self._once(ref, workflows.COMPOSER, ask)).text, roles, {m["ref"] for m in models})
            except (ProviderError, ValueError, TimeoutError) as e:
                await self.lost(ref, e)
                self.app.log.warning("workflow by %s: %s", ref, e)
        raise ProviderError("That did not turn into a workflow. Describe the steps in a bit more detail, or add them yourself.")

    async def _ask(self, run: Run, ref: str, ask: str) -> str:
        run.check_budget()
        system = PLANNER.replace("{device}", run.config.get("device") or ("a Windows PC" if os.name == "nt" else "this computer"))
        done = await self._once(ref, system, ask, run.cost_left())
        await run.spend(done.usage.counted, self.app.registry.cost(ref, done.usage) or 0)
        return done.text

    async def once(self, ref: str, system: str, ask: str, images: list[dict[str, Any]] = [], max_cost: float | None = None) -> Completion:
        """One quick question with one answer, beside whatever else is going on."""
        return await self._once(ref, system, ask, max_cost, images)

    async def _once(self, ref: str, system: str, ask: str, max_cost: float | None = None, images: list[dict[str, Any]] = []) -> Completion:
        adapter, model = self.app.registry.resolve(ref)
        done: Completion | None = None
        with tempfile.TemporaryDirectory(prefix="omnihub-plan-", ignore_cleanup_errors=True) as tmp:  # a planner has no business in the workspace
            req = Request(model=model, system=system, messages=[{"role": "user", "parts": [*images, {"type": "text", "text": ask}], "raw": None}],
                          effort="low", max_tokens=6000, cwd=tmp, permission="ask", timeout=60, max_cost=max_cost)
            stream = adapter.stream(req)
            try:
                async with asyncio.timeout(60):
                    async for ev in stream:
                        if isinstance(ev, Completion):
                            done = ev
            finally:
                await stream.aclose()
        if done is None:
            raise ProviderError("The planner gave no answer.")
        return done

    @staticmethod
    def read(text: str) -> Plan:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end < start:
            raise ValueError("no JSON in the plan")
        try:
            return Plan(**json.loads(text[start:end + 1]))
        except (TypeError, ValidationError) as e:
            raise ValueError(str(e)) from None

    @staticmethod
    def simple(text: str, lead: dict[str, Any]) -> Plan:
        """Used when no model gave a usable plan."""
        if BUILD.search(text) and len(text.split()) > 3:
            return Plan(kind="team", steps=[Step(title="Build it", role=lead["id"], task="Do what the user asked, completely.")])
        return Plan(kind="answer", steps=[Step(title="Answer", role=lead["id"], task="Answer the user.")])

    async def check(self, run: Run, plan: Plan, text: str, images: bool) -> dict[str, Any]:
        roles = {r["id"]: r for r in self.app.settings["roles"]}
        first = next(iter(roles))
        builders = {i for i, r in roles.items() if r["tools"] == "all"}
        if plan.kind == "answer" and builders and roles.get(plan.steps[0].role, {"tools": "none"})["tools"] in ("none", "read") and BUILD.search(text) and not ASKING.search(text) and not text.strip().endswith("?"):
            lead = next((i for i in roles if i in builders))  # somebody who can only write would just say that it is being done
            plan.kind = "team"
            plan.steps[0] = plan.steps[0].model_copy(update={"role": lead, "model": "", "task": "Do what the user asked, completely. " + plan.steps[0].task})
        steps, used = [], set()
        for n, s in enumerate(plan.steps if plan.kind == "team" else plan.steps[:1]):
            role = roles.get(s.role) or roles[first]
            model = await self.model_for(run, role, s.model, computer=plan.kind == "computer", vision=images and n == 0, avoid=used)
            used.add(provider(model))
            steps.append({**s.model_dump(), "role": role["id"], "model": model})
        out = {"kind": plan.kind, "summary": plan.summary.strip(), "steps": steps}
        if plan.kind != "team":
            return out
        stages: list[dict[str, Any]] = []
        values: dict[str, str] = {}
        for n, s in enumerate(steps, 1):
            key = f"step{n}"
            values |= {f"task_{key}": s["task"], f"name_{key}": s["title"]}
            agent = {"role": s["role"], "model": s["model"], "effort": s["effort"], "output": key}
            last = stages[-1] if stages else None
            # Two teammates never change files at the same time.
            alone = s["role"] in builders and last and any(a["role"] in builders for a in last["agents"])
            if s["together"] and last and not alone:
                last["agents"].append(agent)
            else:
                stages.append({"id": key, "title": s["title"], "agents": [agent]})
        earlier: list[str] = []
        for st in stages:
            done = "\n\n".join(f"What the team did in \"{{name_{k}}}\":\n{{{k}}}" for k in earlier)
            for a in st["agents"]:
                a["prompt"] = ("{context}The user asked for:\n{request}\n\n" + (done + "\n\n" if done else "")
                               + f"Your part now:\n{{task_{a['output']}}}\n\nDo only your part, and do it completely. Do not ask questions; "
                               "choose the most sensible option and say which one you chose. Finish with a short report the next teammate can work from.")
            earlier += [a["output"] for a in st["agents"]]
        report = "\n\n".join(f"{{name_{k}}}:\n{{{k}}}" for k in earlier)
        built = next((s for s in reversed(steps) if s["role"] in builders), None)
        tester = next((r for r in roles.values() if r["tools"] == "exec"), None) or next((r for i, r in roles.items() if built and i != built["role"] and r["tools"] == "read"), None)
        if built and tester:
            model = await self.model_for(run, tester, plan.reviewer, avoid={provider(built["model"])})
            stages.append({"id": "review", "title": "Test it", "gate": {"fix": "fix", "rounds": FIX_ROUNDS},
                           "agents": [{"role": tester["id"], "model": model, "output": "review"}],
                           "prompt": "{context}The user asked for:\n{request}\n\n" + report + "\n\nLatest fixes:\n{fixes}\n\n"
                                     "Check the finished work in the workspace against what the user asked for. Read the files, and run it or its tests "
                                     "where you can. List only real problems, each with how to see it. Say what you could not check. End with one line: "
                                     "VERDICT: FIX if something is missing, broken, or would bother a normal user, otherwise VERDICT: PASS"})
            stages.append({"id": "fix", "title": "Fix problems", "only_on_changes": True, "next": "review",
                           "agents": [{"role": built["role"], "model": built["model"], "output": "fixes"}],
                           "prompt": "{context}The user asked for:\n{request}\n\n" + report + "\n\nTesting found problems:\n{review}\n\n"
                                     "Fix them in the workspace, check that each fix works, and finish with a short report."})
        writer = next((r for r in roles.values() if r["tools"] == "none"), roles[first])
        stages.append({"id": "deliver", "title": "Reply", "agents": [{"role": writer["id"], "output": "summary", "effort": "low",
                                                                       "model": await self.model_for(run, writer, "")}],
                       "prompt": "{context}The user asked for:\n{request}\n\n" + report + "\n\nFixes:\n{fixes}\n\nLast test report:\n{review}\n\n"
                                 "Write the reply the user sees. Start with the result, then how to open or use it, with file names. If the last test report "
                                 "still lists problems, or something was not checked, say so plainly. Claim only what the reports show. Keep it short."})
        return out | {"pipeline": {"id": "auto", "name": "Planned for this request", "stages": stages}, "vars": values}
