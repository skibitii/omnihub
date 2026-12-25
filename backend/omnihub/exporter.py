"""Export to plain files and import again. Keys are never part of an export."""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .defaults import SETTINGS
from .tools import SKIP_DIRS

if TYPE_CHECKING:
    from .core import App

FORMAT = 1
MESSAGE = ("id", "thread_id", "run_id", "kind", "role_id", "role_name", "model", "content", "parts", "usage", "status", "created")


def safe(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", name).strip(" .")[:60] or "untitled"


def markdown(t: dict[str, Any], messages: list[dict[str, Any]]) -> str:
    out = [f"# {t['title']}"]
    for m in messages:
        if m["kind"] in ("user", "assistant") and m["content"]:
            out.append(f"## {'You' if m['kind'] == 'user' else m['role_name']}\n\n{m['content']}")
        elif m["kind"] == "checkin" and (d := m["parts"][0].get("decision")):
            out.append(f"## Your check-in\n\n{d} {m['parts'][0].get('feedback') or ''}".rstrip())
    return "\n\n".join(out) + "\n"


def dump(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")


async def export(app: App, target: str, files: bool) -> Path:
    base = Path(target).expanduser() if target.strip() else app.config.exports
    if target.strip() and not base.is_dir():
        raise ValueError("That folder does not exist.")
    out = base / f"OmniHub export {time.strftime('%Y-%m-%d %H%M%S')}"
    (out / "chats").mkdir(parents=True)
    for t in await app.db.all("SELECT * FROM threads"):
        msgs = await app.db.all("SELECT * FROM messages WHERE thread_id=? ORDER BY created, rowid", t["id"])
        arts = await app.db.all("SELECT * FROM artifacts WHERE thread_id=? ORDER BY created", t["id"])
        name = f"{safe(t['title'])} {t['id'][-6:]}"
        dump(out / "chats" / f"{name}.json", {"thread": t, "messages": msgs, "artifacts": arts})
        (out / "chats" / f"{name}.md").write_text(markdown(t, msgs), "utf-8")
        if arts:
            folder = out / "artifacts" / name
            folder.mkdir(parents=True)
            for i, a in enumerate(arts, 1):
                (folder / f"{i:02} {safe(a['name'])}.md").write_text(a["content"], "utf-8")
    dump(out / "memories.json", await app.db.all("SELECT * FROM memories"))
    dump(out / "settings.json", app.settings)
    spaces = await app.db.all("SELECT * FROM workspaces")
    dump(out / "workspaces.json", spaces)
    if files:
        import asyncio
        for w in spaces:
            if Path(w["path"]).is_dir() and not out.is_relative_to(w["path"]):
                await asyncio.to_thread(shutil.copytree, w["path"], out / "workspaces" / f"{safe(w['name'])} {w['id'][-4:]}",
                                        ignore=shutil.ignore_patterns(*SKIP_DIRS), ignore_dangling_symlinks=True)
    dump(out / "omnihub.json", {"format": FORMAT, "exported": time.time()})
    return out


async def import_(app: App, source: str, settings: bool) -> dict[str, int]:
    src = Path(source).expanduser()
    if not (src / "omnihub.json").is_file():
        raise ValueError("This folder is not an OmniHub export.")
    if json.loads((src / "omnihub.json").read_text("utf-8")).get("format") != FORMAT:
        raise ValueError("This export was made by a different version of OmniHub.")
    n = {"chats": 0, "memories": 0}
    for f in sorted((src / "chats").glob("*.json")):
        d = json.loads(f.read_text("utf-8"))
        t = d["thread"]
        if await app.db.get("threads", t["id"]):
            continue
        if not (t["workspace_id"] and await app.db.get("workspaces", t["workspace_id"])):
            t["workspace_id"] = (await app.db.one("SELECT id FROM workspaces ORDER BY created"))["id"]
        t["config"]["permission"] = "ask" if t["config"].get("permission") == "bypass" else t["config"].get("permission", "risky")
        await app.db.insert("threads", **{k: t[k] for k in ("id", "title", "kind", "workspace_id", "config", "archived", "created", "updated")})
        for m in d["messages"]:
            await app.db.insert("messages", **{k: m[k] for k in MESSAGE})
        for a in d["artifacts"]:
            await app.db.insert("artifacts", **{k: a[k] for k in ("id", "thread_id", "run_id", "name", "kind", "content", "created")})
        app.emit_thread(t)
        n["chats"] += 1
    for m in json.loads((src / "memories.json").read_text("utf-8")):
        if not await app.db.get("memories", m["id"]):
            await app.db.insert("memories", **m)
            n["memories"] += 1
    await app.push("memories")
    if settings:
        s = {k: v for k, v in json.loads((src / "settings.json").read_text("utf-8")).items() if k in SETTINGS and k != "general"}
        for server in s.get("mcp_servers", []):  # a plugin runs programs, so an import never starts one by itself
            server["enabled"] = False
        await app.save_settings(s)
        app.push_mcp()
    return n
