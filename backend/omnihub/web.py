"""Looks things up on the web quietly, without opening anything in front of the user."""
from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
import subprocess
import tempfile
from html import unescape
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, quote_plus, urljoin, urlsplit

import httpx

from . import __version__, makeapp
from .providers.cli import NO_WINDOW

HEAD = {"User-Agent": f"Mozilla/5.0 (compatible; OmniHub/{__version__}; personal assistant)", "Accept-Language": "en,*;q=0.5", "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}
SKIP = {"script", "style", "noscript", "svg", "template", "iframe", "select", "nav", "footer"}
BLOCK = {"p", "div", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table", "ul", "ol", "dt", "dd", "pre", "blockquote", "main", "header", "figcaption"}
WALL = re.compile(r"(?i)just a moment|enable javascript and cookies|verify (that )?you are (a )?human|are you a robot|unusual traffic|captcha|access denied|robot policy")


class Words(HTMLParser):
    """The readable text of a page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.title, self._deep, self._in_title = "", 0, False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in SKIP:
            self._deep += 1
        elif tag == "title":
            self._in_title = not self.title
        elif tag in BLOCK:
            self.out.append("\n")
        elif tag in ("td", "th"):
            self.out.append(" | ")

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIP:
            self._deep = max(0, self._deep - 1)
        elif tag == "title":
            self._in_title = False
        elif tag in BLOCK:
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif not self._deep:
            self.out.append(data)


def readable(html: str) -> tuple[str, str]:
    p = Words()
    p.feed(html)
    text = re.sub(r"[ \t\r\f\v\xa0]+", " ", "".join(p.out))
    return " ".join(p.title.split()), re.sub(r"\s*\n\s*", "\n", text).strip()


def around(text: str, find: str, most: int) -> str:
    """Only the parts of a long text that have these words, with what stands next to them."""
    if find:
        parts, want = text.split("\n"), find.lower().split()
        score = [sum(w in s.lower() for w in want) for s in parts]
        need = max(score, default=0)
        if need:
            keep = sorted({j for i, n in enumerate(score) if n == need for j in range(max(0, i - 1), min(len(parts), i + 3))})
            text = "\n".join(parts[i] for i in keep)
    return text[:most] + ("\n[there is more, use find]" if len(text) > most else "")


async def _public(url: str) -> None:
    """Only the open web: a page must not make the helper read the router, or a program on this computer."""
    s = urlsplit(url)
    if s.scheme not in ("http", "https") or not s.hostname:
        raise ValueError("Only web pages can be read, with a full address such as https://example.com.")
    try:
        found = await asyncio.to_thread(socket.getaddrinfo, s.hostname, s.port or 443, 0, socket.SOCK_STREAM)
    except OSError:
        raise ValueError(f"{s.hostname} was not found.") from None
    if any(not ipaddress.ip_address(x[4][0].split("%")[0]).is_global for x in found):
        raise ValueError("This address is not on the open web.")


async def _get(url: str) -> tuple[str, httpx.Response]:
    async with httpx.AsyncClient(headers=HEAD, timeout=12) as web:
        for _ in range(8):
            await _public(url)
            async with web.stream("GET", url) as r:
                if r.is_redirect and r.headers.get("location"):
                    url = urljoin(url, r.headers["location"])
                    continue
                data = b""
                async for chunk in r.aiter_bytes():
                    data += chunk
                    if len(data) > 4_000_000:
                        break
                return url, httpx.Response(r.status_code, headers={"content-type": r.headers.get("content-type", "")}, content=data)
    raise ValueError("The page keeps sending the reader somewhere else.")


def _render(url: str) -> str:
    """A hidden browser with an empty profile, for pages that are made by a program inside them."""
    exe = makeapp.browser()
    if not exe:
        return ""
    with tempfile.TemporaryDirectory(prefix="omnihub-web-", ignore_cleanup_errors=True) as tmp:
        try:
            return subprocess.run([exe, *makeapp.HIDDEN, f"--user-data-dir={tmp}/profile", "--mute-audio", "--timeout=9000", "--virtual-time-budget=6000", "--dump-dom", url],
                                  capture_output=True, timeout=25, creationflags=NO_WINDOW).stdout.decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            return ""


async def read(url: str, find: str = "", most: int = 7000) -> str:
    if "://" not in url:
        url = f"https://{url}"
    at, r = await _get(url)
    kind = r.headers.get("content-type", "")
    if kind and not re.search(r"html|text|json|xml", kind):
        raise ValueError(f"This is a file ({kind.split(';')[0]}), not a page.")
    if r.status_code in (404, 410):
        raise ValueError("This page does not exist.")
    title, text = readable(r.text) if "html" in kind or not kind else ("", r.text)
    if r.status_code >= 400 or "html" in kind and (len(text) < 500 or WALL.search(text[:600])):
        t2, x2 = readable(await asyncio.to_thread(_render, at))
        if len(x2) > len(text) and not WALL.search(x2[:600]):
            title, text = t2, x2
        elif r.status_code >= 400 or WALL.search(text[:600]):
            raise ValueError(f"{urlsplit(at).hostname} does not let programs read this page. Try another result, or open it for the user with open_url and read it with read_window.")
    return f"{title}\n{at}\n\n{around(text, find, most)}".strip()


def _duck(html: str) -> list[dict[str, str]]:
    out = []
    for block in re.split(r'(?=<a[^>]+class="result__a")', html)[1:]:
        m = re.match(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not m:
            continue
        url = unescape(m[1])
        url = parse_qs(urlsplit(url).query).get("uddg", [url])[0]
        s = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', block, re.S)
        if "duckduckgo.com/y.js" not in url:  # an advertisement
            out.append({"title": plain(m[2]), "url": url, "text": plain(s[1]) if s else ""})
    return out


def _bing(xml: str) -> list[dict[str, str]]:
    get = lambda s, tag: plain(unescape(m[1])) if (m := re.search(rf"<{tag}>(.*?)</{tag}>", s, re.S)) else ""
    return [{"title": get(i, "title"), "url": get(i, "link"), "text": get(i, "description")} for i in re.findall(r"<item>(.*?)</item>", xml, re.S)]


def plain(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", "", html)).split())


async def search(query: str) -> list[dict[str, str]]:
    for url, take in ((f"https://html.duckduckgo.com/html/?q={quote_plus(query)}", _duck), (f"https://www.bing.com/search?format=rss&q={quote_plus(query)}", _bing)):
        try:
            _, r = await _get(url)
            if r.status_code == 200 and (found := take(r.text)):
                return found[:8]
        except (httpx.HTTPError, ValueError):
            pass
    return []


async def look_up(query: str) -> str:
    """The results, and the text of the best page along with them, which often saves a second step."""
    found = await search(query)
    if not found:
        raise ValueError("The search gave no results. Try other words, or open the search in the user's browser with open_url.")

    async def first(x: dict[str, Any]) -> str:
        try:
            async with asyncio.timeout(5):
                return around((await read(x["url"], most=200_000)), query, 2500)
        except (ValueError, httpx.HTTPError, TimeoutError):
            return ""
    pages = await asyncio.gather(*(first(x) for x in found[:2]))
    best = next((p for p in pages if len(p) > 300), "")
    return "\n".join(f"{i}. {x['title']}\n   {x['url']}\n   {x['text'][:300]}" for i, x in enumerate(found, 1)) + (f"\n\nFrom one of these pages:\n{best}" if best else "")
