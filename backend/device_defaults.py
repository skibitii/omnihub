"""Writes frontend/src/device/defaults.json: roles, prompts, limits and tool descriptions the Android app shares with this engine."""
import json
import re
from pathlib import Path

from omnihub import auto, defaults, makeapp, memory, plugins, quick, uia, voice, web, workflows
from omnihub.tools import FILE_TOOLS, LASTING

SKIP = {"run_command"}
tools = [{"name": t.name, "description": t.description, "schema": t.schema, "risk": "write" if t.name == "build_windows_app" else t.risk, "title": t.title} for t in FILE_TOOLS if t.name not in SKIP]
settings = json.loads(json.dumps(defaults.SETTINGS))
out = {"settings": settings, "planner": auto.PLANNER, "composer": workflows.COMPOSER, "say": workflows.SAY, "rounds": workflows.ROUNDS, "watch": makeapp.WATCH.replace("/*SEND*/", "r=>{window.__report=r}"), "sizes": makeapp.SIZES, "tools": tools,
       "strong": auto.STRONG.pattern, "light": auto.LIGHT.pattern, "skip": auto.SKIP.pattern, "build": auto.BUILD.pattern, "asking": auto.ASKING.pattern.removeprefix("(?i)"),
       # for Omni Agent
       "plugins": {"groups": plugins.GROUPS, "list": plugins.CATALOG, "lasting": sorted(LASTING)}, "talk": defaults.TALK, "efforts": {k: v["effort"] for k, v in defaults.SPEEDS.items()},
       "final": re.sub(r"^\(\?ix\)|\s+", "", uia.FINAL.pattern), **{k: getattr(uia, k.upper()).pattern.removeprefix("(?i)") for k in ("harmless", "costs", "sends")},
       "unfinished": sorted(voice.OPEN_END), "whole": sorted(voice.WHOLE), "side": sorted(voice.SIDE), "wall": web.WALL.pattern.removeprefix("(?i)"),
       "secret": memory.SECRET.pattern.removeprefix("(?i)"), "sites": quick.SITES, "same": quick.SAME, "verbs": quick.VERBS, "before": quick.BEFORE.pattern, "after": quick.AFTER.pattern}
target = Path(__file__).parent.parent / "frontend/src/device/defaults.json"
target.write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8", newline="\n")
print(target, target.stat().st_size)
