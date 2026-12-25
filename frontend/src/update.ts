/** "A new version is out": finding it, and installing it with one click. */
import { attempt, PHONE } from "./api";
import { mayInstall } from "./may";
import { useStore } from "./store";
import { version } from "../package.json";

export interface Update { version: string; notes: string; step: "new" | "later" | "loading" | "closing"; share: number }
interface Release { tag_name: string; body: string | null; assets: { name: string; browser_download_url: string }[] }

export const VERSION = version;
export const UPDATES = !!window.omni || PHONE;
const PAGE = "https://api.github.com/repos/skibitii/omnihub/releases/latest";
const LATER = "omnihub.later", TRIED = "omnihub.tried";
let apk = "";

export function newer(a: string, b: string): boolean {
  const [x, y] = [a, b].map((v) => v.replace(/^v/, "").split(".").map(Number));
  const i = [0, 1, 2].find((n) => (x[n] || 0) !== (y[n] || 0));
  return i !== undefined && (x[i] || 0) > (y[i] || 0);
}
async function look(): Promise<{ version: string; notes: string } | null> {
  if (window.omni) return window.omni.update("check");
  const n = await import("./device/native");
  await n.open();
  const r = await n.nativeFetch(PAGE, { headers: { Accept: "application/vnd.github+json", "User-Agent": "OmniHub" } });
  if (r.status === 404) return null; // nothing was published yet
  if (!r.ok) throw new Error(`error ${r.status}`);
  const d = (await r.json()) as Release;
  apk = d.assets.find((a) => a.name.endsWith(".apk"))?.browser_download_url ?? "";
  return apk && newer(d.tag_name, VERSION) ? { version: d.tag_name.replace(/^v/, ""), notes: (d.body ?? "").trim().slice(0, 1500) } : null;
}

export const byItself = () => useStore.getState().app?.settings.general.auto_update !== false;
const born = Date.now();
let touched = born, held = "", helper = false;
/** Fetches a found version ahead of time. Then it is in place after quitting, or after leaving the app on a phone. */
async function hold(version: string) {
  if (held === version) return;
  held = version;
  try {
    if (window.omni) await window.omni.update(version ? "hold" : "drop");
    else { const r = await (await import("./device/native")).slow<{ alone: boolean; helper: boolean }>("updateLater", { url: version && apk }); helper = r.alone && r.helper; }
  } catch (e) { console.warn("update", e); held = "?"; } // tried again with the next look
}
async function alone() {
  const { update, app } = useStore.getState();
  if (!update || !app || !["new", "later"].includes(update.step)) return;
  const localOnly = app.settings.general.local_only, on = byItself();
  if (held === "?") return;
  await hold(on && !localOnly ? update.version : "");
  const away = window.omni ? await window.omni.away().catch(() => 0) : (Date.now() - touched) / 1000;
  const working = app.runs.some((r) => ["running", "waiting"].includes(r.status)) || app.approvals.length > 0;
  if (!mayInstall({ on, localOnly, step: update.step, tried: localStorage.getItem(TRIED) === update.version, working, away, phone: PHONE, first: helper && touched === born && Date.now() - born < 60_000 })) return;
  localStorage.setItem(TRIED, update.version); // if it fails, the card stays and the person decides
  await install(true);
}

/** Quiet when it runs by itself. Says what it found when the person asked. */
export async function check(asked = false) {
  const { set, toast, update } = useStore.getState();
  if (update && update.step !== "new" && update.step !== "later") return;
  try {
    const u = await look();
    if (held === "?") held = "";
    if (u) set({ update: { ...u, share: 0, step: !asked && localStorage.getItem(LATER) === u.version ? "later" : "new" } });
    else { set({ update: null }); if (asked) toast("You have the newest version."); }
  } catch (e) { console.warn("update", e); if (asked) toast("Could not look for updates. Check your internet connection and try again.", "error"); }
}
export function later() {
  const { set, update } = useStore.getState();
  if (!update) return;
  localStorage.setItem(LATER, update.version);
  set({ update: { ...update, step: "later" } });
}
/** The updater's own messages are written for programmers. */
const plain = (e: unknown) => {
  const t = e instanceof Error ? e.message : String(e);
  return /net::|ENOTFOUND|ECONN|ETIMEDOUT|Unable to resolve|timeout|timed out|failed to connect|connection|software caused/i.test(t) ? "The update could not be downloaded. Check your internet connection and try again."
    : /sha512|checksum|cut off|end of stream/i.test(t) ? "The download was cut off. Try it again." : /ENOSPC|space/i.test(t) ? "There is not enough free space for the update."
    : window.omni ? "The update could not be installed. Try it again." : t;
};
export async function install(quiet = false) {
  const { set, update } = useStore.getState();
  if (!update) return;
  const step = (step: Update["step"], share = 0) => set({ update: { ...update, step, share } });
  step("loading");
  const progress = (share: number) => step(share < 1 ? "loading" : "closing", share);
  let done: unknown;
  if (window.omni) { window.omni.onUpdate(progress); done = await attempt(window.omni.update("get", quiet).then(() => true, (e) => { throw new Error(plain(e)); })); }
  else {
    const n = await import("./device/native");
    const stop = n.listen((kind, v) => { if (kind === "update") progress(v as number); if (kind === "installed") step("new"); });
    done = await attempt(n.slow("update", { url: apk }).catch((e) => { throw new Error(plain(e)); }));
    if (!done) stop();
  }
  if (!done) step("new");
}

/** Looks a moment after the start and then every six hours, unless the person wants nothing to leave this device. */
export function watch(): () => void {
  if (!UPDATES) return () => {};
  const go = () => { if (!useStore.getState().app?.settings.general.local_only) void check(); };
  const first = setTimeout(go, 8000), every = setInterval(go, 6 * 3600_000), own = setInterval(() => void alone(), 5_000);
  const touch = () => { touched = Date.now(); }, kinds = ["pointerdown", "keydown", "wheel"] as const;
  kinds.forEach((k) => addEventListener(k, touch, { passive: true }));
  return () => { clearTimeout(first); clearInterval(every); clearInterval(own); kinds.forEach((k) => removeEventListener(k, touch)); };
}
