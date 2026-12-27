import { question } from "../asking";
import { MicOff, Pause, Play, Square, Trash2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { isName, wantsGo, wantsPause, wantsSleep, wantsWake } from "../asleep";
import { festive as season } from "../festive";
import { Hat } from "../hat";
import { AGENT_CONFIG, answer, attempt, call, HERE, killAll, openThread, saveAgent, saveVoice, tell } from "../api";
import { OMNI, useStore } from "../store";
import type { Mark as Drawn, Routine, Timer } from "../types";
import { useAllowed } from "../ui/allowed";
import { AgentPickers } from "../ui/Controls";
import { Composer } from "../ui/Composer";
import { cx, roleStyle, Row, Switch } from "../ui/kit";
import { Prose } from "../ui/Transcript";
import { echo, headphones, hush, speak, speaking, warm } from "../speak";
import { chime, Mic, type Heard } from "../voice";
import { ApprovalCard } from "./Main";
import { VoiceSettings } from "./Voice";

const keys = (s: string) => s.replace("Control", "Ctrl").split("+").map((k) => k[0].toUpperCase() + k.slice(1)).join(" ");

/** The one-time OK. After it, Omni Agent does not ask at each step. */
function Allow({ small }: { small?: boolean }) {
  const [busy, setBusy] = useState(false);
  return (
    <section aria-label="Give Omni Agent control" style={roleStyle(OMNI.color)} className={cx("rounded-2xl border border-edge bg-raised", small ? "p-3.5" : "p-5")}>
      <h2 className={cx("font-semibold", !small && "text-lg")}>May Omni Agent use your {HERE ? "screen" : "mouse and keyboard"}?</h2>
      <p className={cx("mt-1.5 max-w-[60ch] text-soft", small && "text-[13px]")}>It {HERE ? "reads your screen, taps, swipes and types" : "sees your screen, clicks, drags and types"} by itself, and does not ask before each step. {HERE ? "What is on your screen while it works goes" : "Pictures"}{!HERE && " of your screen go"} to the AI you connected, so close what you want to keep private.</p>
      <p className={cx("mt-2 max-w-[60ch] text-dim", small && "text-[13px]")}>It checks with you before it buys, sends, posts or deletes something, and is told to leave passwords to you. AIs can make mistakes, so stay near when it matters.</p>
      <button className="btn btn-main mt-4" disabled={busy} onClick={async () => { setBusy(true); await saveAgent({ ready: true }); setBusy(false); }}>Give it control</button>
    </section>
  );
}

/** Android's own switches. It works without them too, but then it can only talk, open things and set timers. */
function Switches() {
  const a = useAllowed(), name = useStore((s) => s.app!.settings.agent.name), [tried, setTried] = useState(false);
  if (!a || a.helper) return null;
  return (
    <section style={roleStyle(OMNI.color)} className="mb-6 rounded-2xl border border-edge bg-raised p-5">
      <h2 className="text-lg font-semibold">Let {name} use your screen</h2>
      <p className="mt-1.5 max-w-[60ch] text-soft">Android opens its settings. Tap “OmniHub helper” there and switch it on. A small round button then stays at the edge of your screen, on top of every app. Tap it to talk to {name}.</p>
      <p className="mt-2 max-w-[60ch] text-dim">It reads the screen, takes pictures of it, taps and types, only while it works on something you asked for.</p>
      <button className="btn btn-main mt-4" onClick={() => { setTried(true); void attempt(call("POST", "/device/allow", { what: "helper" })); }}>Open Android's settings</button>
      {tried && <p className="mt-4 max-w-[60ch] text-[13px] text-dim">Android says “Restricted setting”? It does that for apps from outside the Play Store. <button className="text-soft underline decoration-edge underline-offset-4" onClick={() => attempt(call("POST", "/device/allow", { what: "app" }))}>Open the app info</button>, tap the three dots at the top, choose “Allow restricted settings”, then come back and try again. With Android's Advanced Protection turned on, it cannot be switched on.</p>}
    </section>
  );
}

const IDEAS = HERE ? ["Set a timer for 10 minutes", "Go to Amazon and open my basket", "Show me how to make the text bigger", "Turn on the flashlight", "Open a game of 2048 and beat it"] : ["Open my calendar", "Set a timer for 10 minutes", "Go to Amazon and open my basket", "Show me how to turn on night light", "Open a game of 2048 and beat it"];
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const times = (r: Routine) => !r.when ? "" : `${r.when.days.length === 7 ? "Every day" : r.when.days.join() === "0,1,2,3,4" ? "Weekdays" : r.when.days.map((d) => DAYS[d]).join(", ")} at ${r.when.at}`;

/** What it has learned. It runs these without an AI. */
function Routines() {
  const list = useStore((s) => s.routines), name = useStore((s) => s.app!.settings.agent.name);
  useEffect(() => { void call<Routine[]>("GET", "/agent/routines").then((routines) => useStore.getState().set({ routines })).catch(() => undefined); }, []);
  return (
    <section className="mt-9">
      <h2 className="font-semibold">Routines</h2>
      <p className="mt-1 max-w-[60ch] text-dim">{list.length ? `Say the name of a routine and ${name} runs it at once.` : `After ${name} has done something you do often, say “remember this as movie time”. From then on, “movie time” is enough. It can also run by itself, for example every weekday at 8:00.`}</p>
      {!!list.length && <ul className="mt-2 divide-y divide-line border-y border-line">{list.map((r) => (
        <li key={r.id} className="flex items-center gap-2 py-2">
          <span className="min-w-0 flex-1"><span className="block truncate font-medium text-soft">{r.name}</span><span className="block text-[13px] text-dim">{[`${r.steps.length} ${r.steps.length === 1 ? "step" : "steps"}`, times(r)].filter(Boolean).join(". ")}</span></span>
          <button className="btn btn-bare" onClick={() => attempt(call("POST", `/agent/routines/${r.id}/run`))}><Play size={15} />Run</button>
          <button className="btn btn-bare px-2" aria-label={`Delete ${r.name}`} title="Delete" onClick={() => attempt(call("DELETE", `/agent/routines/${r.id}`))}><Trash2 size={15} /></button>
        </li>))}</ul>}
    </section>
  );
}

/** Sounds it recognizes. They are learned by saying what was just heard. */
function Sounds() {
  const a = useStore((s) => s.app!.settings.agent);
  const [list, setList] = useState<{ name: string; seconds: number }[]>([]);
  const load = () => void call<typeof list>("GET", "/agent/sounds").then(setList).catch(() => undefined);
  useEffect(() => { load(); addEventListener("focus", load); return () => removeEventListener("focus", load); }, []);
  return (
    <section className="mt-9">
      <h2 className="font-semibold">Hearing</h2>
      <Row title="Hear what this PC plays" about={a.hear ? `${a.name} hears games, videos and music, but not through the microphone. The sound is checked on this PC and never saved. When a task needs it, your AI gets a short description or the words that were spoken, not the sound.` : `${a.name} can only see your screen. In games it cannot react to sounds.`}>
        <Switch label="Hear what this PC plays" on={a.hear} onChange={(hear) => saveAgent({ hear })} /></Row>
      {a.hear && <p className="mt-1 max-w-[60ch] text-dim">{list.length ? "It knows these sounds. If it mistakes something for one of them, say so, for example “that wasn’t Rush”." : `Right after a sound in a game, say “that sound was Rush”. From then on ${a.name} knows it, warns you, and reacts at once when it plays for you.`}</p>}
      {a.hear && !!list.length && <ul className="mt-2 divide-y divide-line border-y border-line">{list.map((x) => (
        <li key={x.name} className="flex items-center gap-2 py-2"><span className="min-w-0 flex-1 truncate font-medium text-soft">{x.name}</span>
          <button className="btn btn-bare px-2" aria-label={`Forget ${x.name}`} title="Forget" onClick={async () => { await attempt(call("DELETE", `/agent/sounds/${encodeURIComponent(x.name)}`)); load(); }}><Trash2 size={15} /></button></li>))}</ul>}
    </section>
  );
}

export function AgentHome() {
  const s = useStore((x) => x.app!.settings);
  const [own, setOwn] = useState(s.agent.instructions);
  const a = useAllowed(), place = !HERE ? "computer" : a?.form ?? "device";
  const facts = HERE ? [["Say stop, or tap the red square", "It stops at once."], ["Send, buy, call and delete", "It asks you before it presses such a button."], ["Close its box", "It turns into a round button at the edge. Drag it wherever you like."]]
    : [["Move your mouse", "It waits, and goes on when you let go."], ["Say stop, or press Esc twice", "It stops at once."], ["Send, buy and delete", "It asks you before it presses such a button."],
    ...(window.omni ? [[keys(s.computer.overlay_hotkey), "Opens and closes its box."]] : [])];
  return (
    <div className="flex min-h-0 flex-1 overflow-y-auto px-5"><div className="m-auto w-full max-w-[760px] py-10">
      <h1 className="text-balance text-[clamp(26px,4vw,36px)] font-semibold leading-[1.15] tracking-[-.025em]">Your helper for anything on this {place}</h1>
      <p className="mb-7 mt-2.5 max-w-[60ch] text-[15px] text-dim">Ask it to open something, set a timer, find a page or beat a game. If you ask it to make something, it passes that on to your AI team.</p>
      {s.agent.ready ? <>
        {HERE && <Switches />}
        {(window.omni || HERE) && <div className="mb-6 border-y border-line pb-1"><VoiceSettings brief /></div>}
        <Composer config={AGENT_CONFIG()} change={() => undefined} workspace={null} />
        <div className="mt-2 flex justify-end md:hidden"><AgentPickers /></div>
        <div className="mt-5 flex flex-col items-start gap-0.5">
          {IDEAS.map((t) => <button key={t} className="-ml-2.5 rounded-lg px-2.5 py-1.5 text-left text-dim transition-colors hover:bg-raised hover:text-ink" onClick={() => dispatchEvent(new CustomEvent("omni:prompt", { detail: t }))}>{t}</button>)}
        </div>
        </> : <Allow />}
      {s.agent.ready && window.omni && <><Routines /><Sounds /></>}
      <h2 className="mt-9 font-semibold">You stay in charge</h2>
      <dl className="mt-3 grid gap-x-8 gap-y-2.5 sm:grid-cols-[max-content_1fr]">
        {facts.map(([k, v]) => <div key={k} className="contents"><dt className="font-medium text-soft">{k}</dt><dd className="text-dim max-sm:-mt-2">{v}</dd></div>)}
      </dl>
      {s.agent.ready && <div className="mt-6 border-t border-line"><Row stack title="How you like things done" about="It reads this before every task.">
        <textarea className="field min-h-20 resize-y" aria-label="How you like things done" placeholder={HERE ? "For example: use Firefox, and answer me in Spanish" : "For example: use Firefox, and never close my open tabs"} value={own}
          onChange={(e) => setOwn(e.target.value)} onBlur={() => own !== s.agent.instructions && saveAgent({ instructions: own })} /></Row></div>}
      <p className="mt-6 text-[13px] text-dim">In online games against other people, programs that play for you can get your account banned.</p>
    </div></div>
  );
}

const STOP = /^(please )?(stop|cancel|quit|never ?mind|forget it|shut up|enough)( it| that| now| please)*$/, AWAY = /^(please )?(close|go away|hide|good ?bye|bye|bye bye|thats all|dismiss)( now| please| yourself)*$/;
const YES = /^(yes|yeah|yep|sure|ok|okay|do it|go ahead|allow|allow it|yes please)$/, NO = /^(no|nope|dont|do not|deny|no thanks|dont do it)$/;
const left = (t: Timer) => { const n = Math.max(0, Math.ceil(t.ends - Date.now() / 1000)), p = (x: number) => String(x).padStart(2, "0"); return n >= 3600 ? `${Math.floor(n / 3600)}:${p(Math.floor(n / 60) % 60)}:${p(n % 60)}` : `${Math.floor(n / 60)}:${p(n % 60)}`; };

/** The small box on top of every window. The top line is the user, the text under it is Omni Agent. */
export function Box() {
  const { app, threadId, messages, toasts, hands, marks, timers, aside } = useStore();
  const { agent, voice } = app!.settings;
  const festive = () => agent.hat !== false && season();
  const [text, setText] = useState("");
  const [heard, setHeard] = useState("");
  const [note, setNote] = useState("");         // short words of its own, such as "Yes?"
  const [shown, setShown] = useState(false);
  const [hushed, setHushed] = useState(false);
  const [quiet, setQuiet] = useState(true);     // the last answer has been read
  const [over, setOver] = useState(false);
  const [, tick] = useState(0);
  const input = useRef<HTMLInputElement>(null), box = useRef<HTMLDivElement>(null), ring = useRef<HTMLSpanElement>(null), out = useRef<HTMLDivElement>(null);
  const mic = useRef<Mic | null>(null), typing = useRef(0), visiting = useRef(false), rung = useRef(new Set<string>());
  const working = app!.runs.find((r) => r.status === "running" && (r.kind === "overlay" || r.kind === "computer")) ?? app!.runs.find((r) => r.status === "running" && hands);
  const talk = !working || working.kind === "overlay";
  useEffect(() => { if (working && working.thread_id !== threadId) void attempt(openThread(working.thread_id)); }, [working, threadId]);

  const list = (threadId && messages[threadId]) || [];
  const past = app!.runs.findLast((r) => r.thread_id === threadId);
  // Questions are answered beside the work, so the words of the one who works may have begun before the last question
  const asked = list.findLastIndex((m) => m.kind === "user"), reply = list.findLast((m, i) => (i > asked || m.run_id === (working ?? past)?.id) && m.kind === "assistant" && m.status !== "replaced" && !m.usage?.beside);
  const words = reply?.parts.findLast((p) => p.type === "text" && p.text.trim()), notice = reply?.parts.findLast((p) => p.type === "notice");
  const failed = !working && past?.status === "error" ? past.error : null;
  const error = toasts.findLast((t) => t.level === "error")?.text ?? failed;
  let says = words?.type === "text" ? words.text.trim() : notice?.type === "notice" && !working ? notice.text : "";
  if (/^[.\u2026\s]*$/.test(says)) says = "";
  const approvals = app!.approvals.filter((a) => a.thread_id === threadId), done = timers.filter((t) => t.done);

  useEffect(() => { // an answer stays long enough to read it
    if (working) return setQuiet(false);
    if (over) return;
    const t = setTimeout(() => setQuiet(true), Math.max(9000, says.length * 75));
    return () => clearTimeout(t);
  }, [!!working, says, over]);
  const ran = useRef("");
  useEffect(() => { // its last words of a run are the answer. What it says in between is only for reading.
    if (working) { if (ran.current !== working.id) { ran.current = working.id; hush(); } return; }
    if (!ran.current) return;
    ran.current = "";
    void speak(says || error || "");
  }, [working?.id]);
  useEffect(() => { if (approvals.length && (typeof approvals[0].args.button === "string" || approvals[0].tool.startsWith("mcp__"))) void speak(question(approvals[0])); }, [approvals[0]?.id]);
  useEffect(() => { if (aside?.text) { setNote(aside.text); void speak(aside.text); if (!shown) { visiting.current = true; window.omni?.overlay("peek"); } } }, [aside?.id]);
  useEffect(() => { if (note) { const t = setTimeout(() => setNote(""), Math.max(8000, note.length * 75)); return () => clearTimeout(t); } }, [note]);
  useEffect(() => { // called by its name: it leaves again when it is done
    if (visiting.current && shown && quiet && !heard && !text && !note && !working && !done.length && !approvals.length) { const t = setTimeout(() => { visiting.current = false; window.omni?.overlay("hide"); }, 3000); return () => clearTimeout(t); }
  }, [shown, quiet, heard, text, note, !!working, done.length, approvals.length]);
  useEffect(() => { out.current?.scrollTo(0, out.current.scrollHeight); }, [says]);

  useEffect(() => {
    window.omni?.onOverlayFocus(() => { visiting.current = false; input.current?.focus(); });
    window.omni?.onShown(setShown); window.omni?.onHush(setHushed);
    void window.omni?.shown().then(setShown);
    void call<Timer[]>("GET", "/agent/timers").then((t) => useStore.getState().set({ timers: t })).catch(() => undefined);
    const o = new ResizeObserver(() => { const r = box.current?.getBoundingClientRect(); if (r) window.omni?.overlaySize(Math.ceil(r.width) + 24, Math.ceil(r.height) + (festive() ? 40 : 24)); });
    if (box.current) o.observe(box.current);
    return () => o.disconnect();
  }, []);
  useEffect(() => { if (voice.speak !== "off") { void headphones(); warm(); } else hush(); }, [voice.speak, voice.speaker]);
  useEffect(() => { window.omni?.background(voice.on && voice.call && voice.tray, voice.startup); }, [voice]);
  const going = app!.settings.general.awake === false ? "" : app!.runs.some((r) => r.status === "running" && r.kind === "overlay") && !app!.paused ? "screen" : app!.runs.some((r) => r.status === "running") ? "pc" : "";
  useEffect(() => { window.omni?.awake(going); }, [going]);
  useEffect(() => { if (!timers.length) return; const t = setInterval(() => tick((n) => n + 1), 500); return () => clearInterval(t); }, [timers.length]);
  useEffect(() => { for (const t of done) if (!rung.current.has(t.id)) { rung.current.add(t.id); chime(); setTimeout(() => void speak(`${t.label || "Timer"}: time is up.`), 2200); if (!shown) visiting.current = true; window.omni?.overlay("peek"); } }, [done.length]);

  const asleep = voice.on && !!voice.asleep;
  const paused = !!app!.paused, rest = (on: boolean) => call<{ working: boolean }>("POST", "/agent/pause", { on }).catch(() => ({ working: false }));
  const goOn = () => { void rest(false); if (asleep) void saveVoice({ asleep: false }); setNote("Going on."); };
  const say = async (t: string, spoken = false) => {
    if (wantsPause(t, agent.name)) {
      hush(); setQuiet(false);
      const { working: busy } = await rest(true);
      if (voice.on) void saveVoice({ asleep: true });
      if (!busy) { const answer = voice.on ? "Okay. Say my name when you need me." : "Okay."; setNote(answer); void speak(answer); } else setNote("");
      return;
    }
    if (paused) { if (wantsGo(t, agent.name) || isName(t, agent.name)) return goOn(); await rest(false); }
    if (isName(t, agent.name)) { if (asleep) void saveVoice({ asleep: false }); return setNote("Yes?"); }
    if (wantsSleep(t, agent.name)) {
      hush(); setQuiet(false);
      const answer = !voice.on ? "I am not listening. The microphone is off." : voice.call ? "Okay. Say my name when you need me." : "Okay. Say my name while this box is open.";
      if (voice.on) void saveVoice({ asleep: true });
      setNote(answer); return void speak(answer);
    }
    if (asleep && (spoken || wantsWake(t, agent.name))) void saveVoice({ asleep: false });
    if (asleep && wantsWake(t, agent.name)) return setNote("I'm listening.");
    const w = t.toLowerCase().replace(/[^\p{L}\p{N} ]/gu, "").trim();
    if (approvals.length && (YES.test(w) || NO.test(w))) return void answer(approvals[0].id, YES.test(w) ? "allow" : "deny");
    if (STOP.test(w) || speaking()) hush();
    if (STOP.test(w)) { done.forEach((x) => void call("DELETE", `/agent/timers/${x.id}`)); setQuiet(true); if (working) setNote("Stopped.");
      return void call<{ routine: boolean }>("POST", "/kill").then((r) => r.routine && setNote("Stopped.")).catch(() => undefined); }
    if (AWAY.test(w)) return window.omni?.overlay("hide");
    if (!agent.ready || !talk) return;
    setNote(""); setQuiet(false);
    const said = await attempt(tell(t));
    if (said === null) setText(t);
    else if (said) { setNote(said); void speak(said); }
  };
  const [other, setOther] = useState("");
  const handler = useRef<(h: Heard) => void>(() => undefined);
  handler.current = (h) => {
    if ((h.type === "partial" || h.type === "said") && echo(h.text, h.type === "said")) return setHeard("");
    if (h.type === "wake") { if (!shown) { visiting.current = true; setQuiet(true); } window.omni?.overlay("peek"); }
    else if (h.type === "name") { setHeard(""); if (paused) goOn(); else { setNote("Yes?"); if (asleep) void saveVoice({ asleep: false }); } }
    else if (h.type === "partial") { if (speaking()) hush(); setHeard(h.text); }
    else if (h.type === "nothing") setHeard("");
    else if (h.type === "said") { setHeard(""); void say(h.text, true); }
    else if (h.type === "shared") setOther(h.text);
    else if (h.type === "error") setNote(h.text);
  };
  const mode = !voice.on || hushed ? null : shown ? (asleep ? "name" : "talk") : voice.call ? "name" : null;
  useEffect(() => { if (!mode) { mic.current?.stop(); mic.current = null; setHeard(""); } else if (mic.current) mic.current.set(mode); else mic.current = new Mic(mode, (h) => handler.current(h)); }, [mode]);
  useEffect(() => { mic.current?.set(mode ?? "talk"); }, [agent.name, agent.sounds]);
  useEffect(() => { if (mic.current && mode) { mic.current.stop(); mic.current = new Mic(mode, (h) => handler.current(h)); } }, [voice.mic, voice.language]);
  useEffect(() => {
    if (!shown || !voice.on) return;
    const t = setInterval(() => { if (ring.current) ring.current.style.transform = `scale(${1 + (mic.current?.level ?? 0) * 0.75})`; }, 60);
    return () => clearInterval(t);
  }, [shown, voice.on]);

  const write = (v: string) => { // it waits while a message to it is being written
    setText(v); visiting.current = false;
    const now = Date.now();
    if (working && (!v || now - typing.current > 2000)) { typing.current = v ? now : 0; void call("POST", "/agent/typing", { on: !!v }).catch(() => undefined); }
  };
  const go = () => { const t = text.trim(); if (!t) return; write(""); window.omni?.sent(); void say(t); };
  const key = (e: React.KeyboardEvent) => { if (e.key !== "Escape") return; if (text) write(""); else if (!working) window.omni?.overlay("hide"); };

  const body = paused ? (voice.on && (shown || voice.call) ? `Paused. Say \u201c${agent.name}\u201d and I go on.` : "Paused. Press play and I go on.") : hands === "user" && !marks.length ? "You have the mouse. I'll go on when you let go." : note || (working || !quiet ? says : "");
  const thinking = !!working && !body, problem = !working && !body && !quiet ? error : null;
  return (
    <div className={cx("relative p-3", festive() && "pt-7")} style={roleStyle(OMNI.color)}>{festive() && <Hat />}<div ref={box} onMouseEnter={() => setOver(true)} onMouseLeave={() => setOver(false)} className="flex w-[320px] flex-col overflow-hidden rounded-[21px] border border-edge bg-canvas/95 shadow-pop">
      <div className="drag flex h-10 shrink-0 items-center gap-1.5 pl-1.5 pr-1.5">
        <button className="relative grid size-7 shrink-0 place-items-center rounded-full" aria-pressed={voice.on && !asleep} aria-label={voice.on && !asleep ? "Stop listening" : "Listen to me"} title={asleep ? `Waits for its name. Say "${agent.name}" or click.` : voice.on ? "Listening. Click to stop." : "Not listening. Click to turn it on."} onClick={() => saveVoice({ on: asleep || !voice.on, asleep: false })}>
          {voice.on && !asleep && <span ref={ring} className="absolute inset-0.5 rounded-full bg-role/25 transition-transform duration-75" />}
          {asleep ? <span className="relative size-3 rounded-full border-2 border-dim" /> : voice.on ? <span className={cx("relative size-3 rounded-full bg-role", working && hands !== "user" && "animate-breathe")} /> : <MicOff size={15} className="relative text-dim" />}
        </button>
        {heard ? <p className="min-w-0 flex-1 truncate text-[13.5px] text-soft [direction:rtl] text-left" aria-live="polite"><bdi>{heard}</bdi></p>
          : <form className="min-w-0 flex-1" onSubmit={(e) => { e.preventDefault(); go(); }}><input ref={input} value={text} onChange={(e) => write(e.target.value)} onKeyDown={key} disabled={!talk || !agent.ready} aria-label={`Tell ${agent.name} what to do`}
            placeholder={!agent.ready ? agent.name : !talk ? "An agent is using your computer" : asleep ? `Say “${agent.name}” to wake me` : voice.on ? (other ? `In use by ${other} too. Say “${agent.name}” first` : "Listening") : "Ask for anything"} className="w-full bg-transparent text-[13.5px] outline-none placeholder:text-dim" /></form>}
        {working?.kind === "overlay" && <button className="grid size-7 shrink-0 place-items-center rounded-full text-dim hover:bg-lift hover:text-ink" onClick={() => (paused ? goOn() : void rest(true))} aria-label={paused ? "Go on" : "Pause"} title={paused ? "Go on" : `Pause. You can also say "pause".`}>{paused ? <Play size={13} fill="currentColor" /> : <Pause size={13} fill="currentColor" />}</button>}
        {working ? <button className="grid size-7 shrink-0 place-items-center rounded-full text-bad hover:bg-lift" onClick={killAll} aria-label="Stop" title="Stop. You can also press Esc twice."><Square size={12} fill="currentColor" /></button>
          : <button className="grid size-7 shrink-0 place-items-center rounded-full text-dim hover:bg-lift hover:text-ink" title="Close" aria-label="Close" onClick={() => window.omni?.overlay("hide")}><X size={15} /></button>}
      </div>
      {!agent.ready && <div className="px-2.5 pb-2.5"><Allow small /></div>}
      {thinking && <div className="flex gap-1 px-4 pb-3 pt-0.5" role="status" aria-label="Thinking">{[0, 1, 2].map((i) => <span key={i} className="size-1.5 animate-pulse rounded-full bg-role" style={{ animationDelay: `${i * 180}ms` }} />)}</div>}
      {body && <div ref={out} className="max-h-[220px] overflow-y-auto px-3.5 pb-3 pt-0.5 text-[14px] leading-snug" data-nodrag role="status"><Prose text={body} /></div>}
      {problem && <p className="px-3.5 pb-3 text-[13px] text-bad">{problem}</p>}
      {approvals.map((a) => <div key={a.id} className="px-2.5 pb-2.5"><ApprovalCard small a={a} /></div>)}
      {timers.map((t) => <div key={t.id} className={cx("flex items-center gap-2 border-t border-line px-3.5 py-1.5 text-[13px]", t.done ? "text-role" : "text-soft")}>
        <span className="min-w-0 flex-1 truncate">{t.done ? `${t.label || "Timer"}: time is up` : t.label || "Timer"}</span>{!t.done && <span className="tabular-nums">{left(t)}</span>}
        <button className="grid size-6 place-items-center rounded-full text-dim hover:bg-lift hover:text-ink" aria-label="Remove timer" title="Remove timer" onClick={() => call("DELETE", `/agent/timers/${t.id}`)}><X size={13} /></button></div>)}
      {!!marks.length && <button className="border-t border-line px-3.5 py-1.5 text-left text-[13px] text-dim hover:text-ink" onClick={() => attempt(call("POST", "/agent/clear"))}>Clear drawing</button>}
    </div></div>
  );
}

/** One drawing. Labels move to the side that has room. */
function Drawing({ m }: { m: Drawn }) {
  const w = innerWidth, h = innerHeight, x = m.x * w, y = m.y * h, x1 = m.to_x * w, y1 = m.to_y * h;
  const area = m.kind === "box" || m.kind === "circle", tip = m.kind === "arrow" ? [x, y] : area ? [Math.max(x, x1), Math.min(y, y1)] : [x, y];
  const left = tip[0] > w * 0.72, turn = Math.atan2(y1 - y, x1 - x), wing = (d: number) => `${x1 - 18 * Math.cos(turn + d)} ${y1 - 18 * Math.sin(turn + d)}`;
  return (
    <>
      <svg className="absolute inset-0 size-full" fill="none" stroke={OMNI.color} strokeWidth={4} strokeLinecap="round" strokeLinejoin="round" style={{ filter: "drop-shadow(0 1px 3px rgb(0 0 0 / .7))" }}>
        {m.kind === "arrow" && <path d={`M${x} ${y}L${x1} ${y1}M${wing(0.5)}L${x1} ${y1}L${wing(-0.5)}`} />}
        {m.kind === "box" && <rect x={Math.min(x, x1)} y={Math.min(y, y1)} width={Math.abs(x1 - x)} height={Math.abs(y1 - y)} rx={10} />}
        {m.kind === "circle" && <ellipse cx={(x + x1) / 2} cy={(y + y1) / 2} rx={Math.max(Math.abs(x1 - x) / 2, 14)} ry={Math.max(Math.abs(y1 - y) / 2, 14)} />}
        {m.kind === "draw" && <polyline points={m.points.map(([a, b]) => `${a * w},${b * h}`).join(" ")} />}
        {m.kind === "point" && <><circle cx={x} cy={y} r={20} /><circle cx={x} cy={y} r={4} fill={OMNI.color} /></>}
      </svg>
      {m.text && <span className="absolute w-max max-w-[300px] rounded-xl bg-role px-3 py-1.5 text-[15px] font-semibold leading-snug text-canvas shadow-pop"
        style={{ top: Math.max(8, Math.min(tip[1] - 16, h - 60)), ...(left ? { right: w - tip[0] + (m.kind === "note" ? 0 : area ? Math.abs(x1 - x) + 14 : 30) } : { left: tip[0] + (m.kind === "note" ? 0 : area ? 14 : 30) }) }}>{m.text}</span>}
    </>
  );
}

/** A see-through layer over the screen: who has control, where it clicks, and what it points at. */
export function Stage() {
  const { hands, marks, clicks, app } = useStore();
  const ring = useRef<HTMLSpanElement>(null);
  const on = hands === "agent" && !app?.paused;
  useEffect(() => { window.omni?.onPointer((x, y) => { if (ring.current) ring.current.style.transform = `translate(${x}px, ${y}px)`; }); }, []);
  useEffect(() => { window.omni?.stage(!!hands || !!marks.length, !!hands); }, [hands, marks.length]);
  return (
    <div style={roleStyle(OMNI.color)} className="pointer-events-none fixed inset-0 overflow-hidden" aria-hidden>
      <div className={cx("stage-glow absolute inset-0 transition-opacity duration-300", on ? "opacity-100" : "opacity-0")} />
      <span ref={ring} className={cx("absolute left-0 top-0 transition-opacity", on ? "opacity-100" : "opacity-0")}><span className="absolute size-10 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-role bg-role/15" /></span>
      {clicks.map((c) => <span key={c.id} className="animate-ripple absolute size-16 rounded-full border-[3px] border-role" style={{ left: `${c.x * 100}%`, top: `${c.y * 100}%` }} />)}
      {marks.map((m, i) => <Drawing key={i} m={m} />)}
    </div>
  );
}
