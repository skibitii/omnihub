/** The rules for keeping several devices the same, without anything of Android in them. They match backend/omnihub/sync.py. */
import type { Artifact, Message, Pipeline, Role, Settings, Thread } from "../types";

export interface Far { id: string; v: string; dead: boolean }
export type Seen = Record<string, [string, string]>;
export type Doing = "" | "up" | "down" | "both" | "drop" | "bury" | "forget";
export interface ChatPiece { thread: { title: string; kind: string; config: Thread["config"]; created?: number; updated: number }; messages: Message[]; artifacts?: Artifact[] }
type Named = { id?: string; role?: string; model?: string };
export interface Plug { name: string; transport: "http"; url: string; sign: string }
export type SettingsPiece = Pick<Settings, "global_rules" | "model_rules" | "limits" | "endpoints"> & { roles: Role[]; pipelines: Pipeline[]; plugins: Plug[] } & Record<"general" | "agent" | "voice", Record<string, unknown>>;

export const OURS = /^(settings|keys|mem_\w{1,40}|thr_\w{1,40})$/;
export const SAME = { general: ["enter", "notify"], agent: ["speed", "instructions", "name", "sounds", "talk", "think", "calm", "hat"], voice: ["language", "speak", "rate", "character"] } as const;

/** No clocks: what counts is who changed something since this device last looked. */
export function what(i: string, here: Record<string, string>, there: Record<string, Far>, seen: Seen): Doing {
  const far = there[i] as Far | undefined, was = seen[i] as [string, string] | undefined;
  const changed = i in here && was?.[1] !== here[i], news = !!far && was?.[0] !== far.v;
  if (i in here) {
    if (!far || far.dead) return changed || !far ? "up" : "drop";
    return changed && news ? "both" : changed ? "up" : news ? "down" : "";
  }
  if (!far || far.dead) return was ? "forget" : "";
  return news ? "down" : "bury";
}

/** Without the picked models: those depend on what a device is connected to. */
export const bare = <T extends Named>(items: T[]): T[] => items.map(({ model: _, ...x }) => ("stages" in x ? { ...x, stages: (x.stages as Pipeline["stages"]).map((s) => (s.agents ? { ...s, agents: bare(s.agents) } : s)) } : x) as unknown as T);
/** The models this device had picked, put back. */
export function picked<T extends Named>(fresh: T[], mine: T[]): T[] {
  const of = (x: Named) => x.id || x.role;
  return fresh.map((x) => {
    const o = mine.find((y) => of(y) === of(x)) as (T & Partial<Pipeline>) | undefined, out = { ...x, ...(o?.model ? { model: o.model } : {}) };
    return "stages" in x ? { ...out, stages: (x.stages as Pipeline["stages"]).map((s) => (s.agents ? { ...s, agents: picked(s.agents, o?.stages?.find((y) => y.id === s.id)?.agents ?? []) } : s)) } : out;
  });
}
/** What both have, for a device that signs in for the first time. The other one's version wins. */
export function joined(far: SettingsPiece, mine: SettingsPiece): SettingsPiece {
  const add = <T,>(a: T[] = [], b: T[], by: (x: T) => string) => [...a, ...b.filter((x) => !a.some((y) => by(y) === by(x)))];
  return { ...far, roles: add(far.roles, mine.roles, (x) => x.id), pipelines: add(far.pipelines, mine.pipelines, (x) => x.id), endpoints: add(far.endpoints, mine.endpoints, (x) => x.id),
    plugins: add(far.plugins, mine.plugins, (x) => x.url), model_rules: { ...mine.model_rules, ...far.model_rules } };
}
/** Two devices can go on with the same chat. Then it gets the messages of both. more: this device knows something that the other does not. */
export function together(id: string, mine: Message[], far: Message[], both: boolean): { list: Message[]; fresh: Message[]; more: boolean } {
  const all = new Map(mine.map((m) => [m.id, m])), fresh: Message[] = [];
  for (const x of far) {
    const m: Message = { ...x, thread_id: id, status: x.status === "streaming" ? "interrupted" : x.status }, was = all.get(m.id);
    if (was && (both || (was.content === m.content && was.status === m.status && JSON.stringify(was.parts) === JSON.stringify(m.parts)))) continue;
    all.set(m.id, m); fresh.push(m);
  }
  const theirs = new Set(far.map((m) => m.id));
  return { list: [...all.values()].sort((a, b) => a.created - b.created), fresh, more: mine.some((m) => !theirs.has(m.id)) };
}
/** A short sign that changes when the thing does. */
export function mark(value: unknown): string {
  let a = 0xdeadbeef, b = 0x41c6ce57;
  for (const c of JSON.stringify(value) ?? "") { const n = c.codePointAt(0)!; a = Math.imul(a ^ n, 2654435761); b = Math.imul(b ^ n, 1597334677); }
  a = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909); b = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909);
  return (b >>> 0).toString(16).padStart(8, "0") + (a >>> 0).toString(16).padStart(8, "0");
}
