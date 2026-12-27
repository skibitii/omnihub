import { Monitor, MonitorOff, Smartphone } from "lucide-react";
import { useState } from "react";
import { HERE, tellFar } from "../api";
import { useStore } from "../store";
import type { Approval, ThreadConfig } from "../types";
import { Picker } from "./kit";

export interface Pc { id: string; name: string }
/** Who works on this chat when somebody writes here. pc: another PC of theirs. missing: the PC that has its files, when it takes no messages. */
export function usePlace(config: ThreadConfig): { pcs: Pc[]; pc: Pc | null; missing: Pc | null } {
  const a = useStore((s) => s.app?.account), able = useStore((s) => s.providers.some((p) => p.ready && p.allowed));
  const pcs = a?.state === "on" ? a.pcs : [];
  if (config.mode === "overlay" || config.mode === "computer") return { pcs: [], pc: null, missing: null };
  const home = config.home?.kind === "pc" && config.home.id !== a?.me ? config.home : null;
  const place = config.place ?? (home ? home.id : !able && pcs.length ? pcs[0].id : "here"), pc = pcs.find((p) => p.id === place) ?? null;
  return { pcs, pc, missing: !pc && place !== "here" ? { id: place, name: home?.name || "another PC" } : null };
}

export function PlacePicker({ pcs, pc, change }: { pcs: Pc[]; pc: Pc | null; change: (c: Partial<ThreadConfig>) => void }) {
  const here = HERE ? <Smartphone size={15} /> : <Monitor size={15} />;
  return <Picker up label="Where the work happens" icon={pc ? <Monitor size={15} /> : here} value={pc?.id ?? "here"} onChange={(place) => change({ place })}
    options={[{ value: "here", label: HERE ? "On this device" : "On this PC", hint: "With the AIs and files here", icon: here }, ...pcs.map((p) => ({ value: p.id, label: p.name, hint: "With the AIs and files there. It has to be on", icon: <Monitor size={15} /> }))]} />;
}

/** Instead of the text box, when the files of this chat are on a PC that cannot be reached. */
export function Elsewhere({ pc, change }: { pc: Pc; change: (c: Partial<ThreadConfig>) => void }) {
  return (
    <section aria-label="This chat is on another PC" className="flex flex-wrap items-center gap-x-5 gap-y-3 rounded-2xl border border-edge bg-raised p-4">
      <MonitorOff size={20} className="shrink-0 text-dim" />
      <div className="min-w-0 flex-1 basis-64"><p className="font-medium">This chat and its files belong to {pc.name}</p>
        <p className="mt-0.5 text-soft">You can read everything here. To write to it from here, open OmniHub on {pc.name}, then Settings, Account and backup, and turn on "Use this PC from my other devices".</p></div>
      <button className="btn btn-quiet" onClick={() => change({ place: "here" })}>Go on here without its files</button>
    </section>
  );
}

/** How far the work on another PC is, and what it wants to know. */
export function FarCard({ thread, card, change, again }: { thread: string; card: (a: Approval, reply: (action: string) => void) => React.ReactNode; change: (c: Partial<ThreadConfig>) => void; again: (text: string) => void }) {
  const f = useStore((s) => s.app?.account?.far?.[thread]);
  const [text, setText] = useState("");
  if (!f) return null;
  const reply = (kind: string, id: string) => (action: string) => { void tellFar(thread, "answer", { kind, id, action, text }); setText(""); };
  const q = f.state === "question" ? f.question : null;
  if (q?.kind === "approval") return <div className="mb-3"><p className="mb-2 px-1 text-[13px] text-dim">{f.name} asks</p>{card(q, reply("approval", q.id))}</div>;
  if (q) return (
    <section aria-label="The team is waiting for you" className="mb-3 rounded-2xl border border-edge bg-raised p-4">
      <p className="text-[15px]">Your team on {f.name} is waiting for you. Look at the work above, then decide what happens next.</p>
      <textarea className="field mt-3 min-h-20 resize-y" aria-label="Feedback" placeholder="What should change" value={text} onChange={(e) => setText(e.target.value)} />
      <div className="mt-3 flex flex-wrap gap-2"><button className="btn btn-main" onClick={() => reply("check", q.id)("approve")}>Approve</button><button className="btn btn-quiet" disabled={!text.trim()} onClick={() => reply("check", q.id)("changes")}>Request changes</button></div>
    </section>
  );
  const going = f.state === "sending" || f.state === "working";
  const title = { sending: `Reaching ${f.name}`, working: `${f.name} is working on it`, question: "", off: `${f.name} did not answer`, error: `${f.name} could not do it`, lost: `Nothing new from ${f.name} for a while` }[f.state];
  const about = f.state === "sending" ? "This takes up to a minute." : f.state === "off" ? "It is probably off or offline, so your message was taken back. You can still read everything here."
    : f.state === "lost" ? "It may have been switched off. When it is back, you see here how it went." : f.text;
  return (
    <section role="status" className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-3 rounded-2xl border border-edge bg-raised p-4">
      {f.state === "off" ? <MonitorOff size={20} className="shrink-0 text-dim" /> : <Monitor size={20} className={going ? "shrink-0 animate-pulse text-role" : "shrink-0 text-dim"} />}
      <div className="min-w-0 flex-1 basis-56"><p className="font-medium">{title}</p>{going && <p className="truncate text-soft">"{f.sent}"</p>}{about && <p className="line-clamp-3 break-words text-[13px] text-dim">{about}</p>}</div>
      <div className="flex flex-wrap gap-2">
        {going || f.state === "lost" ? <button className="btn btn-quiet h-9" onClick={() => tellFar(thread, "stop")}>{f.state === "lost" ? "Stop waiting" : "Stop"}</button> : <>
          <button className="btn btn-main h-9" onClick={() => { void tellFar(thread, "forget"); again(f.sent); }}>Try again</button>
          {f.state === "off" && <button className="btn btn-quiet h-9" onClick={() => { void tellFar(thread, "forget"); change({ place: "here" }); }}>Go on here</button>}
          <button className="btn btn-bare h-9" onClick={() => tellFar(thread, "forget")}>Close</button></>}
      </div>
    </section>
  );
}
