import { question } from "../asking";
import { AlertTriangle, ChevronDown, Pencil, Plus, Menu, MessageSquare, Monitor, MousePointerClick, PanelLeftOpen, PanelRight, Route, SlidersHorizontal, Users, X, type LucideIcon } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { AGENT_CONFIG, answer, attempt, call, decide, HERE, patchThread, resumeRun, watchProviders, type AppFile } from "../api";
import { activeRun, modelName, roleOf, usage, useStore } from "../store";
import type { Approval, Message, Mode, Run, ThreadConfig } from "../types";
import { Composer } from "../ui/Composer";
import { FarCard } from "../ui/FarCard";
import { AgentHome } from "./Agent";
import { modelOptions, RolePicker, RunPickers } from "../ui/Controls";
import { cx, Dot, Picker, roleStyle } from "../ui/kit";
import { CopyButton, DiffView, MessageView, Prose } from "../ui/Transcript";

const MODES = ([
  { value: "auto", label: "Auto", icon: Route, hint: "OmniHub picks the AIs and teammates and does the work" },
  { value: "chat", label: "Chat", icon: MessageSquare, hint: "One agent at a time" },
  { value: "pipeline", label: "Team", icon: Users, hint: "Your team follows a workflow that you choose or make" },
] as { value: Mode; label: string; icon: LucideIcon; hint: string }[]);

function TopBar({ config, change, title }: { config: ThreadConfig; change: (c: Partial<ThreadConfig>) => void; title: string }) {
  const { sidebar, panel, threadId, set } = useStore();
  const [sheet, setSheet] = useState(false);
  return (
    <header className="drag relative z-20 flex h-[52px] shrink-0 items-center gap-1.5 border-b border-line px-2.5" style={{ paddingRight: window.omni ? 150 : undefined }}>
      <button className="icon-btn md:hidden" aria-label="Open menu" onClick={() => set({ drawer: true, sidebar: true })}><Menu size={18} /></button>
      {!sidebar && <button className="icon-btn max-md:hidden" aria-label="Show sidebar" title="Show sidebar" onClick={() => set({ sidebar: true })}><PanelLeftOpen size={17} /></button>}
      {config.mode === "overlay" || config.mode === "computer" ? <div className="flex shrink-0 items-center gap-2 px-1.5 font-semibold">{config.mode === "overlay" ? <MousePointerClick size={16} className="text-role" /> : <Monitor size={16} className="text-role" />}{config.mode === "overlay" ? "Omni Agent" : "Computer"}</div> :
      <div role="group" aria-label="Mode" className="flex shrink-0 rounded-[10px] bg-side p-[3px]">
        {MODES.map((m) => (
          <button key={m.value} title={m.hint} aria-label={m.label} aria-pressed={config.mode === m.value} onClick={() => change({ mode: m.value })}
            className={cx("flex h-[26px] items-center gap-1.5 rounded-[7px] px-2.5 text-[13px] font-medium transition-colors", config.mode === m.value ? "bg-lift text-ink" : "text-dim hover:text-ink")}>
            <m.icon size={14} className={config.mode === m.value ? "text-role" : ""} /><span className={config.mode === m.value ? "" : "max-lg:hidden"}>{m.label}</span>
          </button>
        ))}
      </div>}
      {title && (config.mode === "chat" || config.mode === "computer") && <div className="ml-1 shrink-0 max-md:hidden"><RolePicker config={config} change={change} /></div>}
      <div className="min-w-0 flex-1 truncate px-2 text-[13px] text-dim max-lg:invisible">{title}</div>
      <button className="icon-btn md:hidden" aria-label="Role, model and permissions" aria-expanded={sheet} onClick={() => setSheet(!sheet)}><SlidersHorizontal size={17} /></button>
      {threadId && <button className={cx("icon-btn", panel && "bg-lift text-ink")} aria-label="Changes and artifacts" title="Changes and artifacts" onClick={() => set({ panel: panel ? null : "changes" })}><PanelRight size={17} /></button>}
      {sheet && <div className="animate-pop absolute inset-x-2 top-full mt-2 grid grid-cols-2 gap-2 rounded-xl border border-edge bg-raised p-2 shadow-pop md:hidden">{(config.mode === "chat" || config.mode === "computer") && <RolePicker config={config} change={change} />}<RunPickers config={config} change={change} /></div>}
    </header>
  );
}

/** The team as a relay: who takes the work, in which order, and on which model. */
export function Relay({ config, change, run }: { config: ThreadConfig; change?: (c: Partial<ThreadConfig>) => void; run?: Run }) {
  const { app, providers } = useStore();
  const pipe = run?.state.pipeline ?? app!.settings.pipelines.find((p) => p.id === config.pipeline) ?? app!.settings.pipelines[0];
  const stages = pipe.stages.filter((s) => !s.only_on_changes || run?.state.stage === s.id);
  const at = stages.findIndex((s) => s.id === run?.state.stage);
  const options = [{ value: "", label: "Best AI for the job" }, ...modelOptions(providers)];
  return (
    <ol ref={(el) => { const now = el?.querySelector<HTMLElement>("[aria-current]"); if (el && now) el.scrollLeft = now.offsetLeft - el.clientWidth / 2; }} className="no-bar relative flex w-full overflow-x-auto" aria-label={pipe.name}>
      {stages.map((s, i) => {
        const roles = s.human ? [{ id: "you", name: "You", color: "#ededf0" }] : (s.agents ?? []).map((a) => roleOf(app, a.role));
        const next = stages[i + 1];
        const nextColor = !next ? undefined : next.human ? "#ededf0" : roleOf(app, next.agents?.[0]?.role).color;
        const state = !run ? "idle" : run.status === "done" || i < at ? "past" : i === at ? "now" : "next";
        return (
          <li key={s.id} aria-current={state === "now" ? "step" : undefined} className={cx("relative min-w-[118px] flex-1 pr-1.5 transition-opacity", state === "next" && "opacity-45")}>
            {nextColor && <span aria-hidden className="absolute left-2 right-0 top-[6px] h-[2px] opacity-60" style={{ background: `linear-gradient(90deg, ${roles[0].color}, ${nextColor})` }} />}
            <div className="relative flex h-[14px] items-center gap-1">
              {roles.map((r) => <span key={r.id} className="grid size-[14px] place-items-center rounded-full bg-canvas"><Dot color={r.color} size={state === "now" ? 12 : 10} live={state === "now" && run?.status === "running"} /></span>)}
            </div>
            <div className={cx("mt-2 text-[13px] font-medium", state === "now" ? "text-ink" : "text-soft")}>{s.title}</div>
            {roles.map((r) => s.human ? <div key={r.id} className="text-[12.5px] text-dim">You decide</div> : change
              ? <div key={r.id} className="-ml-1.5"><Picker tight search wide align={i > 3 ? "right" : "left"} label={`Model for ${r.name}`} value={config.team[r.id] ?? ""} onChange={(v) => change({ team: { ...config.team, [r.id]: v } })}
                  options={options.map((o) => (o.value ? o : { ...o, label: r.name }))} /></div>
              : <div key={r.id} className="truncate text-[12.5px] text-dim">{r.name}</div>)}
          </li>
        );
      })}
    </ol>
  );
}

const STARTERS: Record<Mode, string[]> = {
  auto: HERE ? ["Make me an app that splits the bill and the tip, and install it", "Make me a Windows .exe that times my workouts", "Design a website for my bakery"]
    : ["Make me a Windows .exe that splits the bill and the tip", "Make me an Android app that tracks my water intake", "Design a website for my bakery"],
  chat: ["Explain a file in my workspace", "Plan a small app with me", "Review this code for bugs"],
  pipeline: HERE ? ["Make a habit tracker app", "Make a packing list app for my trips", "Make a small quiz game"] : ["Build a habit tracker web page", "Write a Python script that sorts my downloads by type", "Make a landing page for a coffee shop"],
  computer: ["Open Notepad and write a shopping list", "Find the biggest files in my Downloads folder", "Turn on dark mode in Windows"],
  overlay: [],
};
const LEAD: Record<Mode, [string, string]> = {
  auto: ["What should get done?", "Say it in your own words. Your AIs plan it, do it and test it together, then hand you the finished thing."],
  chat: ["Who do you want to talk to?", "You can hand the chat to someone else at any point."],
  pipeline: ["What should the team do?", "Your team follows the workflow below, step by step. Pick one, change it, or make your own."],
  computer: ["What should I do on this PC?", "The agent sees your screen and uses the mouse and keyboard. Ctrl Alt End stops it at once."],
  overlay: ["", ""],
};

function Home({ config, change, workspace, setWorkspace }: { config: ThreadConfig; change: (c: Partial<ThreadConfig>) => void; workspace: string | null; setWorkspace: (id: string) => void }) {
  const roles = useStore((s) => s.app!.settings.roles);
  const [title, about] = LEAD[config.mode];
  return (
    <div className="flex min-h-0 flex-1 overflow-y-auto px-5">
      <div className={cx("m-auto w-full py-10", config.mode === "pipeline" ? "max-w-[880px]" : "max-w-[760px]")}>
        <h1 className="text-balance text-[clamp(26px,4vw,36px)] font-semibold leading-[1.15] tracking-[-.025em]">{title}</h1>
        <p className="mb-7 mt-2.5 max-w-[60ch] text-[15px] text-dim">{about}</p>
        {config.mode === "chat" && (
          <div role="radiogroup" aria-label="Who should answer" className="mb-3 flex flex-wrap gap-1.5">
            {roles.map((r) => (
              <button key={r.id} role="radio" aria-checked={r.id === config.role} onClick={() => change({ role: r.id, model: r.model || "auto" })} style={roleStyle(r.color)}
                className={cx("flex h-8 items-center gap-2 rounded-full border px-3 text-[13px] font-medium transition-colors", r.id === config.role ? "border-transparent bg-role text-canvas" : "border-line text-soft hover:border-edge hover:text-ink")}>
                {r.id !== config.role && <Dot color={r.color} />}{r.name}
              </button>
            ))}
          </div>
        )}
        <Composer config={config} change={change} workspace={workspace} setWorkspace={setWorkspace} />
        {config.mode === "auto" && <Crew />}
        {config.mode === "pipeline" ? <Flow config={config} change={change} /> : (
          <div className="mt-5 flex flex-col items-start gap-0.5">
            {STARTERS[config.mode].map((s) => <button key={s} className="-ml-2.5 rounded-lg px-2.5 py-1.5 text-left text-dim transition-colors hover:bg-raised hover:text-ink" onClick={() => dispatchEvent(new CustomEvent("omni:prompt", { detail: s }))}>{s}</button>)}
          </div>
        )}
      </div>
    </div>
  );
}

/** Which workflow the team follows. */
function Flow({ config, change }: { config: ThreadConfig; change: (c: Partial<ThreadConfig>) => void }) {
  const flows = useStore((s) => s.app!.settings.pipelines), set = useStore((s) => s.set);
  const cur = flows.find((p) => p.id === config.pipeline) ?? flows[0];
  return (
    <section aria-label="Workflow" className="mt-8">
      <div className="mb-6 flex flex-wrap items-center gap-2">
        <div className="min-w-0 max-w-full basis-64"><Picker plain wide label="Workflow" value={cur.id} onChange={(pipeline) => change({ pipeline })}
          options={flows.map((p) => ({ value: p.id, label: p.name, hint: p.stages.filter((s) => !s.only_on_changes).map((s) => s.title).join(", ") }))} /></div>
        <button className="btn btn-bare h-8" onClick={() => set({ settings: "workflows", flow: cur.id })}><Pencil size={14} />Change it</button>
        <button className="btn btn-bare h-8" onClick={() => set({ settings: "workflows", flow: "new" })}><Plus size={15} />Make your own</button>
      </div>
      <Relay config={{ ...config, pipeline: cur.id }} change={change} />
    </section>
  );
}

/** Which AIs Auto can choose from right now. */
function Crew() {
  const { providers, providersLoading, set } = useStore();
  useEffect(watchProviders, []);
  const ready = providers.filter((p) => p.ready && p.allowed && p.id !== "demo");
  if (!ready.length && providersLoading) return <p className="mt-3 h-6 text-[13px] text-dim">Looking for your AIs</p>;
  return (
    <div className="mt-3 flex min-h-6 flex-wrap items-center gap-x-4 gap-y-1 px-1 text-[13px] text-dim">
      {ready.map((p) => <span key={p.id} className="flex items-center gap-2"><span aria-hidden className="size-1.5 rounded-full bg-good" />{p.name}</span>)}
      <button className="text-soft underline decoration-edge underline-offset-4 hover:text-ink" onClick={() => set({ settings: "models" })}>{ready.length ? "Add another AI" : "Connect an AI"}</button>
    </div>
  );
}

/** Shown while Auto decides who does what: the team's colours take turns. */
function Planning() {
  const roles = useStore((s) => s.app!.settings.roles);
  return (
    <div role="status" className="flex items-center gap-3 py-3 text-[14px] text-soft">
      <span className="flex gap-1" aria-hidden>{roles.slice(0, 5).map((r, i) => <span key={r.id} className="size-2 animate-breathe rounded-full" style={{ background: r.color, animationDelay: `${i * 160}ms` }} />)}</span>
      Choosing who does what
    </div>
  );
}

const WANTS: Record<string, string> = {
  run_command: "run a command", write_file: "write a file", edit_file: "edit a file", read_file: "read a file", list_files: "list files", search_files: "search your files",
  computer: "use the mouse and keyboard", screenshot: "see your screen", watch_screen: "watch your screen", open_url: "open a web page", open_app: "open an app", build_apk: "make an Android app", remember: "save a memory", agent_turn: "start working in this folder", build_windows_app: "make a Windows program", build_website: "make a website", try_app: "try the app", react: "react quickly with the mouse and keyboard", show_on_screen: "point at something", read_window: "read the window in front", use_controls: "use buttons and fields", window: "arrange windows", look_up: "look something up", files: "find your files", team: "talk to the team", save_routine: "learn a routine",
};

const CODE = "whitespace-pre-wrap break-words rounded-xl bg-side p-3 font-mono text-[12.5px] leading-relaxed text-soft";
/** What the AI wants to use the tool with. Long text, such as a file, keeps its lines. */
function Details({ args }: { args: Record<string, unknown> }) {
  const all = Object.entries(args).filter(([, v]) => v !== "" && v !== null && v !== undefined), long = (v: unknown) => typeof v === "string" && (v.length > 80 || v.includes("\n"));
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-2.5">
      {all.filter(([, v]) => !long(v)).map(([k, v]) => <p key={k} className="break-words text-sm"><span className="text-dim">{k[0].toUpperCase() + k.slice(1).replaceAll("_", " ")}</span> {typeof v === "string" ? v : typeof v === "boolean" ? (v ? "yes" : "no") : JSON.stringify(v)}</p>)}
      {all.filter(([, v]) => long(v)).map(([k, v]) => <pre key={k} className={CODE}>{v as string}</pre>)}
    </div>
  );
}

export function ApprovalCard({ a, small, reply = (x) => void answer(a.id, x) }: { a: Approval; small?: boolean; reply?: (action: "allow" | "allow_run" | "deny") => void }) {
  const role = roleOf(useStore((s) => s.app), a.role);
  const command = typeof a.args.command === "string" ? a.args.command : null;
  if (typeof a.args.button === "string" || a.tool.startsWith("mcp__")) return (
    <section aria-label="Approval needed" style={roleStyle(role.color)} className={cx("animate-pop rounded-2xl border border-edge bg-raised", small ? "p-3" : "p-4")}>
      <h3 className="font-semibold">{question(a)}</h3>
      {typeof a.args.button !== "string" && <div className={cx("mt-2 overflow-auto", small ? "max-h-28" : "max-h-72")}><Details args={a.args} /></div>}
      <div className="mt-3 flex flex-wrap gap-2"><button className="btn btn-main" onClick={() => reply("allow")}>Yes</button><button className="btn btn-quiet" onClick={() => reply("deny")}>No</button>
        {a.risk !== "act" && typeof a.args.button !== "string" && <button className="btn btn-bare" onClick={() => reply("allow_run")}>Yes, until this is done</button>}</div>
    </section>
  );
  return (
    <section aria-label="Approval needed" style={roleStyle(role.color)} className={cx("animate-pop rounded-2xl border border-edge bg-raised", small ? "p-3" : "p-4")}>
      <div className="flex items-center gap-2.5"><Dot color={role.color} size={10} /><h3 className="font-semibold">{role.name} wants to {WANTS[a.tool] ?? `use ${a.title}`}</h3></div>
      <div className={cx("mt-3 overflow-auto", small ? "max-h-28" : "max-h-72")}>
        {a.diff ? <DiffView diff={a.diff} /> : command !== null ? <pre className={CODE}>{command}</pre> : <Details args={a.args} />}
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <button className="btn btn-main" onClick={() => reply("allow")}>Allow once</button>
        <button className="btn btn-quiet" title="Stops asking about this tool until the run ends" onClick={() => reply("allow_run")}>Allow for this run</button>
        <button className="btn btn-danger ml-auto" onClick={() => reply("deny")}>Deny</button>
      </div>
    </section>
  );
}

function CheckIn({ run, config }: { run: Run; config: ThreadConfig }) {
  const { app, providers } = useStore();
  const [text, setText] = useState("");
  const [swap, setSwap] = useState(false);
  const [team, setTeam] = useState(config.team);
  const [busy, setBusy] = useState(false);
  const act = async (action: string) => { setBusy(true); await decide(run.id, { action, text, team }); setBusy(false); };
  const roles = [...new Set((run.state.pipeline?.stages ?? []).flatMap((s) => s.agents ?? []).map((a) => a.role))].map((r) => roleOf(app, r));
  return (
    <div className="rounded-2xl border border-edge bg-raised p-4">
      <p className="text-[15px]">Look at the work, then decide what happens next.</p>
      <textarea className="field mt-3 min-h-20 resize-y" aria-label="Feedback" placeholder="What should change, or what happened when you tried it" value={text} onChange={(e) => setText(e.target.value)} />
      {swap && <div className="mt-3 grid gap-2 sm:grid-cols-2">{roles.map((r) => (
        <div key={r.id}><div className="mb-1 flex items-center gap-2 text-[13px] text-soft"><Dot color={r.color} />{r.name}</div>
          <Picker plain wide search label={`Model for ${r.name}`} value={team[r.id] ?? ""} onChange={(v) => setTeam({ ...team, [r.id]: v })} options={[{ value: "", label: "Best AI for the job" }, ...modelOptions(providers)]} /></div>
      ))}</div>}
      <div className="mt-3 flex flex-wrap gap-2">
        <button className="btn bg-ink text-canvas hover:bg-white" disabled={busy} onClick={() => act("approve")}>Approve</button>
        <button className="btn btn-quiet" disabled={busy || !text.trim()} onClick={() => act("changes")}>Request changes</button>
        <button className="btn btn-quiet" disabled={busy || !text.trim()} onClick={() => act("feedback")}>Send test results</button>
        <button className="btn btn-bare ml-auto" aria-expanded={swap} onClick={() => setSwap(!swap)}>Swap models<ChevronDown size={14} className={cx("transition-transform", swap && "rotate-180")} /></button>
      </div>
    </div>
  );
}

function Panel({ thread }: { thread: string }) {
  const { panel, messages, artifacts, set } = useStore();
  const [open, setOpen] = useState<string | null>(null);
  const diffs = useMemo(() => {
    const all = (messages[thread] ?? []).flatMap((m) => m.parts).flatMap((p) => (p.type === "tool" && p.diff?.diff ? [p.diff] : []));
    return all.reverse();
  }, [messages, thread]);
  const arts = [...(artifacts[thread] ?? [])].reverse();
  const [audit, setAudit] = useState<{ id: number; ts: number; tool: string; decision: string; result: string }[]>([]);
  useEffect(() => { if (panel === "activity") void attempt(call<typeof audit>("GET", `/threads/${thread}/audit`)).then((a) => setAudit(a ?? [])); }, [panel, thread, messages]);
  return (
    <aside aria-label="Changes and artifacts" className="flex w-[400px] shrink-0 flex-col border-l border-line bg-side max-lg:fixed max-lg:inset-y-0 max-lg:right-0 max-lg:z-30 max-lg:w-full max-lg:max-w-[440px]">
      <div className="flex h-12 shrink-0 items-center gap-1 px-3">
        {(["changes", "artifacts", "activity"] as const).map((t) => <button key={t} aria-pressed={panel === t} onClick={() => set({ panel: t })} className={cx("rounded-lg px-2.5 py-1 font-medium capitalize", panel === t ? "bg-lift text-ink" : "text-dim hover:text-ink")}>{t}</button>)}
        <button className="icon-btn ml-auto" aria-label="Close panel" onClick={() => set({ panel: null })}><X size={16} /></button>
      </div>
      <div className="min-h-0 flex-1 space-y-2 overflow-y-auto px-3 pb-4">
        {panel === "changes" && (diffs.length ? diffs.map((d, i) => <DiffView key={diffs.length - i} diff={d} open={i < 2} />) : <p className="p-2 text-dim">File changes will show up here as agents make them.</p>)}
        {panel === "artifacts" && (arts.length ? arts.map((a) => (
          <div key={a.id} className="rounded-xl border border-line">
            <div className="flex h-11 items-center pl-3.5 pr-2"><button className="min-w-0 flex-1 truncate text-left font-medium" aria-expanded={open === a.id} onClick={() => setOpen(open === a.id ? null : a.id)}>{a.name}</button><CopyButton text={a.content} /></div>
            {open === a.id && <div className="border-t border-line p-3.5"><Prose text={a.content} /></div>}
          </div>
        )) : <p className="p-2 text-dim">Specs, reviews and reports from the team are kept here.</p>)}
        {panel === "activity" && (audit.length ? audit.map((a) => (
          <div key={a.id} className="rounded-lg px-2 py-1.5 text-[13px] hover:bg-raised"><div className="flex gap-2"><span className="font-medium">{a.tool}</span><span className="text-dim">{a.decision}</span><time className="ml-auto text-dim">{new Date(a.ts * 1000).toLocaleTimeString()}</time></div><div className="truncate font-mono text-xs text-dim">{a.result}</div></div>
        )) : <p className="p-2 text-dim">Every tool an agent uses is logged here.</p>)}
      </div>
    </aside>
  );
}

function Recovery() {
  const { app, set } = useStore();
  const r = app?.recovery[0];
  if (!r) return null;
  const act = async (path: string) => { const x = await attempt(call<{ thread_id: string }>("POST", `/recovery/${r.run_id}/${path}`)); if (x && path === "resume") { const { openThread } = await import("../api"); set({ threadId: null }); void attempt(openThread(r.thread_id)); } };
  return (
    <div role="alert" className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line bg-warn/10 px-4 py-2.5">
      <AlertTriangle size={17} className="text-warn max-sm:hidden" />
      <div className="min-w-0 flex-1 max-sm:basis-full"><span className="font-medium">OmniHub closed while "{r.title}" was running.</span> <span className="text-soft">Everything up to the last step was saved.</span></div>
      <button className="btn h-8 bg-warn text-canvas hover:brightness-110" onClick={() => act("resume")}>Recover session</button><button className="btn btn-bare h-8" onClick={() => act("dismiss")}>Dismiss</button>
    </div>
  );
}

/** Work that stopped for the person, in a chat they are not looking at. */
function Waiting() {
  const { app, threadId } = useStore();
  const r = app?.runs.find((x) => x.status === "awaiting_human" && x.thread_id !== threadId), t = app?.threads.find((x) => x.id === r?.thread_id);
  if (!t) return null;
  return (
    <div role="status" className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line bg-raised px-4 py-2.5">
      <div className="min-w-0 flex-1 basis-52"><span className="font-medium">Your team is waiting for you</span> <span className="text-soft">in "{t.title}".</span></div>
      <button className="btn btn-quiet h-8" onClick={async () => { const { openThread } = await import("../api"); void attempt(openThread(t.id)); }}>Look at it</button>
    </div>
  );
}

const NONE: AppFile[] = [];
export function Main() {
  const { app, threadId, messages, panel, section } = useStore();
  const settings = app!.settings;
  const thread = app!.threads.find((t) => t.id === threadId);
  const [draft, setDraft] = useState<ThreadConfig>({ mode: "auto", role: settings.roles[0]?.id ?? "", model: "", effort: "auto", permission: settings.general.permission, pipeline: settings.pipelines[0]?.id ?? "", team: {} });
  const [space, setSpace] = useState<string | null>(app!.workspaces[0]?.id ?? null);
  const use = useStore((x) => x.use);
  useEffect(() => { if (use) { setDraft((d) => ({ ...d, mode: "pipeline", pipeline: use })); useStore.getState().set({ use: null }); } }, [use]); // "Use it" in the workflow editor
  const base = thread?.config ?? (section === "agent" ? AGENT_CONFIG() : draft);
  const config = { ...base, model: base.model || "auto" };
  const change = (c: Partial<ThreadConfig>) => {
    if (thread) void patchThread(thread.id, c); else setDraft({ ...draft, ...c });
  };
  const run = activeRun(app, threadId);
  const last = app!.runs.findLast((r) => r.thread_id === threadId);
  const cut = last && ["error", "stopped", "interrupted"].includes(last.status) ? last : null;
  const list: Message[] | undefined = threadId ? messages[threadId] : undefined;
  const speaking = list?.findLast((m) => m.status === "streaming");
  // Once a run is done, what it made moves under its last reply.
  const made = useMemo(() => {
    const out = new Map<string, AppFile[]>();
    for (const r of app!.runs) {
      if (r.thread_id !== threadId || (r.status !== "done" && r.status !== "awaiting_human")) continue;
      const mine = (list ?? []).filter((m) => m.run_id === r.id && (m.kind === "assistant" || (r.status === "awaiting_human" && m.kind === "checkin")));
      const files = new Map(mine.flatMap((m) => m.parts).flatMap((p) => (p.type === "tool" && p.file ? [[p.file.path, p.file] as const] : [])));
      mine.forEach((m, i) => out.set(m.id, i === mine.length - 1 ? [...files.values()] : NONE));
    }
    return out;
  }, [app, list, threadId]);
  const color = roleOf(app, speaking?.role_id ?? config.role).color;
  useEffect(() => { document.documentElement.style.setProperty("--role", color); }, [color]);

  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  useEffect(() => { stick.current = true; }, [threadId]);
  useEffect(() => { const s = scroller.current; if (s && stick.current) s.scrollTop = s.scrollHeight; });
  const approvals = app!.approvals.filter((a) => a.thread_id === threadId);
  const total = (app!.runs ?? []).filter((r) => r.thread_id === threadId).reduce((t, r) => ({ tokens: t.tokens + r.tokens, cost: t.cost + r.cost }), { tokens: 0, cost: 0 });

  return (
    <div className="flex min-w-0 flex-1 flex-col">
      <TopBar config={config} change={change} title={thread?.title ?? ""} />
      <Recovery /><Waiting />
      <div className="flex min-h-0 flex-1">
        <main className="flex min-w-0 flex-1 flex-col">
          {!thread && section === "agent" ? <AgentHome /> : !thread ? <Home config={config} change={change} workspace={space} setWorkspace={setSpace} /> : (
            <>
              {run?.state.pipeline && <div className="border-b border-line px-6 py-3.5"><div className="mx-auto max-w-[900px]"><Relay config={config} run={run} /></div></div>}
              <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto px-5" onScroll={(e) => { const t = e.currentTarget; stick.current = t.scrollHeight - t.scrollTop - t.clientHeight < 60; }}>
                <div className="mx-auto w-full max-w-[760px] pb-6 pt-5">
                  {list?.map((m) => (
                    <MessageView key={m.id} m={m} made={made.get(m.id)}>{m.kind === "checkin" && (run?.status === "awaiting_human" && m.run_id === run.id && !m.parts.some((p) => p.type === "checkin" && p.decision)
                      ? <CheckIn run={run} config={config} /> : m.parts.map((p, i) => p.type === "checkin" && p.decision ? <p key={i} className="text-[15px]">{p.decision}{p.feedback && <span className="mt-1 block whitespace-pre-wrap text-soft">{p.feedback}</span>}</p> : null))}</MessageView>
                  ))}
                  {run?.state.planning && <Planning />}
                  {cut && <button className="btn btn-quiet mb-4 ml-8" onClick={() => resumeRun(cut.id)}>Continue where it stopped</button>}
                  {approvals.map((a) => <div key={a.id} className="mb-4 ml-8"><ApprovalCard a={a} /></div>)}
                </div>
              </div>
              <div className="px-5 pb-3"><div className="mx-auto max-w-[760px]">
                <FarCard thread={thread.id} change={change} card={(a, reply) => <ApprovalCard a={a} reply={reply} />} again={(t) => dispatchEvent(new CustomEvent("omni:prompt", { detail: t }))} />
                <Composer config={config} change={change} workspace={thread.workspace_id} />
                <div className="mt-2 flex h-4 justify-between text-[12.5px] text-dim"><span className="truncate">{app!.workspaces.find((w) => w.id === thread.workspace_id)?.name}</span>{total.tokens > 0 && <span>{usage(total.tokens, total.cost)}</span>}</div>
              </div></div>
            </>
          )}
        </main>
        {thread && panel && <Panel thread={thread.id} />}
      </div>
    </div>
  );
}
export { modelName };
