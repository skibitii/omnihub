/** Plugins on Android: online services with MCP (https://modelcontextprotocol.io), over HTTP. Same behaviour as backend/omnihub/mcp_client.py.
 *  Sign-ins happen on the service's own page and are kept encrypted on this device. */
import type { McpServer } from "../types";
import shared from "./defaults.json";
import { nativeFetch, quick, slow } from "./native";

type Json = Record<string, unknown>;
interface Conf { id: string; name: string; transport: "http"; url: string; enabled: boolean; sign?: "browser" }
interface Tool { name: string; title?: string; description?: string; inputSchema: Json; annotations?: { readOnlyHint?: boolean } }
interface Client { client_id: string; client_secret?: string; token_endpoint_auth_method?: string }
interface Sign { token: string; client: Client; resource: string; access: string; refresh: string; until: number }
interface Live { state: string; error: string; tools: Tool[]; session: string; version: string; ready: Promise<void>; run: number }
export interface PluginTool { name: string; title: string; description: string; schema: Json; risk: string; plugin: true }

const FILE = "plugins.json", BACK = "/plugin/back", VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26"], MANY = 40;
let confs: Conf[] | null = null, changed = () => undefined as void, idle = () => undefined as void, count = 0;
const live = new Map<string, Live>();
const secret = (id: string): { headers?: Record<string, string>; sign?: Sign } => { try { return JSON.parse(quick<string>("secret", { name: `mcp:${id}` }) || "{}"); } catch { return {}; } };
const keepSecret = (id: string, v: unknown) => quick("setSecret", { name: `mcp:${id}`, value: v ? JSON.stringify(v) : "" });
const all = () => (confs ??= JSON.parse(quick<string>("load", { name: FILE }) || "[]") as Conf[]);
const store = (next: Conf[]) => { confs = next; quick("save", { name: FILE, text: JSON.stringify(next) }); changed(); };
const b64 = (a: Uint8Array) => btoa(String.fromCharCode(...a)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const form = { "Content-Type": "application/x-www-form-urlencoded", Accept: "application/json" };
class SignIn extends Error {}
const HELLO = { method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json, text/event-stream" },
  body: JSON.stringify({ jsonrpc: "2.0", id: 0, method: "initialize", params: { protocolVersion: VERSIONS[0], capabilities: {}, clientInfo: { name: "OmniHub", version: "1" } } }) };

export const gallery = () => ({ groups: shared.plugins.groups.slice(0, -1), plugins: shared.plugins.list.filter((p) => p.transport === "http"), node: false });
export const list = (): McpServer[] => all().map((c) => {
  const l = live.get(c.id);
  return { ...c, state: !c.enabled ? "off" : l?.state ?? "connecting", error: l?.error ?? "", tools: (l?.tools ?? []).map((t) => ({ name: t.name, description: t.description ?? "" })), env_keys: [], header_keys: Object.keys(secret(c.id).headers ?? {}) };
});

// the protocol ---------------------------------------------------------------------
async function post(c: Conf, l: Live, message: Json, signal?: AbortSignal): Promise<unknown> {
  const s = secret(c.id), head = async (fresh = ""): Promise<Record<string, string>> => ({ "Content-Type": "application/json", Accept: "application/json, text/event-stream", ...s.headers,
    ...(c.sign ? { Authorization: `Bearer ${await access(c, fresh)}` } : {}), ...(l.session ? { "Mcp-Session-Id": l.session } : {}), ...(l.version ? { "MCP-Protocol-Version": l.version } : {}) });
  const send = async (fresh = "") => nativeFetch(c.url, { method: "POST", headers: await head(fresh), body: JSON.stringify({ jsonrpc: "2.0", ...message }), signal });
  let r = await send();
  if (r.status === 401 && c.sign) r = await send(secret(c.id).sign?.access ?? "none"); // the short-lived pass ran out early
  if (r.status === 401 && c.sign) throw new SignIn(`${c.name} wants you to sign in again.`);
  if (r.status === 401 || r.status === 403) throw new Error(`${c.name} does not accept the access key.`);
  if (r.status === 404 && l.session) throw new Error("gone");
  if (!r.ok) throw new Error(`${c.name} answered with an error (${r.status}).`);
  l.session = r.headers.get("mcp-session-id") ?? l.session;
  if (message.id === undefined) return void r.body?.cancel();
  const take = (m: { id?: unknown; result?: unknown; error?: { message?: string } }) => { if (m.error) throw new Error(m.error.message ?? "The plugin reported an error."); return m.result; };
  if (!/event-stream/.test(r.headers.get("content-type") ?? "")) return take(await r.json());
  const reader = r.body!.pipeThrough(new TextDecoderStream() as unknown as ReadableWritablePair<string, Uint8Array>).getReader();
  for (let text = ""; ; ) {
    const { done, value } = await reader.read();
    text = (text + (value ?? "")).replace(/\r\n?/g, "\n");
    const parts = text.split("\n\n");
    text = done ? "" : parts.pop()!;
    for (const p of parts) {
      const data = p.split("\n").filter((x) => x.startsWith("data:")).map((x) => x.slice(5).trimStart()).join("\n");
      if (!data) continue;
      const m = JSON.parse(data) as { id?: unknown; method?: string };
      if (m.id === message.id && !m.method) { void reader.cancel(); return take(m); }
    }
    if (done) throw new Error(`${c.name} did not finish its answer.`);
  }
}
async function hello(c: Conf, l: Live) {
  l.session = ""; l.version = "";
  const r = (await post(c, l, { id: ++count, method: "initialize", params: { protocolVersion: VERSIONS[0], capabilities: {}, clientInfo: { name: "OmniHub", version: "1" } } })) as { protocolVersion: string };
  if (!VERSIONS.includes(r.protocolVersion)) throw new Error(`${c.name} speaks a version of the plugin language that OmniHub does not know.`);
  l.version = r.protocolVersion;
  await post(c, l, { method: "notifications/initialized" });
}
const inTime = <T,>(p: Promise<T>, ms: number, text: string) => new Promise<T>((yes, no) => { const t = setTimeout(() => no(new Error(text)), ms); p.then(yes, no).finally(() => clearTimeout(t)); });

function connect(c: Conf, signing = false) {
  const l: Live = { state: "connecting", error: "", tools: [], session: "", version: "", ready: Promise.resolve(), run: ++count };
  live.set(c.id, l);
  const mine = () => live.get(c.id)?.run === l.run;
  l.ready = (async () => {
    try {
      if (c.sign && signing) { l.state = "signing"; changed(); await begin(c); l.state = "connecting"; if (mine()) changed(); }
      else if (c.sign && !secret(c.id).sign) throw new SignIn("");
      await inTime(hello(c, l), 30000, `${c.name} did not answer in time.`);
      let cursor: string | undefined;
      do {
        const r = (await inTime(post(c, l, { id: ++count, method: "tools/list", params: cursor ? { cursor } : {} }), 30000, `${c.name} did not answer in time.`)) as { tools: Tool[]; nextCursor?: string };
        l.tools.push(...r.tools); cursor = r.nextCursor;
      } while (cursor && l.tools.length < 500);
      l.state = "ready";
    } catch (e) {
      const text = e instanceof Error ? e.message : String(e);
      l.state = e instanceof SignIn || text === "replaced" ? "signin" : "error"; l.error = l.state === "error" ? text : "";
    }
    if (mine()) changed();
  })();
}

/** Brings the saved plugins to life. */
export function start(onChange: () => void, whenIdle: () => void) { changed = onChange; idle = whenIdle; for (const c of all()) if (c.enabled) connect(c); }
export async function add(b: Json) {
  const url = String(b.url ?? "").trim();
  if (b.transport !== "http" || !/^https?:\/\//.test(url)) throw new Error("Only plugins with a web address work on Android.");
  const own = !!b.headers && Object.keys(b.headers).length > 0;
  // An address of the user's own: does it want a sign-in?
  const sign = !own && (b.sign === "browser" || (await inTime(nativeFetch(url, HELLO), 10000, "").then((r) => { void r.body?.cancel(); return r.status === 401; }, () => false)));
  const c: Conf = { id: `mcp_${b64(crypto.getRandomValues(new Uint8Array(8)))}`, name: String(b.name).slice(0, 60), transport: "http", url, enabled: true, ...(sign ? { sign: "browser" as const } : {}) };
  if (own) keepSecret(c.id, { headers: b.headers });
  store([...all(), c]); connect(c, !!c.sign); changed();
  return { id: c.id };
}
export function turn(id: string, enabled: boolean) {
  store(all().map((c) => (c.id === id ? { ...c, enabled } : c)));
  const c = all().find((x) => x.id === id);
  if (c && enabled) connect(c); else live.delete(id);
  changed();
}
export function again(id: string) { const c = all().find((x) => x.id === id); if (c) { connect(c, !!c.sign); changed(); } }
export function remove(id: string) { live.delete(id); keepSecret(id, null); store(all().filter((c) => c.id !== id)); }

/** The online plugins, for the person's other devices. Keys and sign-ins are not among it. */
export const plugs = () => all().map((c) => ({ name: c.name, transport: "http" as const, url: c.url, sign: c.sign ?? "" }));
export function setPlugs(want: { name: string; url: string; sign: string }[], begin: boolean) {
  for (const c of all()) if (!want.some((p) => p.url === c.url)) remove(c.id);
  const fresh = want.filter((p) => !all().some((c) => c.url === p.url)).map((p): Conf => ({ id: `mcp_${b64(crypto.getRandomValues(new Uint8Array(8)))}`, name: String(p.name).slice(0, 60), transport: "http", url: p.url, enabled: begin, ...(p.sign ? { sign: "browser" as const } : {}) }));
  if (!fresh.length) return;
  store([...all(), ...fresh]);
  if (begin) fresh.forEach((c) => connect(c));
  changed();
}

// signing in, on the service's own page ----------------------------------------------
const safe = (u: unknown): string => { const x = new URL(String(u)); if (x.protocol !== "https:" && x.hostname !== "127.0.0.1") throw new Error("This service's sign-in is not secure, so nothing was connected."); return x.href; };
const fetchJson = async (url: string): Promise<Json | null> => { try { const r = await nativeFetch(safe(url), { headers: { Accept: "application/json" } }); return r.ok ? ((await r.json()) as Json) : null; } catch { return null; } };
async function trade(token: string, client: Client, body: Record<string, string>): Promise<Json> {
  const basic = client.client_secret && client.token_endpoint_auth_method !== "client_secret_post";
  const r = await nativeFetch(token, { method: "POST", headers: { ...form, ...(basic ? { Authorization: `Basic ${btoa(`${encodeURIComponent(client.client_id)}:${encodeURIComponent(client.client_secret!)}`)}` } : {}) },
    body: new URLSearchParams({ ...body, ...(basic ? {} : { client_id: client.client_id }), ...(client.client_secret && !basic ? { client_secret: client.client_secret } : {}) }).toString() });
  const got = (await r.json().catch(() => ({}))) as Json;
  if (r.ok && got.access_token) return got;
  if (r.status >= 500) throw new Error("The sign-in has a problem right now. Try again in a minute.");
  throw new SignIn("");
}
async function begin(c: Conf) {
  const u = new URL(c.url);
  const first = await nativeFetch(c.url, HELLO);
  void first.body?.cancel();
  const ask = first.headers.get("www-authenticate") ?? "", part = (k: string) => new RegExp(`${k}="?([^",]+)"?`).exec(ask)?.[1];
  const path = u.pathname.replace(/\/$/, ""), about = "/.well-known/oauth-protected-resource";
  let info: Json | null = null;
  for (const at of [part("resource_metadata"), `${u.origin}${about}${path}`, `${u.origin}${about}`]) if (at && (info = await fetchJson(at))) break;
  const resource = String(info?.resource ?? c.url);
  if (new URL(resource).origin !== u.origin) throw new Error("This service's sign-in belongs to another address, so nothing was connected.");
  const issuer = String((info?.authorization_servers as string[] | undefined)?.[0] ?? u.origin), i = new URL(issuer), p = i.pathname.replace(/\/$/, "");
  let m: Json | null = null;
  for (const at of [`${i.origin}/.well-known/oauth-authorization-server${p}`, `${i.origin}/.well-known/openid-configuration${p}`, `${issuer.replace(/\/$/, "")}/.well-known/openid-configuration`]) if ((m = await fetchJson(at))) break;
  if (!m?.registration_endpoint || !(m.code_challenge_methods_supported as string[] | undefined)?.includes("S256")) throw new Error(`${c.name} does not let new apps sign in by themselves.`);
  const authorize = safe(m.authorization_endpoint), token = safe(m.token_endpoint);
  const { port, ticket } = quick<{ port: number; ticket: string }>("signin", { path: BACK }), redirect = `http://127.0.0.1:${port}${BACK}`;
  const ways = (m.token_endpoint_auth_methods_supported as string[] | undefined) ?? ["client_secret_basic"], way = ["none", "client_secret_post", "client_secret_basic"].find((x) => ways.includes(x)) ?? "none";
  const scope = part("scope") ?? ((info?.scopes_supported as string[] | undefined) ?? []).join(" ");
  const made = await nativeFetch(safe(m.registration_endpoint), { method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ client_name: "OmniHub", redirect_uris: [redirect], grant_types: ["authorization_code", "refresh_token"], response_types: ["code"], token_endpoint_auth_method: way, ...(scope ? { scope } : {}) }) });
  const client = (await made.json().catch(() => ({}))) as Client;
  if (!made.ok || !client.client_id) throw new Error(`${c.name} did not let OmniHub sign in.`);
  const verifier = b64(crypto.getRandomValues(new Uint8Array(48))), url = new URL(authorize);
  for (const [k, v] of Object.entries({ response_type: "code", client_id: client.client_id, redirect_uri: redirect, state: ticket, code_challenge: quick<string>("sha256", { text: verifier }), code_challenge_method: "S256", resource, ...(scope ? { scope } : {}) })) url.searchParams.set(k, v);
  const coming = slow<string>("signedIn", {});
  quick("working", { on: true }); // Android may otherwise pause OmniHub while the browser is in front
  try {
    quick("browse", { url: url.href });
    const back = new URLSearchParams(await coming);
    if (back.get("state") !== ticket || (back.get("iss") && back.get("iss") !== m.issuer)) throw new Error("The sign-in could not be verified, so nothing was connected. Try it again.");
    if (!back.get("code")) throw new SignIn("");
    keepGot(c.id, { token, client, resource, access: "", refresh: "", until: 0 }, await trade(token, client, { grant_type: "authorization_code", code: back.get("code")!, code_verifier: verifier, redirect_uri: redirect, resource }));
  } finally { idle(); }
}
function keepGot(id: string, s: Sign, got: Json): string {
  if (!all().some((c) => c.id === id)) throw new Error("replaced"); // it was removed meanwhile
  const next = { ...s, access: String(got.access_token), refresh: String(got.refresh_token ?? s.refresh), until: Date.now() / 1000 + Number(got.expires_in ?? 3600) };
  keepSecret(id, { ...secret(id), sign: next });
  return next.access;
}
const renewing = new Map<string, Promise<string>>();
async function access(c: Conf, refused = ""): Promise<string> {
  const now = renewing.get(c.id); if (now) return now;
  const s = secret(c.id).sign;
  if (!s) throw new SignIn(`Sign in to ${c.name} first, in Settings, under Plugins.`);
  if (s.access !== refused && (s.until > Date.now() / 1000 + 60 || !s.refresh)) return s.access;
  if (!s.refresh) throw new SignIn(`${c.name} wants you to sign in again, in Settings, under Plugins.`);
  const p = trade(s.token, s.client, { grant_type: "refresh_token", refresh_token: s.refresh, resource: s.resource }).then((got) => keepGot(c.id, s, got)).finally(() => renewing.delete(c.id));
  renewing.set(c.id, p);
  return p;
}

// what the AIs see -------------------------------------------------------------------
const words = (t: string) => new Set((t.replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase().match(/[a-z0-9]+/g) ?? []).filter((w) => w.length > 2).map((w) => w.replace(/s+$/, "")));
const both = (a: Set<string>, b: Set<string>) => [...a].filter((x) => b.has(x)).length;
const LASTING = new Set(shared.plugins.lasting);
/** Cannot be taken back, or costs money. The person is asked, even when everything else runs by itself. */
export const lasting = (t: PluginTool) => t.risk !== "read" && both(words(t.name.split("__").slice(2).join("__")), LASTING) > 0;
const tag = (n: string) => n.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 20) || "server";
const from = new Map<string, { c: Conf; tool: string }>();

/** Everything the plugins can do. With a lot of them, two tools that look the others up. */
export async function tools(): Promise<{ show: PluginTool[]; find: (name: string) => PluginTool | undefined }> {
  const on = all().filter((c) => c.enabled);
  await Promise.race([Promise.all(on.filter((c) => live.get(c.id)?.state === "connecting").map((c) => live.get(c.id)!.ready)), new Promise((ok) => setTimeout(ok, 6000))]);
  from.clear();
  const every: PluginTool[] = [];
  for (const c of on) {
    const l = live.get(c.id);
    if (l?.state !== "ready") continue;
    for (const t of l.tools) {
      const name = `mcp__${tag(c.name)}__${t.name}`.replace(/[^\w-]/g, "_").slice(0, 64);
      if (from.has(name)) continue;
      from.set(name, { c, tool: t.name });
      every.push({ name, title: `${c.name}: ${t.title ?? t.name}`, description: t.description ?? t.name, schema: t.inputSchema, risk: t.annotations?.readOnlyHint ? "read" : "exec", plugin: true });
    }
  }
  const find = (name: string) => every.find((t) => t.name === name);
  if (every.length <= MANY) return { show: every, find };
  const T = { type: "string" }, spec = (name: string, title: string, description: string, properties: Json) => ({ name, title, description, risk: "read", plugin: true as const, schema: { type: "object", properties, required: Object.keys(properties), additionalProperties: false } });
  return { find, show: [
    spec("plugin_find", "Find a plugin tool", `The user has connected ${[...new Set(every.map((t) => t.title.split(": ")[0]))].join(", ")}. Finds the right tool of these services, for example to read or change something there. Quicker and more exact than doing it on the screen.`, { words: { ...T, description: "The service and what should be done, such as: todoist add task" } }),
    spec("plugin_use", "Use a plugin", "Runs a tool that plugin_find has shown.", { name: T, args: { type: "object", description: "As its args describe" } })] };
}
export async function run(name: string, args: Json, signal: AbortSignal, every: (name: string) => PluginTool | undefined): Promise<{ text: string }> {
  if (name === "plugin_find") {
    const want = words(String(args.words)), hits = [...from.keys()].map((n) => every(n)!).map((t) => ({ t, s: 3 * both(want, words(`${t.name} ${t.title}`)) + both(want, words(t.description)) })).filter((x) => x.s).sort((a, b) => b.s - a.s).slice(0, 8);
    return { text: hits.map(({ t }) => `${t.name}\n${t.description.slice(0, 600)}\nargs: ${JSON.stringify(t.schema).slice(0, 3000)}`).join("\n\n") || `Nothing fits. Try other words. Tools: ${[...from.keys()].join(", ").slice(0, 4000)}` };
  }
  const at = from.get(name), l = at && live.get(at.c.id);
  if (!at || !l) throw new Error(`There is no plugin tool called ${String(args.name ?? name)}. Look it up with plugin_find.`);
  const go = () => post(at.c, l, { id: ++count, method: "tools/call", params: { name: at.tool, arguments: args } }, signal) as Promise<{ content?: { type: string; text?: string }[]; isError?: boolean; structuredContent?: unknown }>;
  let r: Awaited<ReturnType<typeof go>>;
  try { r = await go(); } catch (e) {
    if (e instanceof SignIn) { l.state = "signin"; changed(); throw e; }
    if ((e as Error).message !== "gone") throw e;
    await hello(at.c, l); r = await go(); // the service had forgotten this visit
  }
  const text = (r.content ?? []).map((x) => (x.type === "text" ? (x.text ?? "").slice(0, 100_000) : `[${x.type} content]`)).join("\n") || (r.structuredContent ? JSON.stringify(r.structuredContent).slice(0, 100_000) : "(no output)");
  if (r.isError) throw new Error(text);
  return { text };
}
