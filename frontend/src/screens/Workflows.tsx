import { ArrowDown, ArrowLeft, ArrowUp, Copy, Eye, Loader2, Plus, Trash2, Wand2 } from "lucide-react";
import { useEffect, useState } from "react";
import { attempt, call, HERE, openThread, saveSettings } from "../api";
import { roleOf, useStore } from "../store";
import type { Pipeline, Settings, Stage } from "../types";
import { modelOptions } from "../ui/Controls";
import { cx, Dot, Picker, roleStyle } from "../ui/kit";
import { Field, Text } from "./Settings";

const id = (p: string) => p + Math.random().toString(36).slice(2, 8);
const people = (stage: string, roles: string[], model: string) => roles.map((role) => ({ role, output: `${stage}_${role.replace(/\W/g, "_")}`, model }));

function Steps({ flow, size = 9 }: { flow: Pipeline; size?: number }) {
  const app = useStore((s) => s.app);
  return <span className="flex items-center gap-1.5" aria-hidden>{flow.stages.map((s) => (
    <span key={s.id} className="flex -space-x-0.5">{s.human ? <Dot color="#ededf0" size={size} /> : (s.agents ?? []).map((a) => <Dot key={a.output} color={roleOf(app, a.role).color} size={size} />)}</span>))}</span>;
}

function Step({ s, at, flow, save }: { s: Stage; at: number; flow: Pipeline; save: (stages: Stage[]) => void }) {
  const { app, providers } = useStore();
  const all = flow.stages, roles = app!.settings.roles, mine = s.agents ?? [], model = mine[0]?.model ?? "";
  const put = (p: Partial<Stage>) => save(all.map((x) => (x.id === s.id ? { ...x, ...p } : x)));
  const move = (by: number) => { const l = [...all]; l.splice(at, 1); l.splice(at + by, 0, s); save(clean(l)); };
  const canMove = (by: number) => { const l = [...all]; l.splice(at, 1); l.splice(at + by, 0, s); return at + by >= 0 && at + by < all.length && !l[0].human; };
  const pick = (role: string) => {
    const now = mine.map((a) => a.role), next = now.includes(role) ? now.filter((r) => r !== role) : [...now, role];
    if (next.length) put({ agents: people(s.id, next, model) });
  };
  const earlier = all.slice(0, at).filter((x) => !x.human);
  const color = s.human ? "#ededf0" : roleOf(app, mine[0]?.role).color;
  return (
    <li className="relative pb-7 pl-8" style={roleStyle(color)}>
      {at < all.length - 1 && <span aria-hidden className="absolute bottom-0 left-[7px] top-4 w-[2px] bg-role opacity-45" />}
      <span aria-hidden className="absolute left-0 top-[11px] grid size-4 place-items-center"><Dot color={color} size={11} /></span>
      <div className="flex items-center gap-1">
        <div className="min-w-0 flex-1"><Text label={`Name of step ${at + 1}`} value={s.title} onSave={(title) => title.trim() && put({ title: title.trim() })} /></div>
        <button className="icon-btn" aria-label={`Move ${s.title} up`} title="Move up" disabled={!canMove(-1)} onClick={() => move(-1)}><ArrowUp size={15} /></button>
        <button className="icon-btn" aria-label={`Move ${s.title} down`} title="Move down" disabled={!canMove(1)} onClick={() => move(1)}><ArrowDown size={15} /></button>
        <button className="icon-btn" aria-label={`Remove ${s.title}`} title="Remove" disabled={!all.some((x) => x.id !== s.id && !x.human) || (at === 0 && !!all[1]?.human)} onClick={() => save(clean(all.filter((x) => x.id !== s.id)))}><Trash2 size={15} /></button>
      </div>
      {s.human ? <p className="mt-2 text-[13.5px] text-dim">The team stops here. You look at the work, then approve it or say what should change. New apps are installed only after your yes.</p> : (
        <div className="mt-3 space-y-3.5">
          <div role="group" aria-label={`Who does ${s.title}`} className="flex flex-wrap gap-1.5">{roles.map((r) => {
            const on = mine.some((a) => a.role === r.id);
            return <button key={r.id} aria-pressed={on} onClick={() => pick(r.id)} className={cx("flex h-8 items-center gap-2 rounded-full border px-3 text-[13px] font-medium transition-colors", on ? "border-transparent bg-lift text-ink" : "border-line text-dim hover:border-edge hover:text-ink")}><Dot color={on ? r.color : "var(--color-edge)"} />{r.name}</button>;
          })}</div>
          <Text area label={`Task of ${s.title}`} placeholder="What should happen in this step? They already get your request and everything done so far." value={s.prompt ?? ""} onSave={(prompt) => put({ prompt })} />
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="AI for this step"><Picker plain wide search label={`AI for ${s.title}`} value={model} options={[{ value: "", label: "Best AI for the job" }, ...modelOptions(providers)]} onChange={(m) => put({ agents: mine.map((a) => ({ ...a, model: m })) })} /></Field>
            {!!earlier.length && <Field label="If this step finds problems"><Picker plain wide align="right" label={`If ${s.title} finds problems`} value={s.back_to ?? ""} options={[{ value: "", label: "Go on anyway" }, ...earlier.map((x) => ({ value: x.id, label: `Go back to "${x.title}"` }))]} onChange={(back_to) => put({ back_to })} /></Field>}
          </div>
        </div>
      )}
    </li>
  );
}
/** A step can only go back to one that still comes before it. */
const clean = (l: Stage[]) => l.map((s, i) => (s.back_to && !l.slice(0, i).some((x) => x.id === s.back_to) ? { ...s, back_to: "" } : s));

function Editor({ flow, s, close }: { flow: Pipeline; s: Settings; close: () => void }) {
  const save = (p: Partial<Pipeline>) => saveSettings({ pipelines: s.pipelines.map((x) => (x.id === flow.id ? { ...x, ...p } : x)) });
  const add = (human: boolean) => {
    const sid = id("s");
    void save({ stages: [...flow.stages, human ? { id: sid, title: "I look at it", human: true } : { id: sid, title: "New step", prompt: "", agents: people(sid, [s.roles[0].id], "") }] });
  };
  return (
    <>
      <div className="mb-4 flex items-center justify-between gap-3">
        <button className="btn btn-bare -ml-3 h-9" onClick={close}><ArrowLeft size={15} />All workflows</button>
        <button className="btn btn-main h-9" onClick={async () => { await openThread(null); useStore.getState().set({ settings: null, use: flow.id }); }}>Use it</button>
      </div>
      <Field label="Name"><Text label="Name of the workflow" value={flow.name} onSave={(name) => name.trim() && save({ name: name.trim() })} /></Field>
      <ol className="mt-7">{flow.stages.map((x, i) => <Step key={x.id} s={x} at={i} flow={flow} save={(stages) => void save({ stages })} />)}</ol>
      <div className="flex flex-wrap gap-2"><button className="btn btn-quiet" onClick={() => add(false)}><Plus size={16} />Add a step</button><button className="btn btn-quiet" onClick={() => add(true)}><Eye size={16} />Add a look by me</button></div>
      <p className="mt-6 text-[13px] text-dim">Changes are saved as you make them. The last step writes the reply you read.</p>
    </>
  );
}

const IDEAS = HERE ? ["Design the app, show me, build the APK, test it twice", "Plan it, build it, have someone else check for bugs"]
  : ["Design it, show me, build the Windows app, test it twice", "Two reviewers look for bugs, then one person fixes them"];

export function Workflows({ s }: { s: Settings }) {
  const set = useStore((x) => x.set), flowId = useStore((x) => x.flow);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const flow = s.pipelines.find((p) => p.id === flowId);
  useEffect(() => { if (flowId === "new") document.getElementById("describe-flow")?.focus(); }, [flowId]);
  const open = (f: string | null) => set({ flow: f });
  const add = async (p: Pipeline) => { if (await saveSettings({ pipelines: [...s.pipelines, p] })) open(p.id); };
  const draft = async () => {
    setBusy(true);
    const p = await attempt(call<Pipeline>("POST", "/workflows/draft", { text }));
    if (p) { await add(p); setText(""); }
    setBusy(false);
  };
  if (flow) return <Editor key={flow.id} flow={flow} s={s} close={() => open(null)} />;
  return (
    <>
      <form className="mb-8 rounded-2xl border border-edge bg-raised p-4" onSubmit={(e) => { e.preventDefault(); void draft(); }}>
        <label htmlFor="describe-flow" className="text-[15px] font-semibold">Describe how your team should work</label>
        <textarea id="describe-flow" className="field mt-3 min-h-20 resize-y leading-relaxed" placeholder="Who does what, in which order, and where you want to look at it" value={text} onChange={(e) => setText(e.target.value)} />
        <div className="mt-2 flex flex-col items-start">{IDEAS.map((i) => <button key={i} type="button" className="-ml-2 rounded-lg px-2 py-1 text-left text-[13px] text-dim hover:bg-lift hover:text-ink" onClick={() => setText(i)}>{i}</button>)}</div>
        <div className="mt-3 flex flex-wrap gap-2"><button className="btn btn-main" disabled={text.trim().length < 3 || busy}>{busy ? <Loader2 size={15} className="animate-spin" /> : <Wand2 size={15} />}{busy ? "Making it" : "Make the workflow"}</button>
          <button type="button" className="btn btn-bare" onClick={() => { const a = id("s"); void add({ id: id("wf-"), name: "My workflow", plain: true, stages: [{ id: a, title: "Do it", prompt: "", agents: people(a, [s.roles[0].id], "") }] }); }}>Start from scratch</button></div>
      </form>
      {s.pipelines.map((p) => (
        <div key={p.id} className="flex items-center gap-1 border-b border-line last:border-0">
          <button className="min-w-0 flex-1 py-3.5 text-left" onClick={() => open(p.id)}>
            <span className="flex flex-wrap items-center gap-x-3 gap-y-1"><span className="font-medium">{p.name}</span><Steps flow={p} /></span>
            <span className="mt-0.5 block truncate text-[13px] text-dim">{p.stages.map((x) => x.title).join(", ")}</span>
          </button>
          <button className="icon-btn" aria-label={`Copy ${p.name}`} title="Copy" onClick={() => add({ ...structuredClone(p), id: id("wf-"), name: `${p.name} copy` })}><Copy size={15} /></button>
          {s.pipelines.length > 1 && <button className="icon-btn" aria-label={`Delete ${p.name}`} title="Delete" onClick={() => { if (confirm(`Delete the workflow "${p.name}"?`)) void saveSettings({ pipelines: s.pipelines.filter((x) => x.id !== p.id) }); }}><Trash2 size={15} /></button>}
        </div>
      ))}
    </>
  );
}
