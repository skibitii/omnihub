import { useStore, type ServerEvent } from "./store";
import type { AppFile, AppState, Artifact, Message, Permission, Provider, Run, Settings, Thread, ThreadConfig } from "./types";

export interface Bridge {
  url: string; token: string; desktop: true;
  pickFolder(): Promise<string | null>; pickFile(kind: "gguf" | "import"): Promise<string | null>; reveal(path: string): void;
  overlay(cmd: "show" | "peek" | "hide" | "toggle"): void; focusMain(): void; hotkeys(): Promise<Record<string, boolean>>; reloadHotkeys(): void;
  restart(): void; computer(active: boolean, agent?: boolean, screen?: number[]): void;
  shown(): Promise<boolean>; onShown(fn: (on: boolean) => void): void; hush(on: boolean): void; onHush(fn: (on: boolean) => void): void; background(stay: boolean, startup: boolean): void; awake(how: "" | "pc" | "screen"): void; notice(title: string, text: string): void;
  away(): Promise<number>; update(what: "check" | "get" | "hold" | "drop", quiet?: boolean): Promise<{ version: string; notes: string } | null>; onUpdate(fn: (share: number) => void): void;
  sent(): void; stage(show: boolean, pointer?: boolean): void; onPointer(fn: (x: number, y: number) => void): void;
  overlaySize(w: number, h: number): void; clickThrough(on: boolean): void; onOverlayFocus(fn: () => void): void;
}
declare global { interface Window { omni?: Bridge } }

/** Inside the Android app the interface comes from the phone itself, so the PC's address has to be paired. */
export const PHONE = location.host === "app.local";
const PARTS = new URLSearchParams(location.search);
/** Omni Agent's text box, and the see-through layer it draws on, are windows of their own. */
export const OVERLAY = PARTS.has("overlay"), STAGE = PARTS.has("stage");
const KEY = "omnihub.pair";
interface Conn { url: string; token: string }

/** The Android app can work by itself, or be the remote of a PC. */
const PLACE = "omnihub.place";
export const HERE = PHONE && localStorage.getItem(PLACE) === "here";
export const setPlace = (p: "here" | null) => { if (p) localStorage.setItem(PLACE, p); else localStorage.removeItem(PLACE); location.reload(); };
const engine = () => import("./device/engine");
const native = async () => { const n = await import("./device/native"); await n.open(); return n; };

export const offered = { link: "" };
export const pairLink = () => { const c = connection(); return c ? `omnihub://pair?pair=${c.token}&url=${encodeURIComponent(c.url)}` : ""; };
/** Opens a link of the PC outside the app, for example to download something. */
export const openLink = (path: string) => { const c = connection(); if (c) window.open(c.url + path, "_blank"); };

export function connection(): Conn | null {
  if (window.omni) return window.omni;
  const hash = new URLSearchParams(location.hash.slice(1));
  const token = hash.get("pair");
  if (token) {
    if (PHONE) { // a link opened the app: show it and let the person confirm which PC it is
      offered.link = `${hash.get("url")}/#pair=${token}`;
      history.replaceState(null, "", location.pathname);
      return null;
    }
    savePair({ url: location.origin, token });
    history.replaceState(null, "", location.pathname);
  }
  try { return JSON.parse(localStorage.getItem(KEY) ?? "null") as Conn | null; } catch { return null; }
}
export const savePair = (c: Conn) => localStorage.setItem(KEY, JSON.stringify({ ...c, url: c.url.replace(/\/+$/, "") }));
export const forgetPair = () => { localStorage.removeItem(KEY); location.reload(); };

export async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  if (HERE) return structuredClone(await (await engine()).call(method, path, body)) as T;
  const c = connection();
  if (!c) throw new Error("This device is not paired yet.");
  const r = await fetch(`${c.url}/api${path}`, {
    method, headers: { Authorization: `Bearer ${c.token}`, ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) {
    const detail = await r.json().then((j: { detail?: unknown }) => j.detail, () => null);
    throw new Error(typeof detail === "string" ? detail : `Something went wrong (error ${r.status}).`);
  }
  return r.json() as Promise<T>;
}

const st = useStore.getState;
/** Runs an action and shows any failure as a message. */
export async function attempt<T>(p: Promise<T>, done?: string): Promise<T | null> {
  try { const v = await p; if (done) st().toast(done); return v; } catch (e) { st().toast((e as Error).message, "error"); return null; }
}

export async function loadProviders() {
  st().set({ providersLoading: true });
  const p = await attempt(call<Provider[]>("GET", "/providers"));
  st().set({ providers: p ?? st().providers, providersLoading: false });
}
let looking = false, looked = 0;
/** Notices an AI that was installed or signed in outside OmniHub. Only while none is connected, and without a sign on the screen. */
export async function lookAgain() {
  const s = st();
  if (looking || s.providersLoading || s.phase !== "ready" || !s.providers.length || Date.now() - looked < 8000 || s.providers.some((p) => p.ready && p.id !== "demo")) return;
  looking = true;
  try { s.set({ providers: await call<Provider[]>("GET", "/providers") }); } catch { /* the next look tries again */ }
  looking = false; looked = Date.now();
}
/** For the places where people wait for their AI to appear. */
export function watchProviders() {
  const look = () => void lookAgain(), t = setInterval(() => { if (!document.hidden) look(); }, 15000);
  addEventListener("focus", look); look();
  return () => { removeEventListener("focus", look); clearInterval(t); };
}
export async function openThread(id: string | null) {
  st().set({ threadId: id, drawer: false });
  if (!id) return;
  const [messages, artifacts] = await Promise.all([call<Message[]>("GET", `/threads/${id}/messages`), call<Artifact[]>("GET", `/threads/${id}/artifacts`)]);
  st().set({ messages: { ...st().messages, [id]: messages }, artifacts: { ...st().artifacts, [id]: artifacts } });
}
export const patchThread = (id: string, config: Partial<ThreadConfig>) => attempt(call<Thread>("PATCH", `/threads/${id}`, { config }));
export const saveSettings = (patch: Partial<Settings>) => attempt(call<Settings>("PATCH", "/settings", patch));

export async function send(text: string, images: { media_type: string; data: string }[], config: ThreadConfig, workspace: string | null) {
  let id = st().threadId;
  const device = PHONE && !HERE ? "an Android phone, tablet or laptop paired with this Windows PC" : "";
  config = { ...config, device };
  if (!id) {
    const t = await call<Thread>("POST", "/threads", { title: text.slice(0, 60), config, workspace_id: workspace });
    id = t.id;
    st().set({ threadId: id, messages: { ...st().messages, [id]: [] }, artifacts: { ...st().artifacts, [id]: [] } });
  }
  else if ((st().app?.threads.find((t) => t.id === id)?.config.device ?? "") !== device) await patchThread(id, { device });
  const { run_id } = await call<{ run_id: string }>("POST", `/threads/${id}/send`, { text, images });
  mine.add(run_id);
}

/** Writes to the AIs of another PC of the same person. */
export async function sendFar(text: string, images: { media_type: string; data: string }[], config: ThreadConfig, pc: { id: string; name: string }) {
  let id = st().threadId;
  if (!id) {
    id = (await call<Thread>("POST", "/threads", { title: text.slice(0, 60), config: { ...config, home: { ...pc, kind: "pc" }, place: pc.id }, workspace_id: st().app?.workspaces[0]?.id ?? null })).id;
    st().set({ threadId: id, messages: { ...st().messages, [id]: [] }, artifacts: { ...st().artifacts, [id]: [] } });
  }
  await call("POST", "/far/send", { to: pc.id, thread: id, text, images, title: text.slice(0, 60), config: { mode: config.mode, role: config.role, pipeline: config.pipeline } });
}
/** A finished app that is still on the PC that made it. */
export async function bring(f: AppFile, to: string, thread: string) {
  const r = await attempt(call<{ path: string }>("POST", "/far/file", { to, thread, path: f.path }));
  if (r) await installApp({ path: r.path, name: f.name, workspace_id: null });
}
export const tellFar = (thread: string, what: "answer" | "stop" | "forget", more: object = {}) => attempt(call("POST", `/far/${what}`, { thread, ...more }));

// finished apps --------------------------------------------------------------
export type { AppFile };
const mine = new Set<string>(); // runs started from this window
const title = (f: AppFile) => f.name.replace(/\.(apk|exe|zip)$/, "");

export async function tryApp(f: AppFile) {
  if (HERE) return void attempt(call("POST", "/device/preview", { folder: f.folder, name: title(f), apk: f.path }));
  const r = await attempt(call<{ url: string }>("POST", `/workspaces/${f.workspace_id}/try?path=${encodeURIComponent(f.folder ?? "")}`));
  if (r) st().set({ trying: { url: r.url, name: title(f), path: f.path, workspace: f.workspace_id ?? "" } });
}
export async function installApp(f: { path: string; name: string; workspace_id: string | null }) {
  const name = f.name.replace(/\.(apk|exe|zip)$/, "");
  if (HERE && !f.path.endsWith(".apk")) return void attempt(call("POST", "/device/download", { path: f.path }), `${f.name} is in your Downloads folder.`);
  if (HERE) return void attempt(call("POST", "/device/install", { path: f.path, name }));
  const at = `/workspaces/${f.workspace_id}`, q = `?path=${encodeURIComponent(f.path)}`;
  if (f.path.endsWith(".exe")) return void attempt(call("POST", `${at}/install${q}`), `${name} is on your desktop and in the Start menu.`);
  const l = await attempt(call<{ link: string }>("POST", `${at}/share${q}`));
  if (!l) return;
  if (PHONE) await attempt(native().then((n) => n.slow("installFrom", { url: connection()!.url + l.link, name }))); else openLink(l.link);
}
/** A run that this window started has ended: show or install what it made. */
function finished(run: Run) {
  const s = st().app?.settings.general;
  if (window.omni && mine.has(run.id) && run.kind !== "overlay" && s?.notify !== false && ["done", "error", "awaiting_human"].includes(run.status)) {
    const t = st().app!.threads.find((x) => x.id === run.thread_id)?.title ?? "Your chat";
    window.omni.notice(run.status === "done" ? "Finished" : run.status === "error" ? "It could not finish" : "It needs your answer", t);
  }
  if (run.status !== "done" || !mine.delete(run.id)) return;
  const files = new Map((st().messages[run.thread_id] ?? []).filter((m) => m.run_id === run.id).flatMap((m) => m.parts).flatMap((p) => (p.type === "tool" && p.file ? [[p.file.path, p.file] as const] : [])));
  const seen = run.state.pipeline?.stages.some((s) => s.human); // the person already looked at it and said yes
  for (const f of files.values()) {
    if (seen && f.install === false) { if (f.path.endsWith(PHONE ? ".apk" : ".exe") && (PHONE || window.omni)) void installApp(f); continue; }
    if (f.install === false && f.folder && (HERE || window.omni)) { void tryApp(f); return; }
    if (PHONE && !HERE && f.install !== false && f.path.endsWith(".apk")) void installApp(f);
  }
}
/** Hands a request to Omni Agent. While it works, this is how the user tells it something else. */
export async function tell(text: string, shots: { media_type: string; data: string }[] = []): Promise<string> {
  let said = "";
  if (!shots.length) { // plain wishes need no AI: "open Steam", "volume 30"
    const r = await call<{ done: boolean; say: string; rest: string }>("POST", "/agent/quick", { text }).catch(() => null);
    if (r) { said = r.say; text = r.rest; if (said && !OVERLAY) st().toast(said); if (r.done) return said; }
  }
  const s = st(), a = s.app!;
  const now = a.runs.find((r) => r.status === "running" && r.kind === "overlay");
  if (now && now.thread_id !== s.threadId) await openThread(now.thread_id);
  else if (!now) { // after a while it starts afresh, so old screenshots and old talk do not slow it down
    const t = a.threads.find((x) => x.id === s.threadId);
    if (t?.config.mode !== "overlay" || (OVERLAY && t.updated * 1000 < Date.now() - 30 * 60_000)) s.set({ threadId: null });
  }
  if (s.marks.length) void call("POST", "/agent/clear");
  await send(text, shots, AGENT_CONFIG(), a.workspaces[0]?.id ?? null);
  return said;
}
export const AGENT_CONFIG = (): ThreadConfig => ({ mode: "overlay", role: "omni", model: "auto", effort: "auto", permission: st().app!.settings.general.permission, pipeline: "", team: {} });
export const saveVoice = (p: Partial<Settings["voice"]>) => saveSettings({ voice: { ...st().app!.settings.voice, ...p } });
export const saveAgent = (p: Partial<Settings["agent"]>) => saveSettings({ agent: { ...st().app!.settings.agent, ...p } });
export const stopRun = (id: string) => attempt(call("POST", `/runs/${id}/stop`));
export const killAll = () => attempt(call("POST", "/kill"), HERE ? "Stopped." : "Stopped. Nothing is controlling this computer.");
export const resumeRun = (id: string) => attempt(call("POST", `/runs/${id}/resume`));
export const decide = (run: string, body: { action: string; text?: string; team?: Record<string, string> }) => { mine.add(run); return attempt(call("POST", `/runs/${run}/decision`, body)); };
/** Where people see and limit how much of their ChatGPT plan OmniHub uses. */
export const USAGE = "https://chatgpt.com/settings/usage";
/** Opens the sign-in page in the browser. OmniHub hears about it by itself when it is done. */
export async function signIn(id: string, other = false) {
  const r = await attempt(call<{ url: string }>("POST", `/signin/${id}${other ? "?other=true" : ""}`));
  if (r?.url) window.open(r.url, "_blank");
}
export const answer = (id: string, action: "allow" | "allow_run" | "deny") => attempt(call("POST", `/approvals/${id}`, { action }));

export const PERMISSIONS: { value: Permission; label: string; hint: string }[] = [
  { value: "ask", label: "Ask every step", hint: "You approve each action before it happens" },
  { value: "risky", label: "Ask when risky", hint: HERE ? "Nothing on this device needs asking except installing" : "Reading and workspace edits go ahead. Commands and mouse control ask first" },
  { value: "bypass", label: "Hands-free", hint: HERE ? "Works until it is done, without questions" : "Works until it is done. Only commands that could wipe or break Windows still ask" },
];

function receive(ev: ServerEvent) { if (ev.type === "providers.changed") return void loadProviders(); if (HERE && ev.type === "agent.handover") { st().set({ section: "chats", settings: null }); return void attempt(openThread(ev.thread_id as string)); } st().apply(ev); if (ev.type === "run.update") finished(ev.run as Run); }

let ws: WebSocket | null = null;
let retry = 0;
export async function connect() {
  if (HERE) {
    try {
      const e = await engine();
      st().set({ app: await e.start(receive), phase: "ready" });
      void loadProviders();
    } catch (e) { st().toast((e as Error).message, "error"); }
    return;
  }
  const c = connection();
  if (!c) return st().set({ phase: "pair" });
  try {
    const app = await call<AppState>("GET", "/state");
    st().set({ app });
  } catch {
    if (!window.omni && retry > 3) st().set({ phase: "pair" });
    else if (st().phase === "ready") st().set({ phase: "offline" });
    retry += 1;
    return void setTimeout(connect, Math.min(400 * retry, 4000));
  }
  ws?.close();
  const sock = (ws = new WebSocket(`${c.url.replace(/^http/, "ws")}/ws`));
  sock.onopen = () => sock.send(JSON.stringify({ token: c.token }));
  sock.onmessage = (m) => {
    const ev = JSON.parse(m.data as string) as ServerEvent;
    if (ev.type === "hello") {
      retry = 0;
      st().set({ phase: "ready" });
      const t = st().threadId;
      if (t) void attempt(openThread(t));
      void loadProviders();
    } else if (ev.type === "resync") sock.close();
    else if (ev.type === "agent.handover") { if (window.omni && !OVERLAY && !STAGE) { st().set({ section: "chats", settings: null }); void attempt(openThread(ev.thread_id as string)); window.omni.focusMain(); } }
    else if (ev.type.startsWith("control.")) window.omni?.clickThrough(ev.type === "control.begin");
    else if (ev.type.startsWith("computer.")) { st().apply(ev); if (!OVERLAY && !STAGE) window.omni?.computer(ev.type === "computer.begin", !!ev.agent, ev.screen as number[] | undefined); }
    else receive(ev);
  };
  sock.onclose = () => { if (ws === sock) { st().set({ phase: "offline" }); setTimeout(connect, 600); } };
}
