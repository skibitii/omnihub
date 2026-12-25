"""Buttons, fields and menus by name, through the interface Windows offers to screen readers.

It is exact, needs no picture, and pressing a button this way leaves the user's mouse alone.
"""
from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from . import win
from .win import com

KINDS = {50000: "button", 50002: "checkbox", 50003: "drop-down", 50004: "field", 50005: "link", 50007: "item", 50011: "menu item", 50013: "radio button",
         50015: "slider", 50016: "number field", 50019: "tab", 50020: "text", 50024: "tree item", 50029: "table cell", 50030: "document", 50031: "menu button"}
INVOKE, VALUE, SCROLL, EXPAND, SELECT, TEXT, TOGGLE, SCROLL_ITEM, LEGACY = 10000, 10002, 10004, 10005, 10010, 10014, 10015, 10017, 10018
HEADING = 30173
BARS = {50010: "menu bar", 50017: "status bar", 50021: "tool bar", 50037: "title bar"}
FIELDS = ("field", "number field", "drop-down", "document")
LIMIT, BAR, MOST = 170, 22, 4000
NO_ANSWER = -2146233083  # UIA_E_TIMEOUT
# Buttons that send, buy or delete. Omni Agent may only press one after the user said yes.
FINAL = re.compile(r"""(?ix)^\W* (send|pay|buy|place\s+(your\s+|my\s+)?order|order\s+now|purchase|check\s?out|proceed\s+to\s+(buy|checkout)|delete|erase|factory\s+reset|empty\s+(the\s+)?(trash|recycle|bin)
    |post|publish|tweet|transfer|uninstall|subscribe|book\s+now|confirm\s+(and\s+)?(order|payment|purchase|pay|delete|booking)|yes,?\s+delete
    |senden|kaufen|löschen|bezahlen|enviar|comprar|eliminar|pagar|envoyer|acheter|supprimer|payer)\b""")
HARMLESS = re.compile(r"(?i)\b(feedback|settings|options|history|later|a copy|link)\b")
COSTS = re.compile(r"(?i)pay|buy|order|purchase|check\s?out|subscribe|book|transfer|kaufen|bezahlen|comprar|pagar|acheter|payer")
SENDS = re.compile(r"(?i)\b(message|reply|comment|chat|tweet|nachricht|mensaje)\b")


def final(name: str) -> bool:
    """True for "Send" and "Delete file", not for "Order history" or a long sentence."""
    return len(name) <= 48 and bool(FINAL.match(name)) and not HARMLESS.search(name)


def costs(button: str) -> bool:
    return bool(COSTS.search(button))


def sends(field: str) -> bool:
    """Enter in such a field sends what is in it."""
    return bool(SENDS.search(field))


class Controls:
    """Everything runs on one thread of its own, as Windows wants it."""

    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(1, "omnihub-controls", initializer=self._begin)
        self._ui: Any = None
        self._u: Any = None
        self._seen: dict[int, tuple[Any, dict[str, Any]]] = {}
        self._hwnd = 0
        self._ids: dict[tuple[Any, ...], int] = {}  # a thing keeps its number for as long as it exists
        self._next = 1
        self._last: tuple[int, dict[int, dict[str, Any]]] = (0, {})  # what the window showed the last time
        self._headings = False
        self._skip = 0.0  # some games answer very slowly, and a click must not wait for them

    def _begin(self) -> None:
        try:
            comtypes = com()
            import comtypes.client
            comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen import UIAutomationClient as u
            self._ui, self._u = comtypes.CoCreateInstance(u.CUIAutomation8._reg_clsid_, u.IUIAutomation2, comtypes.CLSCTX_INPROC_SERVER), u
            self._ui.ConnectionTimeout, self._ui.TransactionTimeout = 1500, 2500  # a program that hangs must not hang us
            self._ui.AutoSetFocus = False  # the user keeps typing where they are
        except Exception:  # an old or cut-down Windows: the mouse still works
            self._ui = None

    def _cache(self, tree: bool = False, hidden: bool = False) -> Any:
        c, u = self._ui.CreateCacheRequest(), self._u
        for p in (u.UIA_NamePropertyId, u.UIA_ControlTypePropertyId, u.UIA_BoundingRectanglePropertyId, u.UIA_IsEnabledPropertyId, u.UIA_IsPasswordPropertyId,
                  u.UIA_ValueValuePropertyId, u.UIA_ToggleToggleStatePropertyId, u.UIA_SelectionItemIsSelectedPropertyId, u.UIA_HasKeyboardFocusPropertyId,
                  u.UIA_IsOffscreenPropertyId, u.UIA_RuntimeIdPropertyId, u.UIA_ExpandCollapseExpandCollapseStatePropertyId, u.UIA_HelpTextPropertyId):
            c.AddProperty(p)
        try:
            c.AddProperty(HEADING)
            self._headings = True
        except Exception:  # Windows before 2018
            self._headings = False
        if tree:
            c.TreeScope = u.TreeScope_Subtree
            control = ui = self._ui.ControlViewCondition
            c.TreeFilter = control if hidden else self._ui.CreateAndCondition(ui, self._ui.CreatePropertyCondition(u.UIA_IsOffscreenPropertyId, False))
        return c

    def _tree(self, hwnd: int, hidden: bool) -> list[dict[str, Any]]:
        """Every part of the window in reading order. Each knows what it lies in, so that equal names can be told apart."""
        u, cache, out = self._u, self._cache(True, hidden), []

        def add(e: Any, up: dict[str, Any] | None, area: str, depth: int) -> None:
            if len(out) >= MOST or depth > 90:
                return
            kind = e.CachedControlType
            r = e.CachedBoundingRectangle
            n: dict[str, Any] = {"el": e, "type": kind, "name": re.sub(r"\s+", " ", e.CachedName or "").strip(), "rect": (r.left, r.top, r.right, r.bottom), "up": up, "kids": [], "area": area}
            if kind == u.UIA_DocumentControlTypeId and area == "":
                n["area"] = area = "page"
            elif kind in BARS and area in ("", "page"):
                n["area"] = area = f"{BARS[kind]} {n['name']!r}" if n["name"] and kind == u.UIA_ToolBarControlTypeId else BARS[kind]
            elif kind == u.UIA_WindowControlTypeId and up is not None:
                n["area"] = area = f"dialog {n['name']!r}"
            if up is not None:
                up["kids"].append(n)
            out.append(n)
            try:
                kids = e.GetCachedChildren()
                many = kids.Length if kids else 0
            except (ValueError, OSError):  # it has none
                many = 0
            for i in range(many):
                add(kids.GetElement(i), n, area, depth + 1)
        for h in [*win.popups(hwnd), hwnd]:
            try:
                add(self._ui.ElementFromHandleBuildCache(h, cache), None, "" if h == hwnd else "menu or box on top", 0)
            except Exception:
                if h == hwnd:
                    raise
        return out

    def _number(self, e: Any, x: dict[str, Any], count: dict[tuple[Any, ...], int]) -> int:
        try:
            key = tuple(e.GetCachedPropertyValue(self._u.UIA_RuntimeIdPropertyId) or ())
        except Exception:
            key = ()
        if not key:  # old programs give their menus and ribbons no identity: then the place and the name are it
            look = (x["kind"], x["name"], x["area"])
            count[look] = count.get(look, 0) + 1
            key = ("look", self._hwnd, *look, count[look])
        if key not in self._ids:
            self._ids[key] = self._next
            self._next += 1
        return self._ids[key]

    def _items(self, nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
        u, out, said, taken = self._u, [], "", set()
        for n in nodes:
            e, kind, name = n["el"], KINDS.get(n["type"], ""), n["name"]
            l, t, r, b = n["rect"]
            off = bool(e.CachedIsOffscreen)
            if not kind or ((r - l < 2 or b - t < 2) and not off):
                continue
            if not name and kind not in FIELDS:  # a picture button without a name often has a hint, or something inside that has one
                name = re.sub(r"\s+", " ", str(e.GetCachedPropertyValue(u.UIA_HelpTextPropertyId) or "")).strip() or label(n)
                if not name:
                    continue
            above = n["up"]
            if kind == "text":
                if len(name) < 2 or name == said or (above and name in (above["name"], above.get("called"))):
                    continue
                if above and above["type"] == u.UIA_HyperlinkControlTypeId:
                    continue  # the link has its words already
            elif kind == "table cell" and above and name == above.get("called"):
                continue
            elif above and name == above["name"] and KINDS.get(above["type"]) in ("item", "tree item") and kind == "link" and id(above) in taken:
                out = [x for x in out if x["node"] is not above]  # "item Gmail" around "link Gmail" is one thing
            n["called"] = said = name
            taken.add(id(n))
            x: dict[str, Any] = {"node": n, "kind": kind, "name": name[:140], "rect": n["rect"], "off": not e.CachedIsEnabled, "area": n["area"]}
            if kind in FIELDS and not e.GetCachedPropertyValue(u.UIA_IsPasswordPropertyId):
                x["value"] = str(e.GetCachedPropertyValue(u.UIA_ValueValuePropertyId) or "")[:200]
            if kind == "checkbox" or (kind == "button" and e.GetCachedPropertyValue(u.UIA_ToggleToggleStatePropertyId) == 1):
                x["on"] = e.GetCachedPropertyValue(u.UIA_ToggleToggleStatePropertyId) == 1
            if kind in ("radio button", "tab", "item", "tree item") and e.GetCachedPropertyValue(u.UIA_SelectionItemIsSelectedPropertyId):
                x["on"] = True
            if kind in ("menu item", "tree item", "menu button", "drop-down") and e.GetCachedPropertyValue(u.UIA_ExpandCollapseExpandCollapseStatePropertyId) == 1:
                x["open"] = True
            if e.GetCachedPropertyValue(u.UIA_HasKeyboardFocusPropertyId):
                x["focus"] = True
            if off:
                x["away"] = True
            if kind == "text" and self._headings and 80051 <= (e.GetCachedPropertyValue(HEADING) or 0) <= 80059:
                x["heading"] = True
            if above and kind in ("text", "link") and sum(k["type"] == u.UIA_TextControlTypeId for k in above["kids"]) > 1 and any(len(k["name"]) > 24 for k in above["kids"]):
                x["prose"] = id(above)  # a paragraph comes in many little pieces
            out.append(x)
        tell_apart(out)
        return out

    def _read(self, hwnd: int, find: str, all_: bool = True) -> list[dict[str, Any]]:
        if not self._ui:
            raise RuntimeError("Windows does not give access to the buttons here. Use screenshot and computer.")
        self._hwnd = hwnd
        items = self._items(self._tree(hwnd, False))
        if len(items) < 12:  # browsers switch this on when somebody asks for the first time
            time.sleep(0.5)
            items = self._items(self._tree(hwnd, False))
        if len(self._seen) > 6000:
            self._seen, self._ids = {}, {}
        items = self._keep(items)
        self._last = (hwnd, {x["id"]: x for x in items})
        if not find:
            return items
        hits = matching(items, find)
        if all(x["kind"] == "text" or x["area"] != "page" for x in hits):  # perhaps further down, where nobody has scrolled yet
            seen = {x["id"] for x in hits}
            hits += [x for x in matching(self._keep(self._items(self._tree(hwnd, True))), find) if x["id"] not in seen and x.get("away")]
        return hits[:60]

    def _keep(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        count: dict[tuple[Any, ...], int] = {}
        for x in items:
            e = x.pop("node")["el"]
            x["id"] = self._number(e, x, count)
            self._seen[x["id"]] = (e, x)
        return items

    def _pattern(self, e: Any, id_: int, face: str) -> Any:
        try:
            p = e.GetCurrentPattern(id_)
            return p.QueryInterface(getattr(self._u, face)) if p else None
        except Exception:
            return None

    def _middle(self, e: Any, x: dict[str, Any]) -> tuple[int, int]:
        if p := self._pattern(e, SCROLL_ITEM, "IUIAutomationScrollItemPattern") if x.get("away") else None:
            p.ScrollIntoView()
            time.sleep(0.25)
        r = e.CurrentBoundingRectangle
        if r.right - r.left < 2 or r.bottom - r.top < 2:
            raise RuntimeError(f"[{x['id']}] is not visible right now. Read the window again.")
        return (r.left + r.right) // 2, (r.top + r.bottom) // 2

    def _use(self, id_: int, do: str, text: str) -> tuple[int, int] | None:
        """Does it, or returns the middle of the thing when only a real click can."""
        e, x = self._seen[id_]
        try:
            e.CurrentControlType
        except Exception:
            raise RuntimeError(f"[{id_}] is gone. Read the window again.") from None
        if do in ("fill", "choose") and x["kind"] == "text":
            raise RuntimeError(f"[{id_}] is only a text. Take the field or drop-down beside it.")
        if do == "fill":
            v = self._pattern(e, VALUE, "IUIAutomationValuePattern")
            if v and not v.CurrentIsReadOnly:  # without the keyboard focus, so whatever the user types elsewhere stays there
                v.SetValue(text)
                time.sleep(0.05)
                if flat(v.CurrentValue) == flat(text) or not text:
                    return None
            return self._middle(e, x)
        if do == "focus":
            e.SetFocus()
            return None
        if do == "show":
            p = self._pattern(e, SCROLL_ITEM, "IUIAutomationScrollItemPattern")
            if not p:
                raise RuntimeError("This cannot be scrolled to. Use scroll_down.")
            p.ScrollIntoView()
            return None
        if do in ("scroll_down", "scroll_up"):
            return self._scroll(e, x, do == "scroll_down")
        if do == "choose":
            return self._choose(e, x, text)
        if do == "menu":
            try:
                e.QueryInterface(self._u.IUIAutomationElement3).ShowContextMenu()
                return None
            except Exception:
                return self._middle(e, x)
        if do == "double":
            return self._middle(e, x)
        ways = [(INVOKE, "IUIAutomationInvokePattern", "Invoke"), (TOGGLE, "IUIAutomationTogglePattern", "Toggle"),
                (SELECT, "IUIAutomationSelectionItemPattern", "Select"), (EXPAND, "IUIAutomationExpandCollapsePattern", "Expand")]
        for pid, face, act in ways:
            if not (p := self._pattern(e, pid, face)):
                continue
            try:
                getattr(p, "Collapse" if act == "Expand" and p.CurrentExpandCollapseState == 1 else act)()
                return None
            except Exception as err:  # menus of old programs only open for the mouse
                if getattr(err, "hresult", 0) == NO_ANSWER:  # it was pressed, and the program is busy with a box it opened
                    return None
        return self._middle(e, x)

    def _scroll(self, e: Any, x: dict[str, Any], down: bool) -> tuple[int, int] | None:
        walker, at = self._ui.ControlViewWalker, e
        for _ in range(40):
            if at is None:
                break
            p = self._pattern(at, SCROLL, "IUIAutomationScrollPattern")
            if p and p.CurrentVerticallyScrollable:
                was = p.CurrentVerticalScrollPercent
                if (down and was >= 99.9) or (not down and 0 <= was <= 0.1):
                    raise RuntimeError("It does not scroll any further.")
                p.Scroll(2, 3 if down else 0)  # nothing sideways, one page
                return None
            at = walker.GetParentElement(at)
        return self._middle(e, x)

    def _choose(self, e: Any, x: dict[str, Any], text: str) -> None:
        """Picks something from a drop-down by its words."""
        u, ex, options = self._u, self._pattern(e, EXPAND, "IUIAutomationExpandCollapsePattern"), {}
        kinds = self._ui.CreateOrCondition(self._ui.CreatePropertyCondition(u.UIA_ControlTypePropertyId, u.UIA_ListItemControlTypeId),
                                           self._ui.CreatePropertyCondition(u.UIA_ControlTypePropertyId, u.UIA_MenuItemControlTypeId))
        end = time.monotonic() + 3
        for turn in range(40):
            for root in [e, *[self._ui.ElementFromHandle(h) for h in win.popups(self._last[0])]] if turn else [e]:
                found = root.FindAllBuildCache(u.TreeScope_Descendants, kinds, self._cache())
                options |= {flat(o.CachedName): o for o in (found.GetElement(i) for i in range(found.Length)) if flat(o.CachedName)}
            want = flat(text)
            hit = options.get(want) or next((o for n, o in options.items() if n.startswith(want)), None) or next((o for n, o in options.items() if want in n), None)
            if hit:
                for pid, face, act in ((SELECT, "IUIAutomationSelectionItemPattern", "Select"), (INVOKE, "IUIAutomationInvokePattern", "Invoke")):
                    if p := self._pattern(hit, pid, face):
                        getattr(p, act)()
                        break
                if ex and ex.CurrentExpandCollapseState == 1:
                    ex.Collapse()
                return self._took(e, x, hit.CachedName)
            if time.monotonic() > end or (turn > 6 and len(options) > 1):  # they were all there, and it is none of them
                break
            if turn == 0 and ex and ex.CurrentExpandCollapseState != 1:
                ex.Expand()
            time.sleep(0.12)
        names = ", ".join(repr(o.CachedName) for o in list(options.values())[:40])
        if ex and ex.CurrentExpandCollapseState == 1:
            ex.Collapse()
        raise RuntimeError(f"{x['name']!r} has no choice like {text!r}. It offers: {names}" if names else f"The list of {x['name']!r} did not open. Put its window in front with window, then try again or click it.")

    def _took(self, e: Any, x: dict[str, Any], want: str) -> None:
        """Whether the drop-down really shows the choice now. Some only listen to typing."""
        v = self._pattern(e, VALUE, "IUIAutomationValuePattern")
        if not v or not x.get("value"):
            return None
        for turn in range(8):
            if flat(v.CurrentValue) == flat(want):
                return None
            if turn == 4 and not v.CurrentIsReadOnly:
                try:
                    v.SetValue(want)
                except Exception:
                    break
            time.sleep(0.12)
        raise RuntimeError(f"{x['name']!r} still shows {v.CurrentValue!r}. Click it with the mouse, or type the value into it and press enter.")

    def _after(self, hwnd: int, acted: bool) -> dict[str, Any]:
        """Waits until the window has settled, and says what is different now."""
        before = self._last[1] if self._last[0] == hwnd else {}
        face = lambda x: line({**x, "focus": False})  # where the cursor is does not count as something that happened
        old = {i: face(x) for i, x in before.items()}
        begin, now, prev = time.monotonic(), {}, None
        while True:
            now = {x["id"]: x for x in self._read(hwnd, "")}
            lines = {i: face(x) for i, x in now.items()}
            gone_by = time.monotonic() - begin
            if (lines == prev and (lines != old or not acted or gone_by > 1.6)) or gone_by > 4:
                break
            prev = lines
            time.sleep(0.22)
        new = [x for i, x in now.items() if i not in old]
        return {"items": list(now.values()), "new": new, "changed": [x for i, x in now.items() if i in old and old[i] != face(x)],
                "gone": [x for i, x in before.items() if i not in now], "other": not before or len(new) > 0.6 * max(len(now), 1)}

    def _words(self, hwnd: int, find: str, most: int) -> str:
        """The running text of a page or document, as a person would read it."""
        u = self._u
        root = self._ui.ElementFromHandle(hwnd)
        kinds = self._ui.CreateOrCondition(self._ui.CreatePropertyCondition(u.UIA_ControlTypePropertyId, u.UIA_DocumentControlTypeId),
                                           self._ui.CreatePropertyCondition(u.UIA_ControlTypePropertyId, u.UIA_EditControlTypeId))
        found, best = root.FindAll(u.TreeScope_Descendants, kinds), ""
        for i in range(min(found.Length, 12)):
            e = found.GetElement(i)
            if e.CurrentIsPassword or not (p := self._pattern(e, TEXT, "IUIAutomationTextPattern")):
                continue
            got = p.DocumentRange.GetText(400_000 if find else most * 4)
            best = got if len(got) > len(best) else best
        best = re.sub(r"[ \t\xa0\ufffc]+", " ", best.replace("\r", "\n"))
        best = re.sub(r"\s*\n\s*(\n\s*)*", "\n", best).strip()
        if find and best:
            parts, want = best.split("\n"), find.lower().split()
            hits = [i for i, s in enumerate(parts) if all(w in s.lower() for w in want)]
            keep = sorted({j for i in hits for j in range(max(0, i - 1), min(len(parts), i + 3))})
            best = "\n".join(parts[i] for i in keep)
        return best[:most] + ("\n[there is more]" if len(best) > most else "")

    def _name_at(self, x: int, y: int) -> str:
        from ctypes.wintypes import POINT
        if not self._ui:
            return ""
        e = self._ui.ElementFromPointBuildCache(POINT(x, y), self._cache())
        walker = self._ui.ControlViewWalker
        for _ in range(3):  # the text on a button is often a part of its own
            if e is None:
                return ""
            if KINDS.get(e.CachedControlType) in ("button", "link", "menu item", "menu button", "item"):
                return e.CachedName or ""
            e = walker.GetParentElementBuildCache(e, self._cache())
        return ""

    # for other threads -------------------------------------------------
    def read(self, hwnd: int, find: str = "") -> list[dict[str, Any]]:
        return self._pool.submit(self._read, hwnd, find).result(20)

    def after(self, hwnd: int, acted: bool = True) -> dict[str, Any]:
        return self._pool.submit(self._after, hwnd, acted).result(25)

    def words(self, hwnd: int, find: str = "", most: int = 9000) -> str:
        return self._pool.submit(self._words, hwnd, find, most).result(20)

    def use(self, id_: int, do: str, text: str = "") -> tuple[int, int] | None:
        return self._pool.submit(self._use, id_, do, text).result(20)

    def known(self, id_: int) -> dict[str, Any] | None:
        return self._seen[id_][1] if id_ in self._seen else None

    def stops(self, x: int, y: int) -> str:
        """The name of a button that sends, buys or deletes, if that is what lies at this place."""
        now = time.monotonic()
        if now < self._skip:
            return ""
        try:
            name = self._pool.submit(self._name_at, x, y).result(0.7)
        except Exception:  # better a click than a helper that stands still. It is also told to ask by itself
            name = ""
        if time.monotonic() - now > 0.3:
            self._skip = time.monotonic() + 20
        return name if final(name) else ""

    def _forget(self) -> None:
        self._seen, self._ids, self._last, self._ui = {}, {}, (0, {}), None

    def close(self) -> None:
        if self._ui:
            self._pool.submit(self._forget)
        self._pool.shutdown(wait=False)


def flat(s: str | None) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def label(n: dict[str, Any], but: str = "", depth: int = 0) -> str:
    """The first words somewhere inside a part of the window."""
    for k in n["kids"]:
        if k["name"] and k["name"] != but and len(k["name"]) > 1 and (not but or KINDS.get(k["type"], "text") not in ("button", "menu button", "checkbox", "menu item")):
            return k["name"]
        if depth < 8 and (got := label(k, but, depth + 1)):
            return got
    return ""


def holder(x: dict[str, Any], items: list[dict[str, Any]]) -> str:
    """The tab, row or list entry that a small button lies on, such as the cross on a tab."""
    l, t, r, b = x["rect"]
    mx, my, best = (l + r) / 2, (t + b) / 2, None
    for y in items:
        if y is x or y["kind"] not in ("tab", "item", "tree item") or y["name"] == x["name"]:
            continue
        a, c, d, e = y["rect"]
        if a <= mx <= d and c <= my <= e and (d - a) * (e - c) > (r - l) * (b - t) and (best is None or (d - a) * (e - c) < best[0]):
            best = ((d - a) * (e - c), y["name"])
    return best[1] if best else ""


def tell_apart(items: list[dict[str, Any]]) -> None:
    """Eight buttons called "Close" are of no use. Each gets the name of the part of the window that holds only this one."""
    same: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for x in items:
        if x["kind"] != "text":
            same.setdefault((x["kind"], x["name"]), []).append(x)
    for twins in same.values():
        if not 1 < len(twins) <= 80:
            continue
        count: dict[int, int] = {}  # how many of them lie in each part
        for x in twins:
            n = x["node"]
            while n:
                count[id(n)] = count.get(id(n), 0) + 1
                n = n["up"]
        for x in twins:
            n, best = x["node"]["up"], holder(x, items)
            while n and count[id(n)] == 1 and not best and n["up"]:
                best = n["name"] if n["name"] != x["name"] else ""
                n = n["up"]
            n = x["node"]["up"]
            while n and count[id(n)] == 1 and not best and n["up"]:
                best = label(n, x["name"])
                n = n["up"]
            if best:
                x["in"] = best[:70]
        if any("in" in x for x in twins):
            continue
        near, at, mine = [], 0, {id(x) for x in twins}  # web pages often have no such parts, but words above each button
        for i, x in enumerate(items):
            if id(x) in mine:
                before = [y for y in items[at:i] if y["kind"] in ("text", "link") and len(y["name"]) > 2 and y["area"] == x["area"]]
                near.append(next((y["name"] for y in reversed(before) if y.get("heading")), before[0]["name"] if before and at else ""))
                at = i + 1
        for x, name in zip(twins, near):
            if name and near.count(name) == 1:
                x["near"] = name[:70]


def paragraphs(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Makes one line of the pieces of a paragraph. Many links inside it are left out, find still knows them."""
    parts: dict[int, list[dict[str, Any]]] = {}
    for x in items:
        if x.get("prose"):
            parts.setdefault(x["prose"], []).append(x)
    out, told = [], set()
    for x in items:
        if not (group := parts.get(x.get("prose") or 0)):
            out.append(x)
            continue
        links = sum(y["kind"] == "link" for y in group)
        if x["prose"] not in told:
            told.add(x["prose"])
            whole = re.sub(r" ([.,;:!?)])", r"\1", " ".join(y["name"] for y in group))
            first = next((y for y in group if y["kind"] == "text"), x)
            out.append({**first, "name": whole[:260] + ("\u2026" if len(whole) > 260 else ""), **({"links": links} if links > 3 else {})})
        if x["kind"] == "link" and links <= 3:
            out.append(x)
    return out


def matching(items: list[dict[str, Any]], find: str) -> list[dict[str, Any]]:
    w = find.lower().split()
    hits = [x for x in items if all(p in f"{x['name']} {x['kind']} {x.get('value', '')} {x.get('in', '')} {x.get('near', '')}".lower() for p in w)]
    return sorted(hits, key=lambda x: x["kind"] == "text")  # the field called "Size" before the word "Size" beside it


def line(x: dict[str, Any]) -> str:
    more = [f"in {x['in']!r}"] if x.get("in") else [f"under {x['near']!r}"] if x.get("near") else []
    more += [f"contains {x['value']!r}"] if x.get("value") else []
    more += (["on"] if x["on"] else ["off"]) if "on" in x else []
    more += ["open"] if x.get("open") else []
    more += ["has the cursor"] if x.get("focus") else []
    more += ["greyed out"] if x["off"] else []
    more += ["further down or hidden"] if x.get("away") else []
    more += [f"{x['links']} links in it, use find"] if x.get("links") else []
    return f"[{x['id']}] {'heading' if x.get('heading') else x['kind']} {x['name']!r}{', ' + ', '.join(more) if more else ''}"


def listing(items: list[dict[str, Any]], program: str = "") -> str:
    """The window in the order that matters: what lies on top, then the page or the program itself, then its bars."""
    areas: dict[str, list[dict[str, Any]]] = {}
    for x in items:
        areas.setdefault(x.get("area", ""), []).append(x)
    web = program.lower() in win.BROWSERS and "page" in areas
    areas = {a: paragraphs(some) for a, some in areas.items()}
    rank = lambda a: 0 if a.startswith(("menu or box", "dialog")) else 1 if a == "page" else 3 if web or a in ("title bar", "status bar") else 2
    out, left = [], LIMIT
    for a in sorted(areas, key=rank):
        some = areas[a]
        room = min(left, LIMIT if rank(a) < 2 or not web and not a else BAR)
        if web and not a:  # the browser's own buttons: tabs and the address matter, forty bookmarks do not
            some = sorted(some, key=lambda x: (x["kind"] not in ("field", "tab") and "in" not in x, 0))
        if len(some) > room:  # things to press matter more than things to read
            texts = [i for i, x in enumerate(some) if x["kind"] == "text"]
            drop = set(texts[max(0, len(texts) - (len(some) - room)):])
            some = [x for i, x in enumerate(some) if i not in drop][:max(room, 0)]
        left -= len(some)
        name = "The browser itself" if web and not a else "The page" if a == "page" and web else a[:1].upper() + a[1:]
        if some or len(areas[a]) > len(some):
            hidden = len(areas[a]) - len(some)
            out += [*([f"{name}:"] if name and len(areas) > 1 else []), *map(line, some), *([f"({hidden} more here, use find)"] if hidden else [])]
    return "\n".join(out)
