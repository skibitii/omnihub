import { create } from "zustand";
import type { AppState, Approval, Artifact, Mark, Message, Pack, Part, Timer, Provider, Role, Routine, Run, Settings, Thread } from "./types";

import type { Update } from "./update";

export interface Toast { id: number; text: string; level: "info" | "error" }
export interface Pull { model: string; status: string; percent: number | null; done?: boolean; error?: string }
export interface Try { url: string; name: string; path: string; workspace: string }
type Panel = "changes" | "artifacts" | "activity";
export type Section = "agent" | "chats" | "rooms" | "workspaces" | "memory" | "files";
/** The voices OmniHub makes itself. They are downloaded once. */
export interface OwnVoices { ready: boolean; share: number | null; size: number; error: string }
export type SettingsTab = "models" | "team" | "workflows" | "rules" | "plugins" | "computer" | "limits" | "devices" | "data" | "freedom" | "voice" | "helper" | "general";

export interface Store {
  phase: "starting" | "ready" | "offline" | "pair"; app: AppState | null; providers: Provider[]; providersLoading: boolean;
  threadId: string | null; messages: Record<string, Message[]>; artifacts: Record<string, Artifact[]>;
  section: Section; sidebar: boolean; drawer: boolean; panel: Panel | null; settings: SettingsTab | null; flow: string | null; use: string | null;
  hands: "agent" | "user" | null; marks: Mark[]; clicks: { id: number; x: number; y: number }[]; timers: Timer[]; packs: Pack[]; routines: Routine[]; aside: { id: number; text: string } | null; own: OwnVoices | null; update: Update | null;
  toasts: Toast[]; pull: Pull | null; trying: Try | null; installed: string[];
  set: (p: Partial<Store>) => void;
  toast: (text: string, level?: Toast["level"]) => void;
  apply: (ev: ServerEvent) => void;
}
export interface ServerEvent { type: string; [k: string]: unknown }

const upsert = <T extends { id: string }>(list: T[], item: T, front = false) =>
  list.some((x) => x.id === item.id) ? list.map((x) => (x.id === item.id ? { ...x, ...item } : x)) : front ? [item, ...list] : [...list, item];

let toastId = 0;

export const useStore = create<Store>((set, get) => {
  const app = (fn: (a: AppState) => Partial<AppState>) => set((s) => (s.app ? { app: { ...s.app, ...fn(s.app) } } : {}));
  const message = (id: string, thread: string, fn: (m: Message) => Message) => set((s) => {
    const list = s.messages[thread];
    return list ? { messages: { ...s.messages, [thread]: list.map((m) => (m.id === id ? fn(m) : m)) } } : {};
  });
  return {
    phase: "starting", app: null, providers: [], providersLoading: true, threadId: null, messages: {}, artifacts: {},
    section: "chats", sidebar: true, drawer: false, panel: null, settings: null, flow: null, use: null, hands: null, marks: [], clicks: [], timers: [], packs: [], routines: [], aside: null, own: null, update: null, toasts: [], pull: null, trying: null, installed: [],
    set,
    toast: (text, level = "info") => {
      const id = ++toastId;
      set((s) => ({ toasts: [...s.toasts.slice(-3), { id, text, level }] }));
      setTimeout(() => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })), level === "error" ? 9000 : 4500);
    },
    apply: (ev) => {
      const thread = ev.thread_id as string;
      switch (ev.type) {
        case "message.new": {
          const m = ev.message as Message;
          set((s) => (s.messages[m.thread_id] ? { messages: { ...s.messages, [m.thread_id]: upsert(s.messages[m.thread_id], m) } } : {}));
          break;
        }
        case "message.delta":
          message(ev.id as string, thread, (m) => {
            const kind = ev.kind as "text" | "reasoning";
            const last = m.parts.at(-1);
            const parts: Part[] = last?.type === kind
              ? [...m.parts.slice(0, -1), { type: kind, text: last.text + (ev.text as string) }]
              : [...m.parts, { type: kind, text: ev.text as string }];
            return { ...m, parts };
          });
          break;
        case "message.part":
          message(ev.id as string, thread, (m) => {
            const part = ev.part as Part;
            const i = part.type === "tool" ? m.parts.findIndex((p) => p.type === "tool" && p.id === part.id) : -1;
            return { ...m, parts: i < 0 ? [...m.parts, part] : m.parts.map((p, n) => (n === i ? part : p)) };
          });
          break;
        case "message.update": message(ev.id as string, thread, (m) => ({ ...m, ...(ev.patch as Partial<Message>) })); break;
        case "thread.update": app((a) => ({ threads: upsert(a.threads, ev.thread as Thread, true).sort((x, y) => y.updated - x.updated) })); break;
        case "thread.delete":
          app((a) => ({ threads: a.threads.filter((t) => t.id !== ev.id) }));
          if (get().threadId === ev.id) set({ threadId: null });
          break;
        case "run.update": app((a) => ({ runs: upsert(a.runs, ev.run as Run) })); break;
        case "approval.new": app((a) => ({ approvals: upsert(a.approvals, ev.approval as Approval) })); break;
        case "approval.done": app((a) => ({ approvals: a.approvals.filter((x) => x.id !== ev.id) })); break;
        case "artifact.new": {
          const art = ev.artifact as Artifact;
          set((s) => ({ artifacts: { ...s.artifacts, [art.thread_id]: [...(s.artifacts[art.thread_id] ?? []), art] } }));
          break;
        }
        case "settings.update": app(() => ({ settings: ev.settings as Settings })); break;
        case "computer.begin": set({ hands: "agent" }); break;
        case "computer.end": set({ hands: null }); break;
        case "agent.user": if (get().hands) set({ hands: ev.busy ? "user" : "agent" }); break;
        case "agent.marks": set({ marks: ev.marks as Mark[] }); break;
        case "agent.timers": set({ timers: ev.timers as Timer[] }); break;
        case "agent.routines": set({ routines: ev.routines as Routine[] }); break;
        case "agent.note": set({ aside: { id: ++toastId, text: ev.text as string } }); break;
        case "voice.own": set({ own: ev.own as OwnVoices }); break;
        case "voice.packs": set({ packs: ev.packs as Pack[] }); if (ev.error) get().toast(ev.error as string, "error"); break;
        case "agent.click": {
          const id = ++toastId;
          set((s) => ({ clicks: [...s.clicks.slice(-5), { id, x: ev.x as number, y: ev.y as number }] }));
          setTimeout(() => set((s) => ({ clicks: s.clicks.filter((c) => c.id !== id) })), 700);
          break;
        }
        case "patch": app(() => ev.patch as Partial<AppState>); break;
        case "app.installed": set((s) => ({ installed: [...s.installed, ev.package as string] })); break;
        case "pull": set({ pull: ev.pull as Pull }); break;
        case "notice": get().toast(ev.text as string, (ev.level as Toast["level"]) ?? "info"); break;
      }
    },
  };
});

export const FALLBACK_ROLE: Role = { id: "assistant", name: "Assistant", color: "#7db1ff", tools: "all", prompt: "" };
export const OMNI: Role = { id: "omni", name: "Omni Agent", color: "#b8a0ff", tools: "all", prompt: "" };
export const roleOf = (app: AppState | null, id: string | null | undefined): Role =>
  id === "omni" ? { ...OMNI, name: app?.settings.agent.name || OMNI.name } : app?.settings.roles.find((r) => r.id === id) ?? app?.settings.roles[0] ?? FALLBACK_ROLE;
export const activeRun = (app: AppState | null, thread: string | null) =>
  app?.runs.find((r) => r.thread_id === thread && (r.status === "running" || r.status === "awaiting_human"));
export const modelName = (providers: Provider[], ref?: string | null) =>
  providers.flatMap((p) => p.models).find((m) => m.ref === ref)?.name ?? ref?.split("/").slice(1).join("/") ?? "";
export const money = (v: number) => (v === 0 ? "$0.00" : v < 0.01 ? "under $0.01" : `$${v.toFixed(2)}`);
/** "3k tokens, under $0.01". Tools that report no price show tokens only. */
export const usage = (tokens: number, cost?: number | null) => `${compact(tokens)} tokens${cost ? `, ${cost < 0.01 ? "" : "about "}${money(cost)}` : ""}`;
export const compact = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1000 ? `${Math.round(n / 1000)}k` : String(n));
