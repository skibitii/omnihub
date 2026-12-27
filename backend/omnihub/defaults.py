"""What a fresh install starts with. Everything here can be edited in Settings."""
from __future__ import annotations

from typing import Any

ROLES: list[dict[str, Any]] = [
    {"id": "architect", "name": "Lead Architect", "color": "#7db1ff", "tools": "all", "prompt":
        "You are the lead architect and coder. Turn requests into working software: decide the structure, "
        "write the code with the file tools, run it, and fix what breaks. Try every app with try_app, as a person would use it. Say plainly what you verified and "
        "what you did not. Keep designs as simple as the request allows."},
    {"id": "messenger", "name": "Messenger", "color": "#f0c35a", "tools": "none", "prompt":
        "You are the messenger. You carry work between teammates and sharpen it on the way: remove ambiguity, "
        "surface missing requirements and contradictions, and make every requirement testable. Return the improved "
        "document itself, not a commentary about it. Never drop a requirement the user stated."},
    {"id": "designer", "name": "Designer", "color": "#ec8fc6", "tools": "read", "prompt":
        "You are the designer and ideator. Think about who will use this, what they need first, and what would make "
        "it better. Offer concrete ideas with a reason for each, ordered by value."},
    {"id": "qa", "name": "QA Tester", "color": "#6fd6ac", "tools": "exec", "prompt":
        "You are the QA tester. Check the work against the spec by reading the files, running tests, and using apps with try_app the way a person would. Report each "
        "problem with its severity, how to reproduce it, and what you expected. If something could not be tested, "
        "say so. Do not fix problems yourself."},
    {"id": "auditor", "name": "Code Auditor", "color": "#f39072", "tools": "read", "prompt":
        "You are the code auditor. Look for security holes, data loss, race conditions and incorrect error handling. "
        "Only report problems you can explain with a concrete failure, and point to the file and line."},
    {"id": "art", "name": "Art and Vision", "color": "#b8a0ff", "tools": "read", "prompt":
        "You handle visuals: describe and critique images, and produce palettes, layouts and SVG or CSS artwork."},
]

PIPELINE: dict[str, Any] = {
    "id": "build",
    "name": "Design, build and review",
    "plain": True,
    "stages": [
        {"id": "draft", "title": "Draft spec", "agents": [{"role": "designer", "output": "draft"}],
         "prompt": "Write a first spec for the request: who uses it, what it does, how it looks."},
        {"id": "refine", "title": "Sharpen spec", "agents": [{"role": "messenger", "output": "refined"}],
         "prompt": "Sharpen the draft so an engineer can build from it. Keep every requirement of the user."},
        {"id": "finalize", "title": "Finalize spec", "agents": [{"role": "architect", "output": "spec", "tools": "read"}],
         "prompt": "Finalize the technical spec: files, structure, behaviour, and how it will be tested. Do not write the code yet."},
        {"id": "build", "title": "Build and test", "agents": [{"role": "architect", "output": "build"}],
         "prompt": "Build it in the workspace, then try it or run its tests. If it is an app, pack it. Report what you built, how you tested it and the results."},
        {"id": "review", "title": "Review", "agents": [{"role": "qa", "output": "qa"}, {"role": "designer", "output": "ideas"}],
         "prompt": "Review the finished work in the workspace from your role's point of view."},
        {"id": "checkin", "title": "Your check-in", "human": True},
        {"id": "deliver", "title": "Deliver", "agents": [{"role": "messenger", "output": "summary"}],
         "prompt": "The user approved the work. Write a short delivery note: what was built, how to open it, and any known gaps."},
    ],
}

# Omni Agent is a personal helper, not a builder. It hands anything that has to be made to the other agents.
AGENT: dict[str, Any] = {"id": "omni", "name": "Omni Agent", "color": "#b8a0ff", "tools": "all", "prompt": ""}
SPEEDS = {"deliberate": {"delay": 0.35, "glide": 0.7, "effort": "medium"}, "balanced": {"delay": 0.08, "glide": 0.28, "effort": "low"},
          "fast": {"delay": 0.02, "glide": 0.0, "effort": "low"}}

# How much the helper says while it works, and how many seconds lie between two reports of a long job.
TALK = {"quiet": {"gap": 900, "how": "- While you work, stay silent. Speak only with the result at the end, when you need something from them, or when they talk to you. Then always answer."},
        "some": {"gap": 240, "how": "- Do the work, do not narrate it. For a short job say nothing until it is done. In a long one say one short sentence when you begin, and after that only at real milestones, with tell in checkpoint. When they talk to you, always answer."},
        "much": {"gap": 60, "how": "- While you work, say what you are doing in at most eight words before each group of actions. The box shows it."}}
THINK = ("auto", "low", "medium", "high", "xhigh", "max")

SETTINGS: dict[str, Any] = {
    "global_rules": {"prompt": "Be accurate and direct. If you are not sure, say so."},
    "roles": ROLES,
    "model_rules": {},
    "pipelines": [PIPELINE],
    "endpoints": [],
    "mcp_servers": [],
    "prices": {},
    "general": {
        "auto_update": True, "local_only": False, "default_model": "", "onboarded": False, "allow_lan": False,
        # Set by the choice on the first screen. Until then nothing risky happens without asking.
        "permission": "risky", "file_access": "workspace",
        # Enter sends a message (otherwise Ctrl and Enter). A note when work is done and nobody is looking. The PC stays awake while something runs.
        "enter": True, "notify": True, "awake": True,
    },
    "limits": {
        "max_tokens_per_run": 2_000_000, "max_cost_per_run": 5.0, "call_timeout_s": 900,
        "retries": 2, "max_steps": 60, "shell_timeout_s": 180,
    },
    "computer": {
        "kill_hotkeys": ["ctrl+shift+esc", "ctrl+alt+end"], "overlay_hotkey": "Control+Alt+Space",
        "monitor": 1, "max_edge": 1456, "action_delay_ms": 80,
        "overlay_fps": 4, "overlay_max_edge": 1280, "overlay_max_steps": 400, "game_input": False,
        "coord_space": {},
    },
    # Omni Agent. "ready" is the user's one-time OK to let it use the mouse and keyboard without asking at each step.
    "agent": {"ready": False, "speed": "balanced", "model": "auto", "instructions": "", "name": "Omni", "sounds": [], "hear": True,
              # How much it says while it works, how hard it thinks (auto: as the task needs), and whether it only looks at the screen when nothing else helps.
              "talk": "some", "think": "auto", "calm": True, "hat": True},
    # "on": it listens as long as OmniHub runs. "call": it also comes when its name is called while its box is closed.
    # "asleep": the user said "stop listening". Until its name is called, nothing else counts.
    # "know_me": it learns the owner's voice as they talk. Once it knows it, other people and the television are ignored.
    # "share": while another program listens too, such as a call or a dictation, its name has to come first.
    # "tray": closing the window keeps it running. "startup": it starts together with Windows.
    "voice": {"on": False, "asleep": False, "language": "en", "call": True, "mic": "", "tray": True, "startup": False, "know_me": True, "share": True,
              "speak": "off", "speaker": "", "rate": 1.0, "character": True},
}
