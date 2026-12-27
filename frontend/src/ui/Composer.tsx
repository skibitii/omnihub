import { ArrowUp, FolderClosed, ImagePlus, Square, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { attempt, HERE, send, sendFar, stopRun, tell, USAGE } from "../api";
import { activeRun, roleOf, useStore } from "../store";
import type { ThreadConfig } from "../types";
import { RunPickers, type Change } from "./Controls";
import { Elsewhere, PlacePicker, usePlace } from "./FarCard";
import { cx, Picker } from "./kit";
import { MicButton } from "./MicButton";

export interface Shot { media_type: string; data: string }
export async function shrink(file: Blob): Promise<Shot> {
  const bmp = await createImageBitmap(file);
  const k = Math.min(1, 1456 / Math.max(bmp.width, bmp.height));
  const c = document.createElement("canvas");
  c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
  c.getContext("2d")!.drawImage(bmp, 0, 0, c.width, c.height);
  return { media_type: "image/jpeg", data: c.toDataURL("image/jpeg", 0.88).split(",")[1] };
}

/** OpenAI asks apps to say when a ChatGPT plan is used, and to explain it once. */
function PlanNote({ model }: { model: string }) {
  const p = useStore((s) => s.providers.find((x) => x.id === "chatgpt" && x.ready && x.allowed));
  const [known, setKnown] = useState(() => localStorage.getItem("omnihub.plan") === "known");
  if (!p || !(model === "auto" || model.startsWith("chatgpt/"))) return null;
  const manage = <a className="text-soft underline decoration-edge underline-offset-4 hover:text-ink" href={USAGE} target="_blank" rel="noreferrer">Manage usage</a>;
  if (known) return <p className="mt-2 flex flex-wrap gap-x-3 px-1 text-[13px] text-dim">Using ChatGPT plan {manage}</p>;
  return (
    <div role="status" className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-3 rounded-2xl bg-raised px-4 py-3">
      <div className="min-w-0 flex-1 basis-64"><p className="font-medium">You're using your ChatGPT plan</p><p className="text-[13px] text-dim">Eligible usage in this app uses your ChatGPT plan. Manage usage in your <a className="text-soft underline decoration-edge underline-offset-4 hover:text-ink" href={USAGE} target="_blank" rel="noreferrer">ChatGPT settings</a>.</p></div>
      <button className="btn btn-quiet h-9" onClick={() => { localStorage.setItem("omnihub.plan", "known"); setKnown(true); }}>Got it</button>
    </div>
  );
}

export function Composer(props: { config: ThreadConfig; change: Change; workspace: string | null; setWorkspace?: (id: string) => void }) {
  const agent = useStore((s) => s.app?.settings.agent.model ?? "auto");
  const { pc, missing } = usePlace(props.config);
  if (missing) return <Elsewhere pc={missing} change={props.change} />;
  return <><Box {...props} />{!pc && <PlanNote model={props.config.mode === "overlay" ? agent : props.config.model} />}</>;
}

function Box({ config, change, workspace, setWorkspace }: { config: ThreadConfig; change: Change; workspace: string | null; setWorkspace?: (id: string) => void }) {
  const { app, providers, threadId, toast, set } = useStore();
  const enter = app?.settings.general.enter !== false;
  const [text, setText] = useState("");
  const [shots, setShots] = useState<Shot[]>([]);
  const [busy, setBusy] = useState(false);
  const [hearing, setHearing] = useState("");
  const [sent, setSent] = useState(0);
  const join = (a: string, b: string) => (b ? `${a}${a && !/\s$/.test(a) ? " " : ""}${b}` : a);
  const area = useRef<HTMLTextAreaElement>(null);
  const file = useRef<HTMLInputElement>(null);
  const run = activeRun(app, threadId);
  const { pcs, pc } = usePlace(config);
  const role = roleOf(app, config.role), agent = config.mode === "overlay", talk = run?.status === "running";
  useEffect(() => { area.current?.focus(); }, [threadId]);
  useEffect(() => { const a = area.current; if (a) { a.style.height = "0"; a.style.height = `${Math.min(a.scrollHeight, 260)}px`; } }, [text, hearing]);
  useEffect(() => {
    const fill = (e: Event) => { setText((e as CustomEvent<string>).detail); area.current?.focus(); };
    addEventListener("omni:prompt", fill); return () => removeEventListener("omni:prompt", fill);
  }, []);
  const add = async (files: Iterable<File>) => {
    for (const f of files) if (f.type.startsWith("image/")) try { const s = await shrink(f); setShots((x) => [...x, s].slice(0, 6)); } catch { toast("That image could not be read.", "error"); }
  };
  const go = async () => {
    if ((!text.trim() && !shots.length) || busy || (run && !talk)) return;
    if (!pc && !providers.some((p) => p.ready && p.allowed)) { toast("Connect a model first."); set({ settings: "models" }); return; }
    setBusy(true); setSent((n) => n + 1);
    const ok = await attempt((pc ? sendFar(text.trim() || "Look at this image.", shots, config, pc) : agent ? tell(text.trim() || "Look at this image.", shots) : send(text.trim() || "Look at this image.", shots, config, workspace)).then(() => true));
    if (ok) { setText(""); setShots([]); }
    setBusy(false);
  };
  const hint = pc ? `Write to ${pc.name}` : talk ? (agent ? "Tell it something while it works" : "Add something. The work goes on") : run?.status === "awaiting_human" ? "Answer the check-in above to continue" : run ? (config.mode === "auto" ? "OmniHub is working on it" : config.mode === "pipeline" ? "The team is working" : `${role.name} is working`) : { auto: "Describe what you want", chat: `Message ${role.name}`, pipeline: "Describe what the team should build", computer: "What should be done on this PC?", overlay: `What should I do on this ${HERE ? "device" : "computer"}?` }[config.mode];
  return (
    <div onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); void add(e.dataTransfer.files); }}
      className="rounded-2xl border border-edge bg-raised transition-colors focus-within:border-[color-mix(in_srgb,var(--role)_60%,var(--color-edge))]">
      {!!shots.length && <div className="flex flex-wrap gap-2 px-3 pt-3">{shots.map((s, i) => (
        <div key={i} className="relative"><img src={`data:${s.media_type};base64,${s.data}`} alt={`Attachment ${i + 1}`} className="h-16 rounded-lg" />
          <button aria-label="Remove image" className="absolute -right-1.5 -top-1.5 grid size-5 place-items-center rounded-full bg-edge" onClick={() => setShots(shots.filter((_, n) => n !== i))}><X size={12} /></button></div>
      ))}</div>}
      <textarea ref={area} rows={1} value={join(text, hearing)} placeholder={hint} aria-label={hint} disabled={run?.status === "awaiting_human"} onChange={(e) => setText(e.target.value)}
        onPaste={(e) => { if (e.clipboardData.files.length) { e.preventDefault(); void add(e.clipboardData.files); } }}
        onKeyDown={(e) => { if (e.key === "Enter" && (enter ? !e.shiftKey : e.ctrlKey || e.metaKey) && !e.nativeEvent.isComposing) { e.preventDefault(); void go(); } }}
        className="block w-full resize-none bg-transparent px-4 pb-1 pt-3.5 text-[15px] leading-relaxed outline-none placeholder:text-dim" />
      <div className="flex items-center gap-1 px-2 pb-2">
        <button className="icon-btn" aria-label="Attach an image" title="Attach an image" onClick={() => file.current?.click()}><ImagePlus size={17} /></button>
        <MicButton off={`${threadId}${sent}`} hearing={setHearing} said={(t) => setText((x) => join(x, t))} />
        <input ref={file} type="file" accept="image/*" multiple hidden onChange={(e) => { void add(e.target.files ?? []); e.target.value = ""; }} />
        {!!pcs.length && <PlacePicker pcs={pcs} pc={pc} change={change} />}
        {setWorkspace && app && !agent && !pc && <Picker up label="Workspace" icon={<FolderClosed size={15} />} value={workspace ?? ""} onChange={setWorkspace}
          options={app.workspaces.map((w) => ({ value: w.id, label: w.name, hint: w.path, icon: <FolderClosed size={15} /> }))} />}
        <div className="ml-auto mr-1 flex min-w-0 items-center max-md:hidden">{!pc && <RunPickers up config={config} change={change} />}</div>
        <div className="ml-auto md:hidden" />
        {run?.status === "running" && !(talk && text.trim())
          ? <button className="grid size-9 place-items-center rounded-xl bg-lift hover:bg-edge" aria-label="Stop" title="Stop" onClick={() => stopRun(run.id)}><Square size={14} fill="currentColor" /></button>
          : <button disabled={(!text.trim() && !shots.length) || busy || (!!run && !talk)} aria-label="Send" title="Send" onClick={go}
              className={cx("grid size-9 place-items-center rounded-xl text-canvas transition-colors disabled:bg-lift disabled:text-dim", "bg-role")}><ArrowUp size={18} strokeWidth={2.4} /></button>}
      </div>
    </div>
  );
}
