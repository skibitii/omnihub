"""What OmniHub remembers: lasting facts, and everything that was said before. All of it stays on this computer."""
from __future__ import annotations

import asyncio
import math
import re
import time
from datetime import datetime
from typing import Any

from .db import new_id
from .voice import words

ALWAYS, FITTING, ROOM = 30, 25, 14_000   # the newest memories, the ones that fit the request, and letters for both
COMMON = set("a an and are as at be but by can could did do does for from had has have he her him his how i if in is it its me my no not of on or our she so some that the their them then there they this "
             "to up us was we were what when where which who why will with would you your please just like get go okay ok hey tell know remember about said say".split())
SECRET = re.compile(r"(?i)\b(pass ?words?(?! *manager)|pass ?codes?|passphrase|pin(?: code| number)?|cvv|cvc|security code|api[ _-]?keys?|secret key|recovery (?:code|phrase)|seed phrase|social security(?: number)?|ssn|iban)\b\W{0,3}(?:\w+\W+){0,3}?(?:is|are|=|:)\s*\S|\b(?:\d[ -]?){13,19}\b|\b\d{3}-\d{2}-\d{4}\b|\bsk-[\w-]{16,}")


def stem(w: str) -> str:
    for end in ("ingly", "edly", "ings", "ing", "ies", "ed", "es", "ly", "s"):
        if w.endswith(end) and len(w) - len(end) >= 3:
            w = w[:-len(end)] + ("y" if end == "ies" else "")
            break
    return w[:-1] if len(w) > 4 and w[-1] == w[-2] else w.rstrip("e") if len(w) > 4 else w


def terms(text: str) -> list[str]:
    return [stem(w) for w in words(text) if w not in COMMON]


def rank(query: str, texts: list[str]) -> list[float]:
    """How well every text fits the words that were asked for. Rare words count more, and long texts have no advantage (BM25)."""
    want = set(terms(query))
    if not want or not texts:
        return [0.0] * len(texts)
    rows = [terms(t) for t in texts]
    average = sum(map(len, rows)) / len(rows) or 1
    seen = {w: sum(any(x == w or (len(w) > 4 and x.startswith(w)) for x in set(r)) for r in rows) for w in want}
    out = []
    for r in rows:
        score = 0.0
        for w in want:
            n = sum(x == w or (len(w) > 4 and x.startswith(w)) for x in r)
            if n:
                score += math.log(1 + (len(rows) - seen[w] + 0.5) / (seen[w] + 0.5)) * n * 2.2 / (n + 1.2 * (0.25 + 0.75 * len(r) / average))
        out.append(score)
    return out


def when(t: float) -> str:
    d, today = datetime.fromtimestamp(t), datetime.now().date()
    days = (today - d.date()).days
    return f"{d:%H:%M} today" if not days else f"yesterday {d:%H:%M}" if days == 1 else f"{d:%A} {d:%H:%M}" if days < 7 else f"{d.day} {d:%B %Y}"


def short(text: str, n: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + " …"


class Memory:
    def __init__(self, app: Any):
        self.app = app

    async def _all(self) -> list[dict[str, Any]]:
        return await self.app.db.all("SELECT * FROM memories WHERE pinned=1 ORDER BY updated DESC")

    async def save(self, title: str, content: str, source: str = "user") -> str:
        """A new fact, or a better version of one it already has, so that it never holds two that disagree."""
        title, content = " ".join(title.split())[:120], content.strip()[:4000]
        if not content:
            raise ValueError("There is nothing to remember.")
        if source != "user" and SECRET.search(f"{title}: {content}"):
            raise ValueError("This looks like a password, a card number or another secret. Those are not kept in memory. Tell the user to use a password manager for it.")
        same = None
        t, c = set(terms(title)), set(terms(content))
        for m in await self._all():
            t1, c1 = set(terms(m["title"])), set(terms(m["content"]))
            if (t and t == t1) or (c and c1 and len(c & c1) / len(c | c1) >= 0.7):
                same = m
                break
        now = time.time()
        if same:
            await self.app.db.update("memories", same["id"], title=title, content=content, updated=now)
        else:
            await self.app.db.insert("memories", id=new_id("mem"), title=title, content=content, pinned=1, source=source, created=now, updated=now)
        await self.app.push("memories")
        return "updated" if same else "new"

    async def forget(self, what: str) -> str:
        """Removes the one memory that is clearly meant."""
        rows = await self.app.db.all("SELECT * FROM memories")
        exact = [m for m in rows if words(m["title"]) == words(what)]
        scores = rank(what, [f"{m['title']} {m['title']} {m['content']}" for m in rows])
        order = sorted(range(len(rows)), key=lambda i: -scores[i])
        if exact:
            hit = exact[0]
        elif order and scores[order[0]] > 0 and (len(order) < 2 or scores[order[0]] > 1.25 * scores[order[1]]):
            hit = rows[order[0]]
        else:
            return ""
        await self.app.db.delete("memories", hit["id"])
        await self.app.push("memories")
        return hit["title"]

    async def core(self, text: str = "") -> str:
        """The part of its memory that comes along with a request: the newest facts, and older ones that fit."""
        rows = await self._all()
        if len(rows) > ALWAYS:
            old = rows[ALWAYS:]
            scores = rank(text, [f"{m['title']} {m['content']}" for m in old])
            best = sorted((i for i in range(len(old)) if scores[i] > 0), key=lambda i: -scores[i])[:FITTING]
            rows = rows[:ALWAYS] + [old[i] for i in best]
        out, used = [], 0
        for m in rows:
            line = f"- {m['title']}: {m['content']}" if words(m["title"]) != words(m["content"])[:len(words(m["title"]))] else f"- {m['content']}"
            used += len(line)
            if used > ROOM:
                break
            out.append(line)
        return "Things to remember:\n" + "\n".join(out) if out else ""

    async def talks(self, thread_id: str) -> str:
        """The end of the talks before this one, so that a new talk does not start from nothing."""
        rows = await self.app.db.all(
            "SELECT m.content, m.kind, m.created FROM messages m JOIN threads t ON t.id=m.thread_id WHERE t.id<>? AND json_extract(t.config,'$.mode')='overlay' "
            "AND m.kind IN ('user','assistant') AND m.status<>'replaced' AND m.content<>'' AND m.created>? ORDER BY m.created DESC, m.rowid DESC LIMIT 24", thread_id, time.time() - 14 * 86400)
        lines, used = [], 0
        for m in rows:
            line = f"- {when(m['created'])}, {'they' if m['kind'] == 'user' else 'you'}: {short(m['content'], 260)}"
            used += len(line)
            if used > 4000:
                break
            lines.append(line)
        return "Your latest talks with them before this one, oldest first. Use recall for anything older or more exact:\n" + "\n".join(reversed(lines)) if lines else ""

    async def search(self, query: str, days: float | None = None, limit: int = 12) -> list[str]:
        since = time.time() - days * 86400 if days else 0
        facts = await self.app.db.all("SELECT title, content, updated FROM memories WHERE updated>?", since)
        said = await self.app.db.all(
            "SELECT m.content, m.kind, m.role_name, m.created, t.title FROM messages m JOIN threads t ON t.id=m.thread_id WHERE m.kind IN ('user','assistant') "
            "AND m.status<>'replaced' AND m.content<>'' AND m.created>? ORDER BY m.created DESC LIMIT 12000", since)
        texts = [f"{m['title']} {m['content']}" for m in facts] + [m["content"][:4000] for m in said]
        scores = await asyncio.to_thread(rank, query, texts)
        if not terms(query):  # "what did we do yesterday": simply the latest
            scores = [0.0] * len(facts) + [1.0 - i / (len(said) + 1) for i in range(len(said))]
        out = []
        for i in sorted((i for i in range(len(texts)) if scores[i] > 0), key=lambda i: -scores[i])[:limit]:
            if i < len(facts):
                out.append(f"- Remembered: {facts[i]['title']}: {short(facts[i]['content'], 500)}")
            else:
                m = said[i - len(facts)]
                out.append(f"- {when(m['created'])}, in \"{short(m['title'], 40)}\", {'the user' if m['kind'] == 'user' else m['role_name'] or 'an agent'}: {self._around(query, m['content'])}")
        return out

    @staticmethod
    def _around(query: str, text: str, n: int = 420) -> str:
        """The part of a long message that was asked about."""
        text = " ".join(text.split())
        if len(text) <= n:
            return text
        want = set(terms(query))
        at = next((m.start() for m in re.finditer(r"\w+", text) if stem("".join(words(m.group()))) in want), 0)
        start = max(0, at - n // 3)
        return ("… " if start else "") + short(text[start:], n)
