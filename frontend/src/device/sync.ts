/** The same chats, memories and settings on every device a person signs in on, and backup files. Same behaviour as backend/omnihub/sync.py and drive.py.
 *  It is kept in the hidden folder that Google Drive gives each app inside the person's own account, locked with their passphrase (Locked.java). */
import type { Account, Far as Sent, Artifact, Memory, Message, Settings, Thread } from "../types";
import { nativeFetch, quick, slow } from "./native";
import { bare, joined, mark, OURS, picked, SAME, together, what, type ChatPiece, type Far, type Plug, type Seen, type SettingsPiece } from "./pieces";

const TEST = (import.meta.env.VITE_GOOGLE_TEST as string | undefined) ?? "";
const CLIENT = TEST ? "omni" : ((import.meta.env.VITE_GOOGLE_CLIENT as string | undefined) ?? ""), CLIENT_KEY = TEST ? "x" : ((import.meta.env.VITE_GOOGLE_KEY as string | undefined) ?? "");
const AUTH = TEST ? `${TEST}/auth` : "https://accounts.google.com/o/oauth2/v2/auth", TOKEN = TEST ? `${TEST}/token` : "https://oauth2.googleapis.com/token";
const REVOKE = TEST ? `${TEST}/revoke` : "https://oauth2.googleapis.com/revoke", API = TEST || "https://www.googleapis.com";
const SCOPE = "https://www.googleapis.com/auth/drive.appdata", ROUNDS = 600_000, SHORTEST = 10, SMALL = 4_000_000, ASK = 300_000;

export interface Host {
  settings(): Settings; save(patch: Partial<Settings>): void; memories(): Memory[]; setMemories(list: Memory[]): void; threads(): Thread[]; touched(id: string): number; busy(id: string): boolean;
  messages(id: string): Message[]; artifacts(id: string): Artifact[]; putChat(t: Thread, list: Message[], artifacts: Artifact[], fresh: Message[]): void; dropChat(id: string): void;
  plugs(): Plug[]; setPlugs(list: Plug[], start: boolean): void; keys(ids: string[]): void; push(a: Account): void; idle(): void;
}
interface Saved { on?: boolean; email?: string; last?: number; keys?: boolean; lock?: string; seen?: Seen; pcs?: Record<string, { name: string; v: string }>; out?: Record<string, Out> }
/** What this device sent to a PC. The rules are in backend/omnihub/far.py. */
interface Out { to: string; name: string; thread: string; text: string; state: Sent["state"]; at: number; heard: number; file: string; v?: string; note?: string; question?: Sent["question"] }
interface Lock { v: number; id: string; salt: string; rounds: number; key: string }
interface File { id: string; name: string; createdTime?: string; appProperties?: Record<string, string> }
type Tokens = { refresh?: string; access?: string; until?: number };
class SignedOut extends Error {}
class Wrong extends Error {}

let me = "", devs: File[] = [];
let host: Host, saved: Saved = {}, key = "", stage: Account["state"] = "on", busy = false, error = "", step = "", asked = 0, turn: Promise<unknown> = Promise.resolve();
const said = (e: unknown) => (e instanceof Error ? e.message : String(e));
const b64 = (a: Uint8Array) => btoa(String.fromCharCode(...a));
const random = (n: number) => crypto.getRandomValues(new Uint8Array(n));
const safe = (s: string) => s.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const hex = (n: number) => [...random(n)].map((x) => x.toString(16).padStart(2, "0")).join("");
const version = () => `${String(Date.now()).padStart(13, "0")}-${hex(3)}`;
const store = (change: Partial<Saved>) => { saved = { ...saved, ...change }; quick("save", { name: "sync.json", text: JSON.stringify(saved) }); };
const tokens = (): Tokens => { try { return JSON.parse(quick<string>("secret", { name: "sync" }) || "{}") as Tokens; } catch { return {}; } };
const setTokens = (t: Tokens | null) => quick("setSecret", { name: "sync", value: t ? JSON.stringify(t) : "" });
/** One thing after the other. */
const alone = <T,>(f: () => Promise<T>): Promise<T> => { const p = turn.then(f, f); turn = p.catch(() => undefined); return p; };

export const describe = (): Account => ({ available: !!CLIENT, state: saved.on ? stage : "out", email: saved.email ?? "", last: saved.last ?? 0, keys: !!saved.keys, busy, step, error, folder: "", me, remote: false, pcs: Object.entries(saved.pcs ?? {}).map(([id, p]) => ({ id, name: p.name })),
  far: Object.fromEntries(Object.entries(saved.out ?? {}).sort((a, b) => a[1].at - b[1].at).map(([id, o]) => [o.thread, { id, name: o.name, sent: o.text, state: o.state, text: o.note ?? "", question: o.question }])) });
const push = () => host.push(describe());

// the lock ---------------------------------------------------------------------------
const seal = (k: string, value: unknown, about: string) => slow<string>("seal", { key: k, text: typeof value === "string" ? value : JSON.stringify(value), about });
const unseal = (k: string, data: string, about: string) => slow<string>("unseal", { key: k, data, about }).catch(() => { throw new Wrong("This data could not be opened."); });
async function newLock(words: string, k = b64(random(32)), id = hex(8)): Promise<[string, Lock]> {
  if (words.trim().length < SHORTEST) throw new Error(`Use at least ${SHORTEST} characters. A few words you can remember are best.`);
  const salt = b64(random(16));
  return [k, { v: 1, id, salt, rounds: ROUNDS, key: await seal(await slow<string>("derive", { words, salt, rounds: ROUNDS }), k, "key") }];
}
async function openLock(words: string, lock: Lock): Promise<string> {
  const outer = await slow<string>("derive", { words, salt: lock.salt, rounds: lock.rounds });
  return unseal(outer, lock.key, "key").catch(() => { throw new Error("That passphrase does not fit."); });
}

// Google Drive -----------------------------------------------------------------------
async function trade(form: Record<string, string>): Promise<{ access_token: string; refresh_token?: string; id_token?: string; expires_in?: number; scope?: string }> {
  let r: Response, got: { error?: string; access_token?: string };
  try {
    r = await nativeFetch(TOKEN, { method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" }, body: new URLSearchParams({ ...form, client_id: CLIENT, ...(CLIENT_KEY ? { client_secret: CLIENT_KEY } : {}) }).toString() });
    got = (await r.json()) as typeof got;
  } catch { throw new Error("Google could not be reached. Check the connection."); }
  if (r.ok && got.access_token) return got as { access_token: string };
  if (got.error === "invalid_grant") throw new SignedOut("Google ended the sign-in. Sign in again.");
  throw new Error("Google did not finish the sign-in. Try it again.");
}
let renewing: Promise<string> | null = null;
async function token(refused = ""): Promise<string> {
  if (renewing) return renewing;
  const t = tokens();
  if (!t.refresh) throw new SignedOut("Sign in first.");
  if (t.access && t.access !== refused && (t.until ?? 0) > Date.now() / 1000 + 60) return t.access;
  renewing = trade({ grant_type: "refresh_token", refresh_token: t.refresh }).then((got) => { setTokens({ ...t, access: got.access_token, until: Date.now() / 1000 + (got.expires_in ?? 3600) }); return got.access_token; }).finally(() => { renewing = null; });
  return renewing;
}
async function ask(method: string, url: string, query: Record<string, string> = {}, body?: string, headers: Record<string, string> = {}): Promise<Response> {
  let refused = "";
  for (let i = 0; ; i++) {
    const now = await token(refused);
    let r: Response;
    try { r = await nativeFetch(Object.keys(query).length ? `${url}?${new URLSearchParams(query)}` : url, { method, headers: { ...headers, Authorization: `Bearer ${now}` }, body }); }
    catch { throw new Error("Google Drive could not be reached. It goes on as soon as there is a connection."); }
    if (r.ok || r.status === 404) return r;
    const why = await r.text();
    if (r.status === 401 && !refused) { refused = now; continue; }
    if (why.includes("storageQuotaExceeded")) throw new Error("Your Google Drive is full, so nothing more could be saved there.");
    if (i < 3 && ([429, 500, 502, 503, 504].includes(r.status) || why.includes("ateLimitExceeded"))) { await new Promise((ok) => setTimeout(ok, 1000 * 2 ** i)); continue; }
    if (r.status === 401) throw new SignedOut("Google ended the sign-in. Sign in again.");
    throw new Error(`Google Drive answered with an error (${r.status}).`);
  }
}
async function files(): Promise<File[]> {
  const out: File[] = [];
  for (let page = ""; ; ) {
    const r = (await (await ask("GET", `${API}/drive/v3/files`, { spaces: "appDataFolder", pageSize: "1000", fields: "nextPageToken,files(id,name,createdTime,appProperties)", ...(page ? { pageToken: page } : {}) })).json()) as { files?: File[]; nextPageToken?: string };
    out.push(...(r.files ?? []));
    if (!(page = r.nextPageToken ?? "")) return out;
  }
}
async function read(id: string): Promise<string | null> { const r = await ask("GET", `${API}/drive/v3/files/${id}`, { alt: "media" }); return r.status === 404 ? null : r.text(); }
async function write(name: string, text: string, about: Record<string, string>, id = ""): Promise<string> {
  const meta = JSON.stringify({ appProperties: about, ...(id ? {} : { name, parents: ["appDataFolder"] }) }), url = `${API}/upload/drive/v3/files${id ? `/${id}` : ""}`, method = id ? "PATCH" : "POST";
  let r: Response;
  if (text.length < SMALL) {
    const line = hex(16);
    r = await ask(method, url, { uploadType: "multipart", fields: "id" }, `--${line}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n${meta}\r\n--${line}\r\nContent-Type: text/plain\r\n\r\n${text}\r\n--${line}--`, { "Content-Type": `multipart/related; boundary=${line}` });
  } else {
    r = await ask(method, url, { uploadType: "resumable", fields: "id" }, meta, { "Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": "text/plain" });
    if (r.status !== 404) r = await ask("PUT", r.headers.get("location")!, {}, text, { "Content-Type": "text/plain" });
  }
  return r.status === 404 && id ? write(name, text, about) : ((await r.json()) as { id: string }).id;
}
/** False when somebody else had already removed it. */
const remove = async (id: string) => (await ask("DELETE", `${API}/drive/v3/files/${id}`)).status !== 404;

// signing in and out -----------------------------------------------------------------
export function signIn() {
  if (!CLIENT) throw new Error("This copy of OmniHub is not registered with Google yet.");
  const { port, ticket } = quick<{ port: number; ticket: string }>("signin", { path: "/" }), redirect_uri = `http://127.0.0.1:${port}/`, verifier = safe(b64(random(48)));
  const coming = slow<string>("signedIn", {});
  quick("working", { on: true }); // Android may otherwise pause OmniHub while the browser is in front
  void (async () => {
    try {
      const back = new URLSearchParams(await coming), code = back.get("code");
      if (back.get("state") !== ticket || !code) throw new Error("The sign-in was cancelled.");
      const got = await trade({ grant_type: "authorization_code", code, code_verifier: verifier, redirect_uri });
      if (!got.scope?.split(" ").includes(SCOPE) || !got.refresh_token) throw new Error("OmniHub needs the permission for its own folder in your Google Drive. Sign in again and tick it.");
      let email = "";
      try { email = (JSON.parse(atob((got.id_token ?? "").split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))) as { email?: string }).email ?? ""; } catch { /* it is only shown */ }
      if (saved.email && saved.email !== email) { key = ""; saved = {}; quick("setSecret", { name: "sync-key", value: "" }); } // somebody else's folder: nothing of the last one counts
      setTokens({ refresh: got.refresh_token, access: got.access_token, until: Date.now() / 1000 + (got.expires_in ?? 3600) });
      store({ on: true, email });
      stage = key ? "on" : "locked"; error = "";
      await look();
    } catch (e) { if (said(e) !== "replaced") { error = said(e); push(); } } finally { host.idle(); }
  })();
  quick("browse", { url: `${AUTH}?${new URLSearchParams({ client_id: CLIENT, redirect_uri, response_type: "code", scope: `openid email ${SCOPE}`, state: ticket, code_challenge: quick<string>("sha256", { text: verifier }), code_challenge_method: "S256", access_type: "offline", prompt: "consent select_account" })}` });
  return { url: "" };
}
function failed(e: unknown) { error = said(e); if (e instanceof SignedOut) stage = "again"; }
/** Is there already something in the person's folder? */
export async function look() {
  busy = true; push();
  try { const { lock } = await sorted(); stage = lock ? (key && lock.id === saved.lock ? "on" : "locked") : "new"; error = ""; } catch (e) { failed(e); } finally { busy = false; push(); }
  if (stage === "on") await run();
}
/** The passphrase. The first device chooses it, every other one has to know it. */
export async function unlock(words: string) {
  await alone(async () => {
    let { lock } = await sorted(), k: string;
    if (lock) k = await openLock(words, lock);
    else {
      [k, lock] = await newLock(words);
      await write("key", JSON.stringify(lock), { v: lock.id });
      if ((await sorted()).lock?.id !== lock.id) throw new Error("Another device chose a passphrase at the same moment. Enter that one.");
    }
    opened(k, lock);
  });
  void run();
}
function opened(k: string, lock: Lock) {
  quick("setSecret", { name: "sync-key", value: k });
  key = k; stage = "on"; error = "";
  store({ lock: lock.id, ...(saved.lock === lock.id ? {} : { seen: {} }) }); push();
}
/** Another passphrase for the same data. Devices that are already signed in go on without it. */
export const rename = (words: string) => alone(async () => {
  if (!key) throw new Error("Enter your passphrase first.");
  const old = (await files()).find((f) => f.name === "key"), [, lock] = await newLock(words, key, saved.lock);
  await write("key", JSON.stringify(lock), { v: lock.id }, old?.id);
});
/** For a forgotten passphrase: empties the folder and fills it again from this device. */
export async function restart(words: string) {
  await alone(async () => {
    const [k, lock] = await newLock(words);
    for (const f of await files()) await remove(f.id);
    await write("key", JSON.stringify(lock), { v: lock.id });
    opened(k, lock); store({ seen: {} });
  });
  void run();
}
export async function signOut(erase: boolean) {
  await alone(async () => {
    if (erase) for (const f of await files()) await remove(f.id);
    const t = tokens();
    setTokens(null); quick("setSecret", { name: "sync-key", value: "" });
    key = ""; stage = "on"; error = ""; saved = {}; store({});
    if (t.refresh) await nativeFetch(REVOKE, { method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" }, body: new URLSearchParams({ token: t.refresh }).toString() }).catch(() => undefined); // the person can also end it in their Google account
  });
  push();
}
export function carryKeys(on: boolean) { store({ keys: on }); push(); void run(); }

// what there is to keep, piece by piece ------------------------------------------------
const pick = (s: Settings, k: keyof typeof SAME) => Object.fromEntries((SAME[k] as readonly string[]).map((f) => [f, (s[k] as unknown as Record<string, unknown>)[f]]));
function settings(): SettingsPiece {
  const s = host.settings();
  return { global_rules: s.global_rules, model_rules: s.model_rules, limits: s.limits, endpoints: s.endpoints, roles: bare(s.roles), pipelines: bare(s.pipelines), general: pick(s, "general"), agent: pick(s, "agent"), voice: pick(s, "voice"), plugins: host.plugs() };
}
const keys = (): Record<string, string> => Object.fromEntries(["anthropic", "openai", "gemini", "openrouter", ...host.settings().endpoints.map((e) => e.id)].map((i) => [i, quick<string>("secret", { name: i })]).filter((x) => x[1]));
function marks(withKeys: boolean): Record<string, string> {
  const out: Record<string, string> = { settings: mark(settings()) };
  if (withKeys) out.keys = mark(keys());
  for (const m of host.memories()) out[m.id] = mark([m.title, m.content, !!m.pinned]);
  for (const t of host.threads()) if (host.touched(t.id) || host.messages(t.id).length) out[t.id] = host.busy(t.id) ? "busy" : mark([t.title, t.updated, host.touched(t.id)]);
  return out;
}
function body(id: string): unknown {
  if (id === "settings") return settings();
  if (id === "keys") return keys();
  if (id.startsWith("mem_")) { const m = host.memories().find((x) => x.id === id)!; return { title: m.title, content: m.content, source: m.source, created: m.updated, updated: m.updated, pinned: !!m.pinned }; }
  const t = host.threads().find((x) => x.id === id)!;
  return { thread: { title: t.title, kind: t.kind, config: { home: { id: me, name: "", kind: "android" }, ...t.config }, created: host.messages(id)[0]?.created ?? t.updated, updated: t.updated }, messages: host.messages(id), artifacts: host.artifacts(id) } satisfies ChatPiece;
}
/** Takes over what came from elsewhere. both: it was changed here too. first: this device never saw it. True when this device now knows more than the other. */
function put(id: string, value: unknown, both: boolean, first: boolean, backup = false): boolean {
  if (id === "settings") {
    const join = first || backup, mine = settings();
    if (both && !join) return true; // the latest change was made here
    const n = join ? joined(value as SettingsPiece, mine) : (value as SettingsPiece), s = host.settings();
    const some = (k: keyof typeof SAME) => ({ ...s[k], ...Object.fromEntries(Object.entries(n[k] ?? {}).filter(([f]) => (SAME[k] as readonly string[]).includes(f))) });
    host.save({ global_rules: n.global_rules, model_rules: n.model_rules, limits: { ...s.limits, ...n.limits }, endpoints: n.endpoints, roles: picked(n.roles, s.roles), pipelines: picked(n.pipelines, s.pipelines), general: some("general"), agent: some("agent"), voice: some("voice") } as Partial<Settings>);
    host.setPlugs((n.plugins ?? []).filter((p) => /^https?:\/\//.test(p.url)), !backup); // a backup file never starts a plugin by itself
    return join && mark(settings()) !== mark(value);
  }
  if (id === "keys") {
    const mine = keys(), far = value as Record<string, string>, join = both || first, changed: string[] = [];
    for (const [i, v] of Object.entries(far)) if (mine[i] !== v && /^[\w.-]{1,80}$/.test(i) && typeof v === "string" && !(join && mine[i])) { quick("setSecret", { name: i, value: v }); changed.push(i); }
    if (!join) for (const i of Object.keys(mine)) if (!(i in far)) { quick("setSecret", { name: i, value: "" }); changed.push(i); }
    if (changed.length) host.keys(changed);
    return join && Object.keys(mine).some((i) => mine[i] !== far[i]);
  }
  if (id.startsWith("mem_")) {
    const m = value as Memory, old = host.memories().find((x) => x.id === id);
    if (old && (both || backup) && old.updated >= m.updated) return true;
    host.setMemories([{ id, title: String(m.title), content: String(m.content), pinned: !!m.pinned, source: String(m.source ?? "user"), updated: Number(m.updated) }, ...host.memories().filter((x) => x.id !== id)]);
    return false;
  }
  const { thread: t, messages, artifacts = [] } = value as ChatPiece, old = host.threads().find((x) => x.id === id), allowed = host.settings().general.permission;
  const mine = old ? host.messages(id) : [], arts = old ? host.artifacts(id) : [], { list, fresh, more } = together(id, mine, messages, both);
  const { device: _, place: __, ...config } = t.config;
  if (backup) delete config.home;
  const next: Thread = old ? { ...old, title: both && old.updated >= t.updated ? old.title : t.title, updated: Math.max(old.updated, t.updated) }
    : { id, title: String(t.title).slice(0, 200), kind: t.kind === "room" ? "room" : "chat", workspace_id: "device", updated: t.updated, config: { ...config, model: "auto", team: {}, permission: backup && allowed === "bypass" ? "ask" : allowed } };
  host.putChat(next, list, [...arts, ...artifacts.filter((a) => !arts.some((b) => b.id === a.id)).map((a) => ({ ...a, thread_id: id }))], fresh);
  return more || arts.some((a) => !artifacts.some((b) => b.id === a.id)) || (!!old && both && next.title !== t.title);
}

// keeping everything the same ----------------------------------------------------------
async function sorted(): Promise<{ there: Record<string, Far>; lock: Lock | null }> {
  const there: Record<string, Far> = {}, locks: File[] = [];
  devs = [];
  for (const f of await files()) {
    if (f.name.startsWith("dev_")) devs.push(f);
    if (f.name === "key") { locks.push(f); continue; }
    if (!OURS.test(f.name)) continue;
    const far: Far = { id: f.id, v: f.appProperties?.v ?? "", dead: f.appProperties?.d === "1" }, old = there[f.name] as Far | undefined;
    if (old) await remove(old.v < far.v ? old.id : far.id); // two devices made it at the same moment
    if (!old || old.v < far.v) there[f.name] = far;
  }
  for (const f of locks.sort((a, b) => ((a.createdTime ?? "") + a.id < (b.createdTime ?? "") + b.id ? -1 : 1))) { const raw = await read(f.id); if (raw) return { there, lock: JSON.parse(raw) as Lock }; }
  return { there, lock: null };
}
let running = false;
export async function run() {
  if (!key || running) return;
  running = true;
  await alone(async () => {
    busy = true; error = ""; asked = Date.now(); push();
    try { await once(key); } catch (e) { failed(e); } finally { busy = false; step = ""; push(); }
  }).finally(() => { running = false; });
}
async function once(k: string) {
  const { there, lock } = await sorted();
  if (!lock || lock.id !== saved.lock) { stage = lock ? "locked" : "new"; return; } // started over on another device
  await meet(k);
  const seen: Seen = { ...saved.seen }, here = marks(!!saved.keys), order = (i: string) => (i === "settings" ? 0 : i === "keys" ? 1 : i.startsWith("mem_") ? 2 : 3);
  const todo = [...new Set([...Object.keys(here), ...Object.keys(there), ...Object.keys(seen)])].filter((i) => here[i] !== "busy" && what(i, here, there, seen)).sort((a, b) => order(a) - order(b));
  let broken = 0;
  for (const [n, i] of todo.entries()) {
    const doing = what(i, here, there, seen), far = there[i];
    step = `${n + 1} of ${todo.length}`; if (n % 5 === 0) push();
    let more = doing === "up";
    if (doing === "down" || doing === "both") {
      const raw = await read(far.id);
      if (raw === null) continue;
      try {
        const value: unknown = JSON.parse(await unseal(k, raw, `${i}|${far.v}`));
        if (host.busy(i)) continue;
        more = put(i, value, doing === "both", !(i in seen));
      } catch { broken++; continue; }
      if (i === "keys" && !saved.keys) store({ keys: true });
      seen[i] = [far.v, marks(true)[i] ?? ""];
    } else if (doing === "drop") {
      if (i === "keys") store({ keys: false });
      else if (i.startsWith("mem_")) host.setMemories(host.memories().filter((m) => m.id !== i));
      else if (i.startsWith("thr_")) host.dropChat(i);
      delete seen[i];
    } else if (doing === "bury") { await write(i, "", { v: version(), d: "1" }, far.id); delete seen[i]; } else if (doing === "forget") delete seen[i];
    if (more) {
      const now = marks(true)[i] ?? "", v = version();
      if (now === "busy" || !now) continue;
      await write(i, await seal(k, body(i), `${i}|${v}`), { v, d: "0" }, far?.id);
      seen[i] = [v, now];
    }
    store({ seen: { ...seen } });
  }
  store({ last: Date.now() / 1000 });
  if (broken) error = `${broken} ${broken === 1 ? "thing" : "things"} from another device could not be opened. The rest is up to date.`;
}
function tick() {
  if (!key || !saved.on || stage !== "on" || busy || host.settings().general.local_only) return;
  const now = marks(!!saved.keys), seen = saved.seen ?? {}, changed = Object.entries(now).some(([i, m]) => m !== "busy" && seen[i]?.[1] !== m) || Object.keys(seen).some((i) => !(i in now));
  if (Date.now() - asked > (changed ? (error ? 60_000 : 0) : ASK)) void run();
}
export function start(h: Host) {
  host = h;
  try { saved = JSON.parse(quick<string>("load", { name: "sync.json" }) || "{}") as Saved; } catch { saved = {}; }
  if (saved.on) { key = quick<string>("secret", { name: "sync-key" }); stage = key ? "on" : "locked"; }
  me = quick<string>("load", { name: "me.json" });
  if (!me) quick("save", { name: "me.json", text: (me = hex(6)) });
  setTimeout(tick, 5000); setInterval(tick, 30_000); setInterval(() => void hear(), NEAR);
}

// the AIs of the person's PCs --------------------------------------------------------------
const NEAR = 4000, GIVE_UP = 75_000, SILENT = 200_000, OVER = ["done", "stopped", "interrupted", "error"];
interface Answer { state: string; text?: string; question?: Sent["question"]; name?: string; data?: string }
/** Which PCs take messages. */
async function meet(k: string) {
  const pcs: NonNullable<Saved["pcs"]> = {};
  for (const f of devs.sort((a, b) => (a.createdTime ?? "").localeCompare(b.createdTime ?? ""))) {
    const id = f.name.slice(4), v = f.appProperties?.v ?? "", old = saved.pcs?.[id];
    if (old?.v === v) { pcs[id] = old; continue; }
    const raw = await read(f.id);
    if (raw) try { pcs[id] = { name: String((JSON.parse(await unseal(k, raw, `${f.name}|${v}`)) as { name: string }).name).slice(0, 60), v }; } catch { /* not one of ours */ }
  }
  store({ pcs: Object.fromEntries(new Map(Object.entries(pcs).map((e) => [e[1].name, e] as const)).values()) }); // a PC that was set up anew: only what it is now
}
async function post(to: string, what: object): Promise<[string, string]> {
  if (!key) throw new Error("Sign in first.");
  const id = hex(8), v = hex(6), name = `ask_${id}`;
  return [id, await write(name, await seal(key, { to, from: me, ...what }, `${name}|${v}`), { v, to })];
}
const setOut = (out: Record<string, Out>) => { store({ out }); push(); };
export async function sendFar(to: string, thread: string, text: string, images: { media_type: string; data: string }[], title: string, config: object) {
  const pc = saved.pcs?.[to];
  if (!pc) throw new Error("That PC does not take messages from other devices.");
  if (images.reduce((n, i) => n + i.data.length, 0) > 8_000_000) throw new Error("These pictures are too big to send. Take fewer.");
  const [id, file] = await post(to, { what: "send", thread, text, images, title, config, android: true }), now = Date.now();
  setOut({ ...Object.fromEntries(Object.entries(saved.out ?? {}).filter(([, o]) => o.thread !== thread || !["off", "error"].includes(o.state))), [id]: { to, name: pc.name, thread, text, state: "sending", at: now, heard: now, file } });
}
/** An answer, or stop. */
export async function tellFar(thread: string, what: string, more: object = {}) {
  const found = Object.entries(saved.out ?? {}).findLast(([, o]) => o.thread === thread);
  if (!found) return;
  const [id, o] = found, { [id]: _, ...rest } = saved.out!;
  if (what === "forget" || (what === "stop" && (["off", "error", "lost"].includes(o.state) || (o.state === "sending" && (await remove(o.file)))))) return setOut(rest);
  await post(o.to, { what, thread, ...more });
  setOut({ ...saved.out, [id]: { ...o, state: "working", question: null, note: "" } });
}
let hearing = false;
const letters = async (): Promise<File[]> => ((await (await ask("GET", `${API}/drive/v3/files`, { spaces: "appDataFolder", pageSize: "200", fields: "files(id,name,createdTime,appProperties)", q: `appProperties has { key='to' and value='${me}' }` })).json()) as { files?: File[] }).files ?? [];
async function opened_(f: File): Promise<Answer | null> {
  const raw = await read(f.id);
  try { return raw ? (JSON.parse(await unseal(key, raw, `${f.name}|${f.appProperties?.v ?? ""}`)) as Answer) : null; } catch { return null; }
}
async function hear() {
  const waiting = Object.entries(saved.out ?? {}).filter(([, o]) => !["off", "error"].includes(o.state));
  if (!waiting.length || hearing || !key || stage !== "on") return;
  hearing = true;
  try {
    const all = await letters();
    for (const [id, was] of waiting) {
      const f = all.find((x) => x.name === `ans_${id}`), v = f?.appProperties?.v ?? "";
      let o: Out | null = was;
      if (f && v !== was.v) {
        const a = await opened_(f);
        if (!a) continue;
        o = { ...was, v, heard: Date.now(), state: a.state as Out["state"], note: String(a.text ?? "").slice(0, 600), question: a.question };
        if (OVER.includes(a.state)) { await remove(f.id); await turn; await run(); if (a.state !== "error") o = null; }
      } else if (!f && was.state === "sending" && Date.now() - was.at > GIVE_UP) o = (await remove(was.file)) ? { ...was, state: "off" } : { ...was, state: "working", heard: Date.now() };
      else if (["working", "question"].includes(was.state) && Date.now() - was.heard > SILENT) o = { ...was, state: "lost" };
      if (o === was || !saved.out?.[id]) continue;
      const { [id]: _, ...rest } = saved.out;
      setOut(o ? { ...rest, [id]: o } : rest);
    }
  } catch (e) { if (e instanceof SignedOut) { failed(e); push(); } } finally { hearing = false; }
}
/** Brings a finished app over from the PC that made it. */
export async function bring(to: string, thread: string, path: string) {
  if (!saved.pcs?.[to]) throw new Error("This file is on the PC that made it, and that PC does not take messages from other devices.");
  const [id, file] = await post(to, { what: "file", thread, path }), name = `ans_${id}`;
  let taken = false;
  for (let start = Date.now(), v = ""; ; ) {
    await new Promise((ok) => setTimeout(ok, 3000));
    const f = (await letters()).find((x) => x.name === name), now = f?.appProperties?.v ?? "";
    if (f && now !== v) {
      taken = true; v = now;
      const a = await opened_(f);
      if (a?.state === "error") { await remove(f.id); throw new Error(a.text || "That did not work."); }
      if (a?.state === "file" && a.data) { await remove(f.id); const p = `From my PC/${String(a.name).replace(/[\\/:*?"<>|]/g, "_")}`; quick("bytes", { path: p, data: a.data }); return { path: p }; }
    }
    if (!taken && Date.now() - start > GIVE_UP) { if (await remove(file)) throw new Error("That PC did not answer. It is probably off."); taken = true; }
    if (Date.now() - start > 300_000) throw new Error("That PC stopped answering. Try it again.");
  }
}

// a backup is one file --------------------------------------------------------------------
export async function backup(words: string, withKeys: boolean) {
  const [k, lock] = await newLock(words), items: { id: string; data: string }[] = [];
  for (const i of Object.keys(marks(withKeys))) items.push({ id: i, data: await seal(k, body(i), i) });
  const d = new Date(), two = (n: number) => String(n).padStart(2, "0");
  const name = `OmniHub backup ${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}${two(d.getMinutes())}${two(d.getSeconds())}.omnihub`;
  await slow("keep", { name, text: JSON.stringify({ omnihub: "backup", lock, items }) });
  return { path: `Download/${name}` };
}
export async function restore(words: string, text: string) {
  let d: { omnihub?: string; lock: Lock; items: { id: string; data: string }[] };
  try { d = JSON.parse(text) as typeof d; if (d.omnihub !== "backup" || !Array.isArray(d.items)) throw 0; } catch { throw new Error("This is not an OmniHub backup."); }
  const k = await openLock(words, d.lock), n = { chats: 0, memories: 0 };
  for (const x of d.items) {
    if (!OURS.test(x.id) || host.busy(x.id)) continue;
    put(x.id, JSON.parse(await unseal(k, x.data, x.id)), true, true, true);
    if (x.id.startsWith("thr_")) n.chats++; else if (x.id.startsWith("mem_")) n.memories++;
  }
  return n;
}
