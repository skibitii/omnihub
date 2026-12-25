/** Looks things up on the web quietly, without opening anything. The same as backend/omnihub/web.py. */
import shared from "./defaults.json";
import { nativeFetch } from "./native";

const WALL = new RegExp(shared.wall, "i");
const HEAD = { "User-Agent": "Mozilla/5.0 (compatible; OmniHub; personal assistant)", "Accept-Language": "en,*;q=0.5", Accept: "text/html,application/xhtml+xml,*/*;q=0.8" };
const BLOCK = new Set("P DIV LI TR BR H1 H2 H3 H4 H5 H6 SECTION ARTICLE TABLE UL OL DT DD PRE BLOCKQUOTE MAIN HEADER FIGCAPTION".split(" ")), SKIP = new Set("SCRIPT STYLE NOSCRIPT SVG TEMPLATE IFRAME SELECT NAV FOOTER".split(" "));
interface Got { url: string; status: number; kind: string; text: string }

/** Only the open web. Every address on the way is checked by the Android side. */
async function get(url: string, signal: AbortSignal): Promise<Got> {
  for (let i = 0; i < 8; i++) {
    const r = await nativeFetch(url, { headers: HEAD, signal, open: true } as RequestInit), next = r.headers.get("location");
    if (r.status >= 300 && r.status < 400 && next) { url = new URL(next, url).href; continue; }
    const kind = r.headers.get("content-type") ?? "";
    if (kind && !/html|text|json|xml/.test(kind)) throw new Error(`This is a file (${kind.split(";")[0]}), not a page.`);
    const reader = r.body?.getReader(), parts: Uint8Array[] = [];
    for (let size = 0; reader && size < 3_000_000; ) { const { done, value } = await reader.read(); if (done) break; parts.push(value); size += value.length; }
    void reader?.cancel().catch(() => undefined);
    return { url, status: r.status, kind, text: await new Blob(parts as BlobPart[]).text() };
  }
  throw new Error("The page keeps sending the reader somewhere else.");
}
/** The readable text of a page. Nothing in it is run or loaded. */
export function readable(html: string): { title: string; text: string } {
  const page = new DOMParser().parseFromString(html, "text/html"), out: string[] = [];
  const walk = (n: Node) => {
    if (n.nodeType === 3) return void out.push(n.nodeValue!.replace(/\s+/g, " "));
    if (n.nodeType !== 1 && n.nodeType !== 9 || SKIP.has(n.nodeName.toUpperCase())) return;
    const own = BLOCK.has(n.nodeName);
    if (own) out.push("\n"); else if (/^T[DH]$/.test(n.nodeName)) out.push(" | ");
    n.childNodes.forEach(walk);
    if (own) out.push("\n");
  };
  if (page.body) walk(page.body);
  return { title: page.title.replace(/\s+/g, " ").trim(), text: out.join("").replace(/[ \t\r\f\v\xa0]+/g, " ").replace(/\s*\n\s*/g, "\n").trim() };
}
/** Only the parts of a long text that have these words, with what stands next to them. */
export function around(text: string, find: string, most: number): string {
  if (find) {
    const parts = text.split("\n"), want = find.toLowerCase().split(/\s+/).filter(Boolean), score = parts.map((s) => want.filter((w) => s.toLowerCase().includes(w)).length), need = Math.max(0, ...score);
    if (need) { const keep = new Set<number>(); score.forEach((n, i) => { if (n === need) for (let j = Math.max(0, i - 1); j < Math.min(parts.length, i + 3); j++) keep.add(j); }); text = [...keep].sort((a, b) => a - b).map((i) => parts[i]).join("\n"); }
  }
  return text.slice(0, most) + (text.length > most ? "\n[there is more, use find]" : "");
}
function limit(signal: AbortSignal, ms: number) { const c = new AbortController(), t = setTimeout(() => c.abort(), ms); signal.addEventListener("abort", () => { clearTimeout(t); c.abort(); }, { once: true }); if (signal.aborted) c.abort(); return c.signal; }

export async function read(url: string, find: string, signal: AbortSignal, most = 7000): Promise<string> {
  const got = await get(/^https?:/i.test(url) ? url : `https://${url}`, limit(signal, 15000));
  if (got.status === 404 || got.status === 410) throw new Error("This page does not exist.");
  const html = !got.kind || got.kind.includes("html"), { title, text } = html ? readable(got.text) : { title: "", text: got.text };
  if (got.status >= 400 || (html && (WALL.test(text.slice(0, 600)) || text.length < 80))) throw new Error(`${new URL(got.url).hostname} does not let programs read this page. Try another result, or open it for the user with open_url and read it with read_screen.`);
  return `${title}\n${got.url}\n\n${around(text, find, most)}`.trim();
}
async function search(query: string, signal: AbortSignal): Promise<{ title: string; url: string; text: string }[]> {
  const q = encodeURIComponent(query), trim = (s?: string | null) => (s ?? "").replace(/\s+/g, " ").trim();
  try {
    const r = await get(`https://html.duckduckgo.com/html/?q=${q}`, limit(signal, 10000));
    const found = [...new DOMParser().parseFromString(r.text, "text/html").querySelectorAll("a.result__a")].map((a) => {
      const to = new URL(a.getAttribute("href") ?? "", "https://duckduckgo.com");
      return { title: trim(a.textContent), url: to.searchParams.get("uddg") ?? to.href, text: trim(a.closest(".result")?.querySelector(".result__snippet")?.textContent) };
    }).filter((x) => !x.url.includes("duckduckgo.com/y.js"));
    if (r.status === 200 && found.length) return found.slice(0, 8);
  } catch (e) { if (signal.aborted) throw e; }
  try {
    const r = await get(`https://www.bing.com/search?format=rss&q=${q}`, limit(signal, 10000));
    return [...new DOMParser().parseFromString(r.text, "text/xml").querySelectorAll("item")].slice(0, 8).map((i) => ({ title: trim(i.querySelector("title")?.textContent), url: trim(i.querySelector("link")?.textContent), text: trim(i.querySelector("description")?.textContent) }));
  } catch (e) { if (signal.aborted) throw e; return []; }
}
/** The results, and the text of the best page along with them, which often saves a second step. */
export async function lookUp(query: string, signal: AbortSignal): Promise<string> {
  const found = await search(query, signal);
  if (!found.length) throw new Error("The search gave no results. Try other words, or open the search in the user's browser with open_url.");
  const pages = await Promise.all(found.slice(0, 2).map((x) => read(x.url, "", limit(signal, 6000), 200_000).then((t) => around(t, query, 2500)).catch(() => "")));
  const best = pages.find((p) => p.length > 300);
  return found.map((x, i) => `${i + 1}. ${x.title}\n   ${x.url}\n   ${x.text.slice(0, 300)}`).join("\n") + (best ? `\n\nFrom one of these pages:\n${best}` : "");
}
