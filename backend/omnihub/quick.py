"""Plain wishes that need no AI: "open Steam", "volume 30", "ten minute timer". Done at once, also without internet.

Only what is understood completely is done here. Everything else goes to the AI, so a doubt is never a wrong guess.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote_plus

from . import tools, win
from .computer import keys_of
from .voice import words

SITES = {
    "youtube": "https://www.youtube.com", "gmail": "https://mail.google.com", "google": "https://www.google.com", "netflix": "https://www.netflix.com",
    "amazon": "https://www.amazon.com", "amazon basket": "https://www.amazon.com/gp/cart/view.html", "amazon orders": "https://www.amazon.com/gp/css/order-history",
    "facebook": "https://www.facebook.com", "instagram": "https://www.instagram.com", "twitter": "https://x.com", "reddit": "https://www.reddit.com",
    "twitch": "https://www.twitch.tv", "spotify": "https://open.spotify.com", "whatsapp": "https://web.whatsapp.com", "google maps": "https://maps.google.com",
    "maps": "https://maps.google.com", "google drive": "https://drive.google.com", "google docs": "https://docs.google.com", "google calendar": "https://calendar.google.com",
    "calendar": "https://calendar.google.com", "chatgpt": "https://chatgpt.com", "claude": "https://claude.ai", "gemini": "https://gemini.google.com",
    "github": "https://github.com", "wikipedia": "https://www.wikipedia.org", "discord": "https://discord.com/app", "ebay": "https://www.ebay.com",
    "disney plus": "https://www.disneyplus.com", "tiktok": "https://www.tiktok.com", "pinterest": "https://www.pinterest.com", "linkedin": "https://www.linkedin.com",
    "google photos": "https://photos.google.com", "youtube music": "https://music.youtube.com", "roblox website": "https://www.roblox.com",
}
SAME = {"amazon cart": "amazon basket", "amazon shopping cart": "amazon basket", "amazon shopping basket": "amazon basket", "basket on amazon": "amazon basket",
        "cart on amazon": "amazon basket", "amazon and go to my basket": "amazon basket", "amazon and open my basket": "amazon basket", "amazon and go to my cart": "amazon basket",
        "you tube": "youtube", "chat gpt": "chatgpt", "whats app": "whatsapp", "face book": "facebook", "email": "gmail", "emails": "gmail", "mail": "gmail",
        "chrome": "google chrome", "edge": "microsoft edge", "vs code": "visual studio code", "explorer": "file explorer", "files": "file explorer",
        "power point": "powerpoint", "calc": "calculator", "command prompt": "command prompt", "tick tock": "tiktok", "disney": "disney plus"}
FOLDERS = {"downloads": "shell:Downloads", "documents": "shell:Personal", "pictures": "shell:My Pictures", "photos folder": "shell:My Pictures", "music folder": "shell:My Music",
           "videos": "shell:My Video", "desktop folder": "shell:Desktop", "recycle bin": "shell:RecycleBinFolder", "trash": "shell:RecycleBinFolder", "this pc": "shell:MyComputerFolder"}
PAGES = {"settings": "", "bluetooth": "bluetooth", "wifi": "network-wifi", "wi fi": "network-wifi", "network": "network", "display": "display", "sound": "sound", "volume": "sound",
         "microphone": "privacy-microphone", "notification": "notifications", "update": "windowsupdate", "windows update": "windowsupdate", "power": "powersleep",
         "battery": "batterysaver", "mouse": "mousetouchpad", "wallpaper": "personalization-background", "storage": "storagesense", "printer": "printers", "language": "regionlanguage"}
KEYS = {"copy": "ctrl+c", "copy that": "ctrl+c", "copy this": "ctrl+c", "paste": "ctrl+v", "paste it": "ctrl+v", "paste that": "ctrl+v", "cut": "ctrl+x", "undo": "ctrl+z",
        "undo that": "ctrl+z", "redo": "ctrl+y", "select all": "ctrl+a", "select everything": "ctrl+a", "save": "ctrl+s", "save it": "ctrl+s", "save this": "ctrl+s",
        "new tab": "ctrl+t", "open a new tab": "ctrl+t", "close tab": "ctrl+w", "close the tab": "ctrl+w", "close this tab": "ctrl+w", "next tab": "ctrl+tab",
        "previous tab": "ctrl+shift+tab", "reopen tab": "ctrl+shift+t", "reopen the tab": "ctrl+shift+t", "reopen the last tab": "ctrl+shift+t", "go back": "alt+left",
        "go forward": "alt+right", "refresh": "f5", "refresh the page": "f5", "refresh this page": "f5", "reload": "f5", "reload the page": "f5", "zoom in": "ctrl+plus",
        "zoom out": "ctrl+minus", "full screen": "f11", "fullscreen": "f11", "page down": "pagedown", "page up": "pageup", "go to the top": "ctrl+home",
        "scroll to the top": "ctrl+home", "go to the bottom": "ctrl+end", "scroll to the bottom": "ctrl+end", "take a screenshot": "win+printscreen",
        "take a picture of the screen": "win+printscreen", "switch window": "alt+tab", "switch windows": "alt+tab", "show the desktop": "win+d", "show me the desktop": "win+d",
        "show desktop": "win+d", "minimise everything": "win+d", "minimize everything": "win+d", "minimise all": "win+d", "minimize all": "win+d", "open start menu": "win", "open the start menu": "win"}
SPOKEN_KEYS = {"enter": "enter", "return": "enter", "escape": "esc", "space": "space", "spacebar": "space", "tab": "tab", "delete": "delete", "backspace": "backspace", "up": "up",
               "down": "down", "left": "left", "right": "right", "control": "ctrl", "ctrl": "ctrl", "shift": "shift", "alt": "alt", "windows": "win", "home": "home", "end": "end",
               **{f"f{n}": f"f{n}" for n in range(1, 13)}, **{c: c for c in "abcdefghijklmnopqrstuvwxyz0123456789"}}
BEFORE = re.compile(r"^(hey|hi|okay|ok|so|um|uh|well|alright|please|just|now|quickly|can you|could you|would you|will you|can we|i want you to|i need you to|id like you to|i would like you to|go ahead and|and|then|also)\s+")
AFTER = re.compile(r"\s+(please|for me|right now|now|thanks|thank you|real quick|quickly|again)$")
ONES = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
UNITS = {"second": 1, "seconds": 1, "sec": 1, "secs": 1, "minute": 60, "minutes": 60, "min": 60, "mins": 60, "hour": 3600, "hours": 3600}
VERBS = ("open|launch|start|run|play|pause|stop|go|show|search|google|look|find|set|turn|close|minimi[sz]e|maximi[sz]e|switch|click|press|type|write|make|tell|read|scroll|mute|unmute|"
         "send|add|create|put|check|beat|win|sign|log|ask|remind|download|install|lock|take|skip|move|bring|give|help|do|use|copy|paste|wait|then|build|draw|watch|buy|order")
OURS = ("omnihub", "electron")
# While Omni Agent is at work, words are meant for it. Only these can not mean anything else.
ASIDE = {"remember", "sound", "volume", "timer", "timers", "skip", "clear", "clock", "takeback"}


@dataclass
class Step:
    do: str
    args: dict[str, Any] = field(default_factory=dict)
    early: bool = False  # complete as it stands, so there is no need to wait for more words


def number(w: list[str]) -> tuple[float, int] | None:
    """A spoken or written number at the start, and how many words it took."""
    if not w:
        return None
    if re.fullmatch(r"\d{1,5}", w[0]):
        n, used = float(w[0]), 1
    elif w[0] in TENS:
        n, used = float(TENS[w[0]]), 1
        if len(w) > 1 and 0 < ONES.get(w[1], 0) < 10:
            n, used = n + ONES[w[1]], 2
    elif w[0] in ONES:
        n, used = float(ONES[w[0]]), 1
    elif w[0] in ("a", "an"):
        n, used = 1.0, 1
    else:
        return None
    if w[used:used + 2] == ["hundred", "percent"] or w[used:used + 1] == ["hundred"]:
        n, used = n * 100, used + 1
    if w[used:used + 3] == ["and", "a", "half"]:
        n, used = n + 0.5, used + 3
    return n, used


def length(w: list[str]) -> tuple[float, int] | None:
    """"an hour and 20 minutes" gives 4800 seconds and 5 words."""
    if w[:3] == ["half", "an", "hour"]:
        return 1800, 3
    if w[:3] == ["half", "a", "minute"]:
        return 30, 3
    total, i = 0.0, 0
    while got := number(w[i:]):
        n, used = got
        if i + used >= len(w) or w[i + used] not in UNITS:
            break
        size = UNITS[w[i + used]]
        total, i = total + n * size, i + used + 1
        if w[i:i + 3] == ["and", "a", "half"]:
            total, i = total + size / 2, i + 3
        if w[i:i + 1] == ["and"] and number(w[i + 1:]):
            i += 1
    return (total, i) if total else None


def clean(text: str) -> str:
    s = " ".join(words(text))
    for _ in range(4):
        t = AFTER.sub("", BEFORE.sub("", s))
        if t == s:
            break
        s = t
    return s


def match_app(want: str, apps: list[dict[str, str]]) -> dict[str, str] | None:
    """An installed app, only when there is no doubt which one is meant."""
    named = {}
    for a in apps:
        named.setdefault(" ".join(words(a["Name"])), a)
    if want in named:
        return named[want]
    near = [a for n, a in named.items() if (n.startswith(want + " ") or n.endswith(" " + want)) and len(n.split()) <= len(want.split()) + 1]
    return near[0] if len(near) == 1 and len(want) > 2 else None


def clock_time(s: str, now: datetime) -> datetime | None:
    m = re.fullmatch(r"(\d{1,2})(?: (\d{2}))?(?: ?(am|pm|a m|p m))?(?: (tomorrow|today|in the morning|in the evening|tonight))?", s)
    if not m:
        return None
    h, mi, half, when = int(m[1]), int(m[2] or 0), (m[3] or "").replace(" ", ""), m[4] or ""
    if h > 23 or mi > 59 or (half and not 1 <= h <= 12):
        return None
    if half or when in ("in the morning", "in the evening", "tonight"):
        h = h % 12 + (12 if half == "pm" or when in ("in the evening", "tonight") else 0)
    t = now.replace(hour=h, minute=mi, second=0, microsecond=0)
    if when == "tomorrow":
        return t + timedelta(days=1)
    if not half and not when and h <= 12:  # "wake me at 7": the next time a clock on the wall shows it
        while t <= now:
            t += timedelta(hours=12)
        return t
    return t if t > now else t + timedelta(days=1)


class Quick:
    def __init__(self, app: Any):
        self.app = app
        self.did: deque[tuple[float, str]] = deque(maxlen=8)
        self._warming = False
        self.gave = (0.0, "")  # the last work that went to the team, and when
        self._log: deque[tuple[float, str]] = deque(maxlen=15)

    # understanding -------------------------------------------------------
    def apps(self) -> list[dict[str, str]]:
        """What is installed, as far as it is known already. Asking Windows takes a second, so that happens on the side."""
        at, found = tools._apps
        if time.time() - at > 600 and not self._warming and os.name == "nt":
            self._warming = True

            async def warm() -> None:
                try:
                    await asyncio.to_thread(tools.start_apps)
                except Exception:
                    self.app.log.warning("The list of apps could not be read.")
                finally:
                    self._warming = False
            self.app.job(warm())
        return found

    def target(self, what: str) -> Step | None:
        """Something that can be opened."""
        w = re.sub(r"^(up |the |my |a |an )+", "", what)
        w = re.sub(r" (app|application|program|website|site|page|web page|homepage)$", "", w)
        w = SAME.get(w, w)
        if r := self.app.routines.named(w):
            return Step("routine", {"id": r["id"], "name": r["name"]}, True)
        if w in FOLDERS or (w.removesuffix(" folder") in FOLDERS):
            return Step("folder", {"path": FOLDERS.get(w) or FOLDERS[w.removesuffix(" folder")], "name": w}, True)
        page = w.removesuffix(" settings") if w.endswith(" settings") else w if w == "settings" else None
        if page in PAGES:
            return Step("page", {"path": f"ms-settings:{PAGES[page]}", "name": w}, True)
        if app := match_app(w, self.apps()):
            return Step("app", {"id": app["AppID"], "name": app["Name"]}, True)
        if w in SITES:
            return Step("site", {"url": SITES[w], "name": w}, True)
        return None

    def _one(self, text: str) -> Step | None:
        """One wish, understood completely or not at all."""
        if m := re.match(r"(?is)^\W*(?:(?:please|can you|could you|now|then|and),?\s+)*type(?: in| out)?:?\s+(\S.*)$", text):
            say = m[1].strip()
            if re.match(r"(?i)(a|an|the|up|me|my|something|in|into|that|this|it|your|out)\b", say):
                return None  # "type an email to Bob" asks for more than typing
            return Step("type", {"text": say[:-1] if say.endswith(".") and not re.search(r"[.!?]\s", say) else say})
        if (m := re.match(r"(?is)^\W*(?:(?:please|hey|ok|okay|and|also|can you|could you),?\s+)*(?:remember|keep in mind|don['\u2019]?t forget|make a note)(?: for me)?(?:,?\s+that|:)\s+(\S.{5,})$", text)) and not re.match(r"(?i)(sound|noise|was|is)\b", m[1]):
            return Step("remember", {"text": m[1].strip()})
        s = clean(text)
        if not s or len(s) > 160:
            return None
        if s in KEYS:
            return Step("keys", {"keys": KEYS[s], "name": s}, True)
        if r := self.app.routines.named(re.sub(r"^(do|run|start|play|time for|its) (the |my )?", "", s).removesuffix(" routine")) or self.app.routines.named(s):
            return Step("routine", {"id": r["id"], "name": r["name"]}, True)
        if time.time() - self.gave[0] < 300 and any(r.thread_id == self.gave[1] for r in self.app.runs.active.values()) and \
                re.fullmatch(r"(oh |no |actually |wait )*(never ?mind|(cancel|ignore|forget|scrap|stop) (that|it|this|the team|(all|everything) (of )?(that|this|(what )?i (just )?said)|what i (just )?said|(my )?last (one|request)))( please)?", s):
            return Step("takeback", {"id": self.gave[1]}, True)
        if s in ("thanks", "thank you", "thank you so much", "thanks a lot", "cool thanks", "great thanks"):
            return Step("say", {"text": "Any time."}, True)
        if s in ("what time is it", "whats the time", "what is the time", "tell me the time"):
            return Step("clock", {"what": "time"}, True)
        if s in ("what day is it", "what day is it today", "whats the date", "what is the date", "whats todays date", "what is todays date", "whats the date today"):
            return Step("clock", {"what": "date"}, True)
        if re.fullmatch(r"(clear|remove|delete|hide|erase) (it|that|the |all the |all |your )?(drawings?|arrows?|circles?|marks?|notes?|screen drawings?)", s) or s == "clear it":
            return Step("clear", early=True)
        if re.fullmatch(r"lock (the |my |this )?(computer|pc|screen|laptop)", s):
            return Step("lock", early=True)
        # sound
        if re.fullmatch(r"(mute|mute (it|that|the sound|the volume|the computer|everything)|turn (off the sound|the sound off)|silence)", s):
            return Step("volume", {"mute": True}, True)
        if re.fullmatch(r"(unmute|unmute (it|that|the sound|the volume|the computer|everything)|turn (on the sound|the sound on))", s):
            return Step("volume", {"mute": False}, True)
        if m := re.fullmatch(r"(?:set |turn |put )?(?:the )?(?:volume|sound)(?: up| down)?(?: to| at)? (.+?)(?: percent)?", s):
            got = number(m[1].split())
            if got and got[1] == len(m[1].split()) and got[0] <= 100:
                return Step("volume", {"to": int(got[0])}, True)
            if m[1] in ("max", "maximum", "full", "the max"):
                return Step("volume", {"to": 100}, True)
        if s in ("max volume", "full volume", "maximum volume"):
            return Step("volume", {"to": 100}, True)
        if m := re.fullmatch(r"(?:turn |make |put )?(?:it |the volume |the sound |volume |sound |the music )?(up|down|louder|quieter|softer|higher|lower)(?: the volume| the sound| the music)?( a lot| a bit| a little| a little bit)?", s):
            if s not in ("up", "down", "higher", "lower", "it up", "it down", "turn up", "turn down", "make up", "put up", "put down"):
                return Step("volume", {"by": (1 if m[1] in ("up", "louder", "higher") else -1) * (30 if m[2] == " a lot" else 5 if m[2] else 10)}, True)
        # teaching it a sound the computer has just played
        if step := self._sound(s, text):
            return step
        # music and video
        if re.fullmatch(r"(play|pause|resume|unpause)( it| that)?|(pause|resume|unpause|continue|play (?=the|this|my))( the| this| my)?( music| video| song| movie| track)", s):
            return Step("media", {"key": "play"}, True)
        if m := re.fullmatch(r"(next|skip|skip to the next|previous|last|go to the next|go to the previous|play the next|play the previous)(?: this| the)?( song| track)", s):
            return Step("skip", {"key": "previous" if re.search("previous|last", m[1]) else "next"}, True)
        # timers
        if step := self._timer(s):
            return step
        # windows
        if m := re.fullmatch(r"(minimi[sz]e|maximi[sz]e|close|shut|exit)(?: (.+))?", s):
            how = "minimise" if m[1].startswith("mini") else "maximise" if m[1].startswith("maxi") else "close"
            if how == "close" and (not m[2] or re.match(r"(down|off|up|out|in)\b", m[2])):
                return None
            it = re.sub(r"^(the|this|that|my) ", "", re.sub(r"\b(the|this|that|current) (window|app|program|one)$", "this", m[2] or "this")).removesuffix(" window")
            return Step("window", {"how": how, "name": "" if it in ("this", "it", "that", "window") else SAME.get(it, it)}, True) if len(it.split()) <= 4 else None
        if m := re.fullmatch(r"(?:switch|go back|change|jump) to (?:the |my )?(.+)", s):
            if len(m[1].split()) <= 4:
                return Step("window", {"how": "bring", "name": SAME.get(m[1], m[1])}, True)
        if m := re.fullmatch(r"scroll( up| down)?( a bit| a little| a little bit| a lot| more| further)?( up| down)?", s):
            up = " up" in (m[1], m[3])
            return Step("scroll", {"up": up, "amount": {" a lot": 25, " a bit": 4, " a little": 4, " a little bit": 4}.get(m[2] or "", 9)}, True)
        if m := re.fullmatch(r"(?:press|hit|push)(?: the)? (.+?)(?: key| button)?", s):
            ks = [SPOKEN_KEYS.get(k) for k in m[1].replace(" plus ", " ").split()]
            if ks and None not in ks and len(ks) <= 4:
                return Step("keys", {"keys": "+".join(ks), "name": m[1]}, True)
            return None
        # searching and opening
        if m := re.fullmatch(r"(?:search|look|look up|search up|find) (?:on )?(google|youtube|amazon|ebay|reddit|spotify|wikipedia|the web|the internet|online) for (.+)", s) or \
                re.fullmatch(r"(?:search(?: for)?|look up|find) (?P<q>.+) on (?P<w>google|youtube|amazon|ebay|reddit|spotify|wikipedia|the web|the internet)", s):
            d = m.groupdict()
            return self._search(d.get("w") or m[1], d.get("q") or m[2], text)
        if m := re.fullmatch(r"google (.+)", s):
            if not self.target(s):
                return self._search("google", m[1], text)
        if m := re.match(r"(?i)^\W*(?:please |can you |could you )?(?:open|go to|launch|visit|show me)(?: up)? (?:the website )?((?:[a-z0-9-]+(?:\.| dot ))+(?:com|org|net|io|gg|tv|co|uk|de|fr|es|it|nl|eu|ai|app|dev|me|gov|edu|us|ca|au)(?:/\S*)?)\W*$", text):
            host = re.sub(r" dot ", ".", m[1], flags=re.I).rstrip(".")
            return Step("site", {"url": f"https://{host}", "name": host}, True)
        if m := re.fullmatch(r"(?:open|opened|open up|launch|start|start up|run|pull up|bring up|show me|go to|take me to|load|load up|boot up|fire up)(?: up)? (.+)", s):
            return self.target(m[1])
        return None

    def _search(self, where: str, what: str, text: str) -> Step:
        said, want = re.findall(r"[\w'’]+", text), what.split()  # keeps names and accents as they were said
        flat = ["".join(words(w)) for w in said]
        at = next((i for i in range(len(flat)) if flat[i:i + len(want)] == want), None)
        what = what if at is None else " ".join(said[at:at + len(want)])
        q = quote_plus(what)
        base = {"youtube": "https://www.youtube.com/results?search_query=", "amazon": "https://www.amazon.com/s?k=", "ebay": "https://www.ebay.com/sch/i.html?_nkw=",
                "reddit": "https://www.reddit.com/search/?q=", "spotify": "https://open.spotify.com/search/", "wikipedia": "https://en.wikipedia.org/w/index.php?search="}
        return Step("site", {"url": base.get(where, "https://www.google.com/search?q=") + (q.replace("+", "%20") if where == "spotify" else q), "name": f"{what} on {where if where in base else 'Google'}"})

    def _sound(self, s: str, text: str) -> Step | None:
        if not self.app.settings["agent"]["hear"]:
            return None
        known = self.app.hearing.named
        if m := re.fullmatch(r"(?:forget|delete|remove) the (?:sound|noise) (?:of |called )?(.+)", s):
            return Step("sound", {"name": known(m[1]), "how": "forget"}) if known(m[1]) else None
        if m := re.fullmatch(r"(?:that|this|it) (?:was not|wasnt|was nt|isnt|is not) (?:the |a |an )?(.+)", s):
            return Step("sound", {"name": known(m[1]), "how": "wrong"}) if known(m[1]) else None
        m = re.fullmatch(r"(?:that|this|the) (?:sound|noise)(?: just now)? (?:was|is) (?:called |from |the |a |an )*(.+)", s) \
            or re.fullmatch(r"(?:remember|learn|save|call) (?:that|this|the) (?:sound|noise)(?: as| is| was)? (?:the |a |an )?(.+)", s)
        name = m[1] if m else None
        if not m and (m := re.fullmatch(r"(?:that|this|it) (?:was|is) (?:the |a |an )?(.+)", s)):
            name = known(m[1])  # "that was great" is not about a sound
        if not name or len(name.split()) > 4:
            return None
        said = re.search(re.escape(name), text, re.I)  # the way the user writes it
        return Step("sound", {"name": known(name) or (said[0] if said and said[0] != said[0].lower() else name.title()), "how": "learn"})

    def _timer(self, s: str) -> Step | None:
        if re.fullmatch(r"(cancel|stop|delete|remove|clear|turn off|end) (the |my |all |all the |all my )?(timers?|alarms?)", s):
            return Step("timers", {"cancel": True}, True)
        if re.fullmatch(r"(how (long|much time|much) (is |do i have )?(left|remaining)( on (the|my) timer)?|(how much|how long|whats) .*\btimer)", s):
            return Step("timers", early=True)
        if m := re.fullmatch(r"remind me (?:(?P<a>in .+?) to (?P<x>.+)|to (?P<y>.+?) (?P<b>in .+))", s):
            w = (m["a"] or m["b"]).split()[1:]
            if (got := length(w)) and got[1] == len(w):
                what = m["x"] or m["y"]
                return Step("timer", {"seconds": got[0], "label": what[0].upper() + what[1:]})
            return None
        if m := re.fullmatch(r"(?:set |start |make |give me |put on |add |create )?(?:me )?(?:a |an |another )?(?:timer|countdown) (?:for |of )?(.+)", s):
            w = m[1].split()
            if got := length(w):
                rest = " ".join(w[got[1]:])
                label = re.fullmatch(r"(?:for|called|named|labeled|labelled) (?:the |my |a |an )?(.+)", rest)
                if rest and not label:
                    return None
                return Step("timer", {"seconds": got[0], "label": label[1].capitalize() if label else ""})
            return None
        if m := re.fullmatch(r"(?:set |start |make |give me |put on |add |create )?(?:me )?(?:a |an |another )?(.+?) timer(?: for (?:the |my |a |an )?(.+))?", s):
            w = m[1].split()
            if w[-1:] and w[-1] in UNITS and (got := length(w if number(w) or w[0] == "half" else ["a", *w])) and got[1] >= len(w):
                return Step("timer", {"seconds": got[0], "label": (m[2] or "").capitalize()})
            return None
        if m := re.fullmatch(r"(?:set |make |add )?(?:me )?(?:an )?(?:alarm (?:for|at)|wake me(?: up)? at) (.+)", s):
            now = datetime.now()
            if at := clock_time(m[1], now):
                return Step("timer", {"seconds": (at - now).total_seconds(), "label": f"Alarm {at:%H:%M}"})
        return None

    def understand(self, text: str) -> tuple[list[Step], str]:
        """The steps that can be done now, and what is left for the AI."""
        if step := self._one(text):
            return [step], ""
        parts = re.split(rf"(?i)(?:,\s*|\s+)(?:and then|then|and)\s+(?=(?:{VERBS})\b)", text.strip(), maxsplit=3)
        steps: list[Step] = []
        for i, p in enumerate(parts):
            step = self._one(p) if len(parts) > 1 else None
            # later words can refer to the first part ("open Steam and close it"), so only a clean start is taken
            if not step or step.do in ("window", "type", "keys", "scroll") and i:
                return steps, " and then ".join(parts[i:])
            steps.append(step)
        return steps, ""

    def busy(self) -> bool:
        return any(r.kind in ("overlay", "computer") for r in self.app.runs.active.values())

    def complete(self, text: str) -> bool:
        """Asked while somebody is still talking: is this a whole wish already?"""
        if not self.app.settings["agent"]["ready"]:
            return False
        step = self._one(text)
        return bool(step and step.early and (not self.busy() or step.do in ASIDE))

    # doing ---------------------------------------------------------------
    async def run(self, text: str) -> dict[str, Any]:
        """{"done", "say", "rest"}: rest is what the AI still has to do."""
        no = {"done": False, "say": "", "rest": text}
        if not self.app.settings["agent"]["ready"] or os.name != "nt":
            return no
        steps, rest = self.understand(text)
        if not steps or (self.busy() and any(s.do not in ASIDE for s in steps)):
            return no
        said = []
        for i, s in enumerate(steps):
            try:
                said.append(await self.do(s))
            except LookupError:  # not there after all: the AI may find another way
                if not i:
                    return no
                return {"done": False, "say": " ".join(said), "rest": text}
            self.did.append((time.time(), f"{said[-1]} (they said: {text.strip()[:120]})"))
        return {"done": not rest, "say": " ".join(x for x in said if x), "rest": rest}

    def lately(self) -> str:
        """For the AI, so that "close it again" makes sense."""
        new = [x for t, x in self.did if time.time() - t < 900]
        return "OmniHub did these simple things for the user by itself in the last minutes, newest last:\n" + "\n".join(f"- {x}" for x in new) if new else ""

    def note(self, tool: str, args: dict[str, Any]) -> None:
        if tool in ("open_app", "open_url", "use_controls", "computer", "save_routine"):
            self._log.append((time.time(), f"{tool} {json.dumps(args, ensure_ascii=False)[:400]}"))

    def log(self) -> str:
        """What the AI did itself, in case it is asked to keep it as a routine or do it again."""
        new = [x for t, x in self._log if time.time() - t < 1800]
        return "Your own latest actions, newest last:\n" + "\n".join(f"- {x}" for x in new) if new else ""

    async def do(self, s: Step) -> str:
        a, desk, th = s.args, self.app.desktop, asyncio.to_thread
        if s.do == "say":
            return a["text"]
        if s.do == "takeback":
            self.gave = (0.0, "")
            for r in [r for r in self.app.runs.active.values() if r.thread_id == a["id"]]:
                await self.app.runs.stop(r.id, "The user took it back.")
            return "Okay, I stopped the team."
        if s.do == "remember":
            fact = a["text"][0].upper() + a["text"][1:]
            try:
                await self.app.memory.save(" ".join(fact.split()[:7]), f"The user said: {fact}", source="Omni")
            except ValueError:
                return "That looks like a secret, so I won't keep it. A password manager is safer."
            return "Got it, I'll remember that."
        if s.do == "clock":
            n = datetime.now()
            return f"It's {n:%H:%M}." if a["what"] == "time" else f"It's {n:%A}, {n.day} {n:%B}."
        if s.do == "app":
            await th(subprocess.Popen, ["explorer.exe", f"shell:AppsFolder\\{a['id']}"])
            return f"Opened {a['name']}."
        if s.do in ("folder", "page"):
            await th(os.startfile, a["path"])
            return f"Opened {a['name']}."
        if s.do == "site":
            if self.app.registry.local_only:
                return "Local only is on, so I can't open web pages."
            await th(os.startfile, a["url"])
            return f"Opened {a['name'] if '.' in a['name'] or ' on ' in a['name'] else a['name'].title() if a['name'] != 'youtube' else 'YouTube'}."
        if s.do == "routine":
            return await self.app.routines.run(a["id"])
        if s.do == "volume":
            now = await th(win.volume, a.get("to"), a.get("by", 0), a.get("mute"))
            return "Muted." if a.get("mute") else f"Volume {now}."
        if s.do in ("media", "skip"):
            await th(win.media, a["key"])
            return {"play": "Done.", "next": "Next one.", "previous": "Previous one."}[a["key"]]
        if s.do == "lock":
            await th(win.lock)
            return "Locked."
        if s.do == "clear":
            self.app.bus.emit("agent.marks", marks=[])
            return "Cleared."
        if s.do == "timer":
            if not 1 <= a["seconds"] <= 7 * 86400:
                raise LookupError
            t = self.app.timers.add(a["seconds"], a["label"])
            return f"{a['label'] or 'Timer'} set for {time.strftime('%H:%M', time.localtime(t['ends']))}." if a["seconds"] >= 3600 else f"{a['label'] or 'Timer'} started."
        if s.do == "sound":
            h = self.app.hearing
            if a["how"] == "forget":
                await th(h.forget, a["name"])
                return f"I forgot the sound of {a['name']}."
            try:
                more = bool(h.named(a["name"]))
                await th(h.learn, a["name"], 12, a["how"] == "wrong")
            except ValueError:
                return "I didn't hear a clear sound just now. Tell me again right after it plays."
            if run := self.app.runs._playing():
                run.hear(f"The user has just taught you the sound of {a['name']}." if a["how"] == "learn" else f"The user says that this was not {a['name']}.")
            return f"Okay, that was not {a['name']}." if a["how"] == "wrong" else f"Got it, I know {a['name']} better now." if more else f"Got it. I'll know {a['name']} when I hear it."
        if s.do == "timers":
            left = [t for t in self.app.timers.list if not t["done"]]
            if a.get("cancel"):
                for t in list(self.app.timers.list):
                    self.app.timers.remove(t["id"])
                return "Timer cancelled." if left else "There is no timer."
            return " ".join(f"{t['label'] or 'Timer'}: {spell(t['ends'] - time.time())} left." for t in left) or "There is no timer."
        if s.do == "window":
            w = await th(self._window, a["name"], a["how"] != "close")
            await th({"close": win.close, "bring": win.bring}.get(a["how"]) or (lambda h: win.show(h, a["how"])), w["id"])
            name = nice(w)
            return {"close": f"Closed {name}.", "bring": f"Here is {name}.", "minimise": f"Minimised {name}.", "maximise": f"Maximised {name}."}[a["how"]]
        if s.do == "keys":
            await desk.tap(keys_of(a["keys"]))
            return "Done."
        if s.do == "scroll":
            await desk.wheel(a["amount"] if a["up"] else -a["amount"])
            return ""
        if s.do == "type":
            await desk.write(a["text"])
            return "Typed."
        raise LookupError(s.do)

    def _window(self, name: str, titles: bool) -> dict[str, Any]:
        seen = [w for w in win.windows() if w["program"].lower() not in OURS]
        if not name:
            now = win.front()
            hit = now if now and now["program"].lower() not in OURS else seen[0] if seen else None
        else:
            want = name.split()
            hit = win.pick(name, seen) if titles else None
            # the program itself first ("chrome"), then something in a title
            hit = hit or next((w for w in seen if "".join(want) in "".join(words(w["program"]))), None) or \
                next((w for w in seen if set(want) <= set(words(w["title"].rsplit(" - ", 1)[-1]))), None) or \
                next((w for w in seen if titles and set(want) <= set(words(w["title"]))), None)  # "close YouTube" must not close a whole browser
        if not hit:
            raise LookupError(name)
        return hit


def nice(w: dict[str, Any]) -> str:
    t = w["title"].rsplit(" - ", 1)[-1].strip()
    return t if 0 < len(t) <= 30 else w["program"] or "the window"


def spell(seconds: float) -> str:
    n = max(0, round(seconds))
    if n >= 3600:
        return f"{n // 3600} h {n % 3600 // 60} min"
    return f"{n // 60} min {n % 60} s" if n >= 60 else f"{n} seconds"
