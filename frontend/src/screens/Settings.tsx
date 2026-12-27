import { AccountPage } from "./Account";
import { Bot, Cpu, Gauge, Hand, type LucideIcon, Mic, MousePointer2, Plug, Plus, Route, ScrollText, SlidersHorizontal, Smartphone, Trash2, UserRound, Users, X } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { attempt, call, forgetPair, HERE, PERMISSIONS, saveAgent, saveSettings, setPlace } from "../api";
import { useStore, type SettingsTab } from "../store";
import type { Effort, McpServer, Role, Rules, Settings as S } from "../types";
import { cx, Dot, Picker, Row, Switch } from "../ui/kit";
import { CheckButton } from "../ui/UpdateCard";
import { UPDATES, VERSION } from "../update";
import { CopyButton } from "../ui/Transcript";
import { AgentPickers, modelOptions } from "../ui/Controls";
import { ProviderList } from "./Providers";
import { DevicePermissions } from "./Welcome";
import { VoiceSettings } from "./Voice";
import { Workflows } from "./Workflows";

const ALL: { id: SettingsTab; label: string; icon: LucideIcon; about: string }[] = [
  { id: "models", label: "Models", icon: Cpu, about: "Connect at least one. You can mix them freely." },
  { id: "data", label: "Account and backup", icon: UserRound, about: "The same chats, memories and settings on all your devices, and copies to keep." },
  { id: "general", label: "General", icon: SlidersHorizontal, about: "How OmniHub behaves on this device." },
  { id: "freedom", label: "Permissions", icon: Hand, about: "How much your AIs may do without asking you." },
  { id: "team", label: "Team", icon: Users, about: "What each agent does, which model it uses, and what it may touch." },
  { id: "workflows", label: "Workflows", icon: Route, about: "The steps your team follows in Team mode. Change these or make your own." },
  { id: "rules", label: "Rules", icon: ScrollText, about: "Rules for everyone come first, then the role's, then the model's. The later one wins. Omni Agent has its own wishes, on its own page." },
  { id: "plugins", label: "Plugins", icon: Plug, about: "Connect services you use, and your AIs can work with them." },
  { id: "helper", label: "Helper", icon: Bot, about: "How your personal helper thinks, talks and works." },
  { id: "computer", label: "Computer use", icon: MousePointer2, about: "How agents see and control this PC, and how you stop them." },
  { id: "voice", label: "Voice", icon: Mic, about: "Talk to Omni Agent, and give it a name." },
  { id: "limits", label: "Limits", icon: Gauge, about: "A run stops when it reaches one of these." },
  { id: "devices", label: "Phone and devices", icon: Smartphone, about: "Use OmniHub on this PC from your phone, tablet or Chromebook." },
];
const TABS = ALL.filter((t) => !HERE || !["computer", "devices"].includes(t.id));

/** Text that saves when you leave the field. */
export function Text({ value, onSave, area, label, placeholder, type }: { value: string; onSave: (v: string) => void; area?: boolean; label: string; placeholder?: string; type?: string }) {
  const [v, setV] = useState(value);
  useEffect(() => setV(value), [value]);
  const p = { className: cx("field", area && "min-h-28 resize-y leading-relaxed"), "aria-label": label, placeholder, value: v, onBlur: () => v !== value && onSave(v) };
  return area ? <textarea {...p} onChange={(e) => setV(e.target.value)} /> : <input {...p} type={type} onChange={(e) => setV(e.target.value)} onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()} />;
}
const Num = ({ value, onSave, label, unit, step }: { value: number; onSave: (v: number) => void; label: string; unit?: string; step?: string }) => (
  <label className="flex items-center gap-2 text-dim"><span className="w-32"><Text type="number" label={label} value={String(value)} onSave={(v) => { const n = Number(v); if (v && n >= 0) onSave(n); }} /></span>{unit}{step}</label>
);
export const Field = ({ label, children }: { label: string; children: ReactNode }) => <div><div className="mb-1.5 text-[13px] text-soft">{label}</div>{children}</div>;

const EFFORTS = [{ value: "", label: "Not set" }, { value: "low", label: "Low" }, { value: "medium", label: "Medium" }, { value: "high", label: "High" }, { value: "max", label: "Max" }];

function RulesForm({ rules, save, noPrompt }: { rules: Rules; save: (r: Rules) => void; noPrompt?: boolean }) {
  const set = (p: Partial<Rules>) => save({ ...rules, ...p });
  const list = (v: string) => v.split(",").map((x) => x.trim()).filter(Boolean);
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      {!noPrompt && <div className="sm:col-span-2"><Field label="Instructions"><Text area label="Instructions" value={rules.prompt ?? ""} placeholder="For example: always write comments in Spanish" onSave={(prompt) => set({ prompt })} /></Field></div>}
      <Field label="Effort"><Picker plain label="Effort" value={rules.effort ?? ""} options={EFFORTS} onChange={(v) => set({ effort: (v || null) as Effort | null })} /></Field>
      <Field label="Longest reply, in tokens"><Text type="number" label="Longest reply" placeholder="Not set" value={rules.max_tokens ? String(rules.max_tokens) : ""} onSave={(v) => set({ max_tokens: v ? Number(v) : null })} /></Field>
      <Field label="Temperature (some models ignore it)"><Text type="number" label="Temperature" placeholder="Not set" value={rules.temperature == null ? "" : String(rules.temperature)} onSave={(v) => set({ temperature: v === "" ? null : Number(v) })} /></Field>
      <Field label="Blocked tools"><Text label="Blocked tools" placeholder="run_command, computer" value={(rules.blocked_tools ?? []).join(", ")} onSave={(v) => set({ blocked_tools: list(v) })} /></Field>
      <Field label="Only these tools"><Text label="Only these tools" placeholder="All tools" value={(rules.allowed_tools ?? []).join(", ")} onSave={(v) => set({ allowed_tools: v.trim() ? list(v) : null })} /></Field>
    </div>
  );
}

const ACCESS = [{ value: "none", label: "No tools", hint: "Only talks" }, { value: "read", label: "Read only", hint: "Reads and searches files" }, { value: "exec", label: "Read and run", hint: "Reads files and runs commands, for tests" }, { value: "all", label: "Everything", hint: "Edits files, runs commands, uses plugins" }];
const COLORS = ["#7db1ff", "#f0c35a", "#ec8fc6", "#6fd6ac", "#f39072", "#b8a0ff", "#6ccfe0", "#c3d36b"];

function Team({ s }: { s: S }) {
  const providers = useStore((x) => x.providers);
  const [open, setOpen] = useState<string | null>(null);
  const save = (r: Role) => saveSettings({ roles: s.roles.map((x) => (x.id === r.id ? r : x)) });
  return (
    <>
      {s.roles.map((r) => (
        <div key={r.id} className="border-b border-line last:border-0">
          <div className="flex flex-wrap items-center gap-3 py-3">
            <button className="flex min-w-40 flex-1 items-center gap-3 text-left font-medium" aria-expanded={open === r.id} onClick={() => setOpen(open === r.id ? null : r.id)}><Dot color={r.color} size={11} />{r.name}</button>
            <div className="w-60 max-w-full"><Picker plain wide search align="right" label={`Model for ${r.name}`} value={r.model ?? ""} options={[{ value: "", label: "Best AI for the job" }, ...modelOptions(providers)]} onChange={(model) => save({ ...r, model })} /></div>
          </div>
          {open === r.id && (
            <div className="space-y-4 pb-6 pl-6">
              <div className="grid gap-4 sm:grid-cols-2"><Field label="Name"><Text label="Name" value={r.name} onSave={(name) => name.trim() && save({ ...r, name })} /></Field>
                <Field label="Access"><Picker plain wide label="Access" value={r.tools} options={ACCESS} onChange={(t) => save({ ...r, tools: t as Role["tools"] })} /></Field></div>
              <Field label="Colour"><div className="flex gap-2">{COLORS.map((c) => <button key={c} aria-label={`Colour ${c}`} aria-pressed={r.color === c} onClick={() => save({ ...r, color: c })} className="size-6 rounded-full" style={{ background: c, boxShadow: r.color === c ? `0 0 0 2px var(--color-canvas), 0 0 0 4px ${c}` : undefined }} />)}</div></Field>
              <Field label="Job description"><Text area label="Job description" value={r.prompt} onSave={(prompt) => save({ ...r, prompt })} /></Field>
              <RulesForm noPrompt rules={r.rules ?? {}} save={(rules) => save({ ...r, rules })} />
              {!s.pipelines.some((p) => p.stages.some((st) => st.agents?.some((a) => a.role === r.id))) && s.roles.length > 1 &&
                <button className="btn btn-danger" onClick={() => saveSettings({ roles: s.roles.filter((x) => x.id !== r.id) })}><Trash2 size={15} />Remove role</button>}
            </div>
          )}
        </div>
      ))}
      <button className="btn btn-quiet mt-5" onClick={() => { const id = `role-${Date.now().toString(36)}`; void saveSettings({ roles: [...s.roles, { id, name: "New role", color: COLORS[s.roles.length % COLORS.length], tools: "read", prompt: "" }] }); setOpen(id); }}><Plus size={16} />Add a role</button>
    </>
  );
}

function Freedom({ s }: { s: S }) {
  const g = s.general, save = (p: Partial<S["general"]>) => saveSettings({ general: { ...g, ...p } });
  return (
    <>
      <Row title="In new chats" about="You can still change it for a single chat, in the message box."><div className="w-56"><Picker plain wide align="right" label="Permission" value={g.permission} options={PERMISSIONS} onChange={(p) => save({ permission: p as typeof g.permission })} /></div></Row>
      <Row title="All my files" about={HERE ? "Every AI you connect may work in your shared storage, not only in its project folder. Android has to allow it too." : "Every AI you connect may read and change files anywhere on this PC, not only in the workspace. What they read is sent to that AI's company, unless the model runs on this PC."}><Switch label="All my files" on={g.file_access === "all"} onChange={(on) => save({ file_access: on ? "all" : "workspace" })} /></Row>
      {HERE && <><DevicePermissions /><Row title="Use OmniHub on a PC instead" about="This device then becomes the remote. Your chats here stay on this device."><button className="btn btn-quiet h-9" onClick={() => setPlace(null)}>Switch</button></Row></>}
    </>
  );
}

function General({ s }: { s: S }) {
  const g = s.general, save = (p: Partial<S["general"]>) => saveSettings({ general: { ...g, ...p } });
  return (
    <>
      {UPDATES && <Row title="Update by itself" about={HERE ? "New versions install a few minutes after you leave OmniHub. Before Android 12, and the first time, Android asks you to confirm." : "New versions install when nobody is using this PC, or when you quit OmniHub."}><Switch label="Update by itself" on={g.auto_update !== false} onChange={(auto_update) => save({ auto_update })} /></Row>}
      <Row title="Enter sends the message" about="Turned off, Enter starts a new line, and Ctrl and Enter send."><Switch label="Enter sends the message" on={g.enter !== false} onChange={(enter) => save({ enter })} /></Row>
      {window.omni && <><Row title="Tell me when work is done" about="Windows shows a silent note when a chat is finished or needs your answer while you are doing something else."><Switch label="Tell me when work is done" on={g.notify !== false} onChange={(notify) => save({ notify })} /></Row>
      <Row title="Keep this PC awake while it works" about="The PC does not fall asleep in the middle of a long job. Afterwards it sleeps as usual."><Switch label="Keep this PC awake while it works" on={g.awake !== false} onChange={(awake) => save({ awake })} /></Row></>}
    </>
  );
}

function RulesTab({ s }: { s: S }) {
  const providers = useStore((x) => x.providers);
  const [model, setModel] = useState("");
  const all = modelOptions(providers);
  return (
    <>
      <h3 className="mb-3 text-[15px] font-semibold">For everyone</h3><RulesForm rules={s.global_rules} save={(global_rules) => saveSettings({ global_rules })} />
      <h3 className="mb-1 mt-9 text-[15px] font-semibold">For one model</h3><p className="mb-3 text-[13px] text-dim">Rules for a role are under Team.</p>
      <div className="mb-4 max-w-sm"><Picker plain wide search label="Choose a model" value={model} options={all.map((o) => (s.model_rules[o.value] ? { ...o, hint: "Has rules" } : o))} onChange={setModel} /></div>
      {model && <RulesForm key={model} rules={s.model_rules[model] ?? {}} save={(r) => saveSettings({ model_rules: { ...s.model_rules, [model]: r } })} />}
    </>
  );
}

interface Preset { name: string; group: string; transport: McpServer["transport"]; command?: string; args?: string[]; url?: string; about: string; sign: "" | "browser" | "key" }
const STATE: Record<string, string> = { ready: "Ready", connecting: "Connecting", signing: "Waiting for you to sign in, in your browser", signin: "Needs your sign-in", error: "Failed", off: "Off", blocked: "Blocked by Local only", stopped: "Stopped" };

function Plugins() {
  const mcp = useStore((x) => x.app!.mcp);
  const [all, setAll] = useState<{ groups: string[]; plugins: Preset[]; node: boolean } | null>(null);
  const [find, setFind] = useState("");
  const [busy, setBusy] = useState("");
  const [key, setKey] = useState<{ name: string; value: string } | null>(null);
  const [f, setF] = useState({ name: "", transport: (HERE ? "http" : "stdio") as McpServer["transport"], target: "", secrets: "" });
  const [form, setForm] = useState(false);
  useEffect(() => { void attempt(call<NonNullable<typeof all>>("GET", "/mcp/presets")).then((p) => p && setAll(p)); }, []);
  const add = async () => {
    const parts = f.target.match(/"[^"]*"|\S+/g)?.map((x) => x.replace(/^"|"$/g, "")) ?? [];
    const pairs = Object.fromEntries(f.secrets.split("\n").map((l) => l.split(/[=:](.*)/s).slice(0, 2).map((x) => x.trim())).filter((x) => x[0] && x[1]));
    const body = f.transport === "stdio" ? { command: parts[0], args: parts.slice(1), env: pairs } : { url: f.target.trim(), headers: pairs };
    if (await attempt(call("POST", "/mcp", { name: f.name, transport: f.transport, ...body }))) { setForm(false); setF({ ...f, name: "", target: "", secrets: "" }); }
  };
  const connect = async (p: Preset, secret = "") => {
    if (p.sign === "key" && !secret) return setKey({ name: p.name, value: "" });
    setBusy(p.name);
    await attempt(call("POST", "/mcp", { ...p, ...(secret ? { headers: { Authorization: `Bearer ${secret}` } } : {}) }), p.sign === "browser" ? `Sign in to ${p.name} on the page that opens.` : undefined);
    setBusy(""); setKey(null);
  };
  const w = find.trim().toLowerCase(), open = (all?.plugins ?? []).filter((p) => !mcp.some((m) => m.name === p.name) && (!w || `${p.name} ${p.about} ${p.group}`.toLowerCase().includes(w)));
  return (
    <>
      {mcp.map((m) => (
        <Row key={m.id} title={m.name} about={<><span className={m.state === "ready" ? "text-good" : m.state === "error" ? "text-bad" : m.state === "signin" || m.state === "signing" ? "text-warn" : ""}>{STATE[m.state] ?? m.state}</span>{m.tools.length > 0 && `, ${m.tools.length} ${m.tools.length === 1 ? "tool" : "tools"}`}{m.error && <span className="block text-bad">{m.error}</span>}</>}>
          <div className="flex items-center gap-2">{(m.state === "signin" || m.state === "error") && <button className="btn btn-quiet h-8" onClick={() => attempt(call("POST", `/mcp/${m.id}/signin`))}>{m.state === "signin" ? "Sign in" : "Try again"}</button>}
            <Switch label={`Use ${m.name}`} on={m.enabled} onChange={(enabled) => attempt(call("PATCH", `/mcp/${m.id}`, { enabled }))} />
            <button className="icon-btn" aria-label={`Remove ${m.name}`} title="Remove" onClick={() => attempt(call("DELETE", `/mcp/${m.id}`))}><Trash2 size={15} /></button></div>
        </Row>
      ))}
      <div className={cx("flex flex-wrap items-center gap-3", mcp.length > 0 && "mt-8")}>
        <input type="search" className="field min-w-0 flex-1 basis-56" aria-label="Search plugins" placeholder={`Search ${all?.plugins.length ?? ""} plugins`} value={find} onChange={(e) => setFind(e.target.value)} />
        <button className="btn btn-quiet" onClick={() => setForm(!form)}><Plus size={16} />Add your own</button>
      </div>
      <p className="mt-2 text-[13px] text-dim">What your AIs ask a plugin goes to the company behind it. A plugin that sends, deletes or pays asks you first.</p>
      {form && (
        <form className="mt-4 space-y-3 rounded-2xl border border-edge p-4" onSubmit={(e) => { e.preventDefault(); void add(); }}>
          <p className="text-[13px] text-warn">A plugin works with your permissions. Only add ones you trust.</p>
          <div className="grid gap-3 sm:grid-cols-2"><input className="field" required placeholder="Name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
            {!HERE && <Picker plain label="Type" value={f.transport} onChange={(t) => setF({ ...f, transport: t as McpServer["transport"] })} options={[{ value: "stdio", label: "Program on this PC" }, { value: "http", label: "Web address" }, { value: "sse", label: "Web address (older SSE)" }]} />}</div>
          <input className="field" required placeholder={f.transport === "stdio" ? "npx -y some-mcp-server" : "https://example.com/mcp"} value={f.target} onChange={(e) => setF({ ...f, target: e.target.value })} />
          <textarea className="field min-h-16" spellCheck={false} placeholder={f.transport === "stdio" ? "Secret settings, one per line: NAME=value" : "Headers, one per line: Name: value"} value={f.secrets} onChange={(e) => setF({ ...f, secrets: e.target.value })} />
          <div className="flex gap-2"><button className="btn btn-main">Add plugin</button><button type="button" className="btn btn-bare" onClick={() => setForm(false)}>Cancel</button></div>
        </form>
      )}
      {all?.groups.map((g) => { const list = open.filter((p) => p.group === g); return !!list.length && (
        <section key={g} className="mt-8">
          <h3 className="mb-1 text-[15px] font-semibold">{g}</h3>
          {g === "On this PC" && !all.node && <p className="mb-1 text-[13px] text-warn">These need Node.js, which is not on this PC yet.</p>}
          <div className="grid gap-x-10 sm:grid-cols-2">{list.map((p) => (
            <div key={p.name} className="flex items-center gap-4 border-b border-line py-3">
              <div className="min-w-0 flex-1"><div className="font-medium">{p.name}</div><div className="text-[13px] text-dim">{p.about}</div>
                {key?.name === p.name && <form className="mt-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); if (key.value.trim()) void connect(p, key.value.trim()); }}>
                  <input autoFocus type="password" autoComplete="off" className="field h-8 min-w-0" aria-label={`Access key for ${p.name}`} placeholder={`Access key from ${p.name}`} value={key.value} onChange={(e) => setKey({ ...key, value: e.target.value })} /><button className="btn btn-main h-8">Save</button></form>}
              </div>
              {key?.name !== p.name && <button className="btn btn-quiet h-8 shrink-0" disabled={busy === p.name || (p.transport === "stdio" && !all.node)} aria-label={`${p.sign ? "Sign in to" : "Add"} ${p.name}`} onClick={() => connect(p)}>{p.sign === "browser" ? "Sign in" : p.sign === "key" ? "Use a key" : "Add"}</button>}
            </div>))}</div>
        </section>); })}
      {all && !open.length && <p className="mt-6 text-dim">{w ? `No plugin fits “${find.trim()}”. If the service has an MCP address, add it with “Add your own”.` : "You have added all of them."}</p>}
    </>
  );
}

const THINKS = [{ value: "auto", label: "By itself", hint: "Quick for small things, longer for big ones" }, { value: "low", label: "Quick", hint: "Fastest answers" }, { value: "medium", label: "Careful" }, { value: "high", label: "Thorough", hint: "Slower, better at hard tasks" }, { value: "max", label: "As hard as it can", hint: "Slowest, uses the most of your plan" }];
const TALKS = [{ value: "quiet", label: "Rarely", hint: "Only when it is done or needs you" }, { value: "some", label: "Now and then", hint: "At most every few minutes" }, { value: "much", label: "Often", hint: "After each part of a long job" }];

function HelperTab({ s }: { s: S }) {
  const a = s.agent, c = s.computer;
  return (
    <>
      <Row title="Speed and AI" about="Which AI it uses, and how quickly it moves."><div className="flex flex-wrap justify-end gap-1"><AgentPickers /></div></Row>
      <Row title="How hard it thinks" about="Harder thinking solves more, but takes longer."><div className="w-56"><Picker plain wide align="right" label="How hard it thinks" value={a.think ?? "auto"} options={THINKS} onChange={(think) => saveAgent({ think: think as S["agent"]["think"] })} /></div></Row>
      <Row title="Reports during long jobs" about={`${a.name} always answers when you talk to it. This is only about what it tells you by itself.`}><div className="w-56"><Picker plain wide align="right" label="Reports during long jobs" value={a.talk ?? "some"} options={TALKS} onChange={(talk) => saveAgent({ talk: talk as S["agent"]["talk"] })} /></div></Row>
      <Row title="Use the screen only when needed" about="It first tries quicker ways, such as opening a page directly or reading a window's text, and takes a picture of the screen only if that is not enough."><Switch label="Use the screen only when needed" on={a.calm !== false} onChange={(calm) => saveAgent({ calm })} /></Row>
      {HERE && <Row title="Step limit" about="The most steps it takes for one request."><Num label="Step limit" unit="steps" value={c.overlay_max_steps} onSave={(overlay_max_steps) => saveSettings({ computer: { ...c, overlay_max_steps } })} /></Row>}
      <Row title="Santa hat" about="From December 1 to January 6, its box wears one."><Switch label="Santa hat" on={a.hat !== false} onChange={(hat) => saveAgent({ hat })} /></Row>
      <p className="mt-6 max-w-[60ch] text-[13px] text-dim">Say “pause” and it holds still until you say “{a.name}”. Say “stop listening” and it stops hearing you until then.</p>
    </>
  );
}

function Computer({ s }: { s: S }) {
  const c = s.computer;
  const save = async (p: Partial<S["computer"]>) => { await saveSettings({ computer: { ...c, ...p } }); window.omni?.reloadHotkeys(); };
  return (
    <>
      <Row title="Stop shortcuts" about="Stops all mouse and keyboard control at once. Ctrl Shift Esc also opens Task Manager, because Windows owns that shortcut. Pushing the mouse into the top left corner works too." stack>
        <Text label="Stop shortcuts" value={c.kill_hotkeys.join(", ")} onSave={(v) => { const l = v.split(",").map((x) => x.trim().toLowerCase()).filter(Boolean); if (l.length) void save({ kill_hotkeys: l }); }} /></Row>
      <Row title="Omni Agent shortcut" about="Shows or hides its box from any app."><Text label="Omni Agent shortcut" value={c.overlay_hotkey} onSave={(overlay_hotkey) => save({ overlay_hotkey })} /></Row>
      <Row title="Screen" about="1 is your main screen."><Num label="Screen" value={c.monitor} onSave={(monitor) => save({ monitor })} /></Row>
      <Row title="Pause between actions" about="Raise this if an app misses clicks."><Num label="Pause between actions" unit="ms" value={c.action_delay_ms} onSave={(action_delay_ms) => save({ action_delay_ms })} /></Row>
      <Row title="Ask Omni Agent to check with me" about="Turned off, it uses the mouse and keyboard without asking at each step."><Switch label="Ask Omni Agent to check with me" on={!s.agent.ready} onChange={(v) => saveSettings({ agent: { ...s.agent, ready: !v } })} /></Row>
      <Row title="Screen checks" about="How often Omni Agent looks while it waits for something to change."><Num label="Checks per second" unit="per second" value={c.overlay_fps} onSave={(overlay_fps) => save({ overlay_fps })} /></Row>
      <Row title="Step limit" about="The most steps Omni Agent takes for one request."><Num label="Step limit" unit="steps" value={c.overlay_max_steps} onSave={(overlay_max_steps) => save({ overlay_max_steps })} /></Row>
      <Row title="Game input" about="Sends keys the way games expect them. Omni Agent always does. Online games with anti-cheat may ban accounts for automated input, so keep this to single-player games."><Switch label="Game input" on={c.game_input} onChange={(game_input) => save({ game_input })} /></Row>
    </>
  );
}

function Limits({ s }: { s: S }) {
  const l = s.limits, save = (p: Partial<S["limits"]>) => saveSettings({ limits: { ...l, ...p } });
  return (
    <>
      {!HERE && <Row title="Cost per run" about="Counted for models with a known price. Signed-in apps bill through your plan and may not report a cost. 0 means no limit."><Num label="Cost per run" unit="US dollars" value={l.max_cost_per_run} onSave={(max_cost_per_run) => save({ max_cost_per_run })} /></Row>}
      <Row title="Tokens per run" about="0 means no limit."><Num label="Tokens per run" unit="tokens" value={l.max_tokens_per_run} onSave={(max_tokens_per_run) => save({ max_tokens_per_run })} /></Row>
      <Row title="Steps per reply" about="How many times an agent may use tools before it has to answer."><Num label="Steps per reply" unit="steps" value={l.max_steps} onSave={(max_steps) => save({ max_steps })} /></Row>
      {!HERE && <><Row title="Time per model call"><Num label="Time per model call" unit="seconds" value={l.call_timeout_s} onSave={(call_timeout_s) => save({ call_timeout_s })} /></Row>
      <Row title="Time per command"><Num label="Time per command" unit="seconds" value={l.shell_timeout_s} onSave={(shell_timeout_s) => save({ shell_timeout_s })} /></Row>
      <Row title="Retries" about="After a network or server problem."><Num label="Retries" unit="times" value={l.retries} onSave={(retries) => save({ retries })} /></Row></>}
    </>
  );
}

function Devices({ s }: { s: S }) {
  const [d, setD] = useState<{ urls: { address: string; link: string; qr: string }[]; listening: boolean } | null>(null);
  const on = s.general.allow_lan;
  useEffect(() => { if (on) void attempt(call<NonNullable<typeof d>>("GET", "/devices")).then(setD); }, [on]);
  if (!window.omni) return <Row title="Paired with your PC" about="Unpairing removes the saved access from this device."><button className="btn btn-danger" onClick={forgetPair}>Unpair</button></Row>;
  return (
    <>
      <Row title="Allow devices on this network" about="Anyone with the code below can use your agents, and through them this PC. Use it only on a network you trust, because traffic is not encrypted. Restart OmniHub after changing this."><Switch label="Allow devices on this network" on={on} onChange={(allow_lan) => saveSettings({ general: { ...s.general, allow_lan } })} /></Row>
      {on && d && !d.listening && <div className="flex items-center gap-4 py-4"><span className="text-warn">Restart OmniHub to finish turning this on.</span><button className="btn btn-quiet h-8" onClick={() => window.omni!.restart()}>Restart now</button></div>}
      {on && d?.listening && d.urls.slice(0, 1).map((u) => (
        <div key={u.address} className="flex flex-wrap items-center gap-6 py-5"><img alt="Pairing code" className="size-44 rounded-xl bg-white p-2" src={`data:image/svg+xml;utf8,${encodeURIComponent(u.qr)}`} />
          <div className="min-w-0 max-w-sm flex-1"><p className="font-medium">Scan this with your phone's camera</p><p className="mt-1 text-dim">OmniHub opens there right away, and offers the Android app. Chromebooks and tablets can open the copied link.</p>
            <div className="mt-3 flex items-center gap-1 rounded-lg border border-edge bg-side py-1 pl-3 pr-1"><span className="min-w-0 flex-1 truncate text-[13px] text-soft">{u.address}</span><CopyButton text={u.link} /></div></div></div>
      ))}
      {on && <button className="btn btn-quiet mt-2" onClick={async () => { await attempt(call("POST", "/devices/reset"), "All devices were unpaired. Restart OmniHub."); }}>Unpair all devices</button>}
    </>
  );
}

function Export() {
  const [path, setPath] = useState("");
  const [from, setFrom] = useState("");
  const [files, setFiles] = useState(false);
  return (
    <>
      <Row title="Export as plain files" about="Chats, team rooms, rules, memories and artifacts, as files you can read. They are not locked. Keys are never included." stack>
        <div className="flex gap-2"><input className="field" placeholder="Leave empty to use OmniHub's own exports folder" value={path} onChange={(e) => setPath(e.target.value)} />
          {window.omni && <button className="btn btn-quiet" onClick={async () => setPath((await window.omni!.pickFolder()) ?? path)}>Choose</button>}
          <button className="btn btn-main" onClick={async () => { const r = await attempt(call<{ path: string }>("POST", "/export", { path, files }), "Exported"); if (r) window.omni?.reveal(r.path); }}>Export</button></div>
        <label className="mt-3 flex w-fit items-center gap-2.5 text-soft"><input type="checkbox" className="size-4 accent-[var(--role)]" checked={files} onChange={(e) => setFiles(e.target.checked)} />Also copy the files in my workspaces</label></Row>
      <Row title="Import plain files" about="Adds chats and memories from an OmniHub export. Nothing you have now is deleted." stack>
        <div className="flex gap-2"><input className="field" placeholder="Folder of an earlier export" value={from} onChange={(e) => setFrom(e.target.value)} />
          {window.omni && <button className="btn btn-quiet" onClick={async () => setFrom((await window.omni!.pickFolder()) ?? from)}>Choose</button>}
          <button className="btn btn-quiet" disabled={!from.trim()} onClick={() => attempt(call("POST", "/import", { path: from, settings: false }), "Chats imported")}>Import</button>
          <button className="btn btn-quiet" disabled={!from.trim()} title="Also replaces your team, rules and limits" onClick={() => attempt(call("POST", "/import", { path: from, settings: true }), "Everything imported")}>With rules</button></div></Row>
    </>
  );
}

export function Settings() {
  const { settings: tab, app, set } = useStore();
  const s = app!.settings;
  const cur = TABS.find((t) => t.id === tab)!;
  useEffect(() => { const k = (e: KeyboardEvent) => e.key === "Escape" && set({ settings: null }); addEventListener("keydown", k); return () => removeEventListener("keydown", k); }, [set]);
  return (
    <div role="dialog" aria-modal aria-label="Settings" className="fixed inset-0 z-40 flex bg-canvas">
      <nav aria-label="Settings" className="flex w-[272px] shrink-0 flex-col gap-0.5 bg-side p-3 max-md:w-14 max-md:p-1.5">
        <div className="drag flex h-10 items-center px-2.5 text-[15px] font-semibold max-md:invisible">Settings</div>
        {TABS.map((t) => <button key={t.id} aria-current={t.id === tab} title={t.label} onClick={() => set({ settings: t.id })} className={cx("flex h-10 items-center gap-3 rounded-lg px-3 text-left font-medium", t.id === tab ? "bg-lift text-ink" : "text-soft hover:bg-raised hover:text-ink")}><t.icon size={17} className="shrink-0" /><span className="max-md:hidden">{t.label}</span></button>)}
        <div className="mt-auto px-3 py-2 text-[12.5px] text-dim max-md:hidden">Version {VERSION}<CheckButton /></div>
      </nav>
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="drag flex h-[52px] shrink-0 items-center justify-end px-3" style={{ paddingRight: window.omni ? 150 : undefined }}><button className="btn btn-quiet h-8" onClick={() => set({ settings: null })}><X size={15} />Close</button></div>
        <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-16"><div className="mx-auto max-w-[760px]">
          <h2 className="text-2xl font-semibold tracking-[-.02em]">{cur.label}</h2><p className="mb-6 mt-1.5 text-dim">{cur.about}</p>
          {tab === "models" && <ProviderList />}{tab === "general" && <General s={s} />}{tab === "freedom" && <Freedom s={s} />}{tab === "team" && <Team s={s} />}{tab === "workflows" && <Workflows s={s} />}{tab === "rules" && <RulesTab s={s} />}{tab === "plugins" && <Plugins />}
          {tab === "helper" && <HelperTab s={s} />}{tab === "computer" && <Computer s={s} />}{tab === "voice" && <VoiceSettings />}{tab === "limits" && <Limits s={s} />}{tab === "devices" && <Devices s={s} />}{tab === "data" && <AccountPage s={s}>{!HERE && <Export />}</AccountPage>}
        </div></div>
      </div>
    </div>
  );
}
