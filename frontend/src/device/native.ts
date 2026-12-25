/** The Android side of the app (android/src/app/omnihub/remote/OmniActivity.java). */
interface Bridge { call(key: string, what: string, json: string): string; start(key: string, id: number, what: string, json: string): void }
declare global { interface Window { OmniNative?: Bridge; __native?: (id: number, kind: string, value: unknown) => void } }

type Listener = (kind: string, value: unknown) => void;
const waiting = new Map<number, Listener>();
const everyone = new Set<Listener>();
let key = "";
let next = 0;

export interface Allowed { install: boolean; files: boolean | null; notify: boolean; storage: string; version: string; model: string; laptop: boolean;
  /** For Omni Agent. hears: "free" is just talking, "tap" one sentence after a tap. local: the sound stays on the device. sees: it can take pictures of the screen. */
  helper: boolean; mic: boolean; hears: "free" | "tap" | "none"; local: boolean; sees: boolean; form: "phone" | "tablet" | "laptop" }
export interface Installed { name: string; package: string; ok: boolean; cancelled: boolean; error: string }

export async function open(): Promise<void> {
  if (key) return;
  window.__native = (id, kind, value) => { if (id) waiting.get(id)?.(kind, value); else for (const f of everyone) f(kind, value); };
  key = await fetch("/__key", { cache: "no-store" }).then((r) => r.text());
}
export const listen = (f: Listener) => { everyone.add(f); return () => { everyone.delete(f); }; };

export function quick<T>(what: string, args: Record<string, unknown> = {}): T {
  const r = JSON.parse(window.OmniNative!.call(key, what, JSON.stringify(args))) as { ok?: T; error?: string };
  if (r.error !== undefined) throw new Error(r.error);
  return r.ok as T;
}
export const slow = <T>(what: string, args: Record<string, unknown>) => new Promise<T>((yes, no) => {
  const id = ++next;
  waiting.set(id, (kind, value) => { waiting.delete(id); if (kind === "error") no(new Error(String(value))); else yes(value as T); });
  window.OmniNative!.start(key, id, what, JSON.stringify(args));
});

/** Android's own voice typing. */
export const dictate = async () => { await open(); return slow<string>("dictate", {}); };

/** fetch() without the limits a web page has, so any provider and any server on the home network can be reached. */
/** Android slows the timers of a page in the background down to whole seconds, and this one not. */
export const sleep = (ms: number) => slow<void>("sleep", { ms }).catch(() => new Promise<void>((ok) => setTimeout(ok, ms)));
export const nativeFetch: typeof fetch = (input, init) => new Promise((yes, no) => {
  const only = (init as { open?: boolean } | undefined)?.open === true;
  const req = input instanceof Request ? input : null;
  const id = ++next;
  let out: ReadableStreamDefaultController<Uint8Array>;
  let over = false;
  const signal = init?.signal ?? req?.signal;
  const end = () => { over = true; waiting.delete(id); signal?.removeEventListener("abort", stop); };
  const stop = () => {
    if (over) return;
    end(); quick("cancel", { id });
    const e = new DOMException("Stopped", "AbortError");
    try { out.error(e); } catch { /* already closed */ }
    no(e);
  };
  const body = new ReadableStream<Uint8Array>({ start: (c) => { out = c; }, cancel: () => { if (!over) { end(); quick("cancel", { id }); } } });
  waiting.set(id, (kind, value) => {
    if (kind === "head") {
      const h = value as { status: number; headers: Record<string, string> };
      const headers = new Headers();
      for (const [k, v] of Object.entries(h.headers)) if (!/^(content-encoding|transfer-encoding|content-length)$/i.test(k)) headers.set(k, v);
      yes(new Response([204, 304].includes(h.status) ? null : body, { status: h.status, headers }));
    } else if (kind === "data") out.enqueue(Uint8Array.from(atob(value as string), (c) => c.charCodeAt(0)));
    else if (kind === "done") { end(); try { out.close(); } catch { /* the reader left */ } }
    else if (!over) { const e = new TypeError(String(value)); end(); try { out.error(e); } catch { /* already closed */ } no(e); }
  });
  if (signal?.aborted) return stop();
  signal?.addEventListener("abort", stop);
  const headers: Record<string, string> = {};
  new Headers(init?.headers ?? req?.headers).forEach((v, k) => { headers[k] = v; });
  window.OmniNative!.start(key, id, "http", JSON.stringify({ open: only, url: req?.url ?? String(input), method: init?.method ?? req?.method ?? "GET", headers, body: typeof init?.body === "string" ? init.body : null }));
});
