import { Download, Mic as MicIcon, Volume2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { attempt, call, HERE, saveAgent, saveVoice } from "../api";
import { useStore, type OwnVoices } from "../store";
import { useAllowed } from "../ui/allowed";
import { cx, Picker, Row, Switch } from "../ui/kit";
import { hush, OWN, speak, voices } from "../speak";
import { Mic } from "../voice";

const plain = (s: string) => s.toLowerCase().normalize("NFKD").replace(/[^\p{L}\p{N} ]/gu, "").trim();

/** Its name, and a try-out that also learns how the name sounds in the user's voice. */
function Name() {
  const a = useStore((s) => s.app!.settings.agent);
  const [name, setName] = useState(a.name);
  const [note, setNote] = useState("");
  const [on, setOn] = useState(false);
  const mic = useRef<Mic | null>(null);
  useEffect(() => setName(a.name), [a.name]);
  const end = () => { mic.current?.stop(); mic.current = null; setOn(false); window.omni?.hush(false); };
  useEffect(() => () => { if (mic.current) end(); }, []);
  const save = () => { const n = name.trim(); if (!n) setName(a.name); else if (n !== a.name) { setNote(""); void saveAgent({ name: n, sounds: [] }); } };
  const learn = (text: string) => {
    const heard = plain(text).split(/\s+/).filter((w, i) => i > 0 || !["hey", "hi", "hello", "ok", "okay", "hay", "yo"].includes(w)).join(" ");
    if (!heard || heard.split(" ").length > 4) return setNote(`I heard "${text}". Say only "Hey ${a.name}".`);
    if (heard === plain(a.name) || a.sounds.includes(heard)) return setNote(`I heard "${text}". That works.`);
    void saveAgent({ sounds: [...a.sounds, heard].slice(-8) });
    setNote(`I heard "${text}". I will answer to that too.`);
  };
  const teach = async () => {
    if (on) return end();
    if (HERE) { // Android's own window for voice typing
      setNote(`Say "Hey ${a.name}" now.`);
      try { const t = await (await import("../device/native")).dictate(); if (t) learn(t); else setNote(""); } catch (e) { setNote((e as Error).message); }
      return;
    }
    setOn(true); setNote(`Say "Hey ${a.name}" now.`); window.omni?.hush(true);
    const late = setTimeout(() => { if (mic.current) { end(); setNote("I heard nothing. Check your microphone and try again."); } }, 12000);
    mic.current = new Mic("type", (h) => {
      if (h.type === "error") { clearTimeout(late); end(); setNote(h.text); }
      if (h.type !== "said") return;
      clearTimeout(late); end();
      learn(h.text);
    });
  };
  return (
    <Row title="Its name" about={note || `Say "Hey ${a.name}" to call it. Any name works. Two or more syllables are easiest to hear.`}>
      <div className="flex items-center gap-2">
        <input className="field w-36" aria-label="Its name" maxLength={30} value={name} onChange={(e) => setName(e.target.value)} onBlur={save} onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()} />
        <button className={cx("btn", on ? "btn-main" : "btn-bare")} onClick={teach}><MicIcon size={15} />{on ? "Listening" : "Try it"}</button>
      </div>
    </Row>
  );
}

const READ = ["The quick brown fox jumps over the lazy dog.", "I would like you to open my calendar and tell me what is next.", "Every morning I make coffee and listen to some music."];

/** It gets to know the owner's voice as they talk. Three sentences do the same at once. Only numbers that describe the voice are kept. */
function KnowMe() {
  const on = useStore((s) => s.app!.settings.voice.know_me), name = useStore((s) => s.app!.settings.agent.name);
  const [me, setMe] = useState<{ known: boolean; calls: number; needed: number; ignored: number } | null>(null);
  const [step, setStep] = useState<number | null>(null);
  const [bad, setBad] = useState("");
  const mic = useRef<Mic | null>(null);
  const look = () => void call<typeof me>("GET", "/voice/me").then(setMe).catch(() => undefined);
  const end = () => { mic.current?.stop(); mic.current = null; setStep(null); window.omni?.hush(false); look(); };
  useEffect(() => { look(); const t = setInterval(look, 3000); return () => { clearInterval(t); if (mic.current) end(); }; }, []);
  const learn = () => {
    setBad(""); setStep(0); window.omni?.hush(true);
    mic.current = new Mic("learn", (h) => {
      if (h.type === "learning") setStep(Number(h.text));
      else if (h.type === "learned") end();
      else if (h.type === "error") { end(); setBad(h.text); }
    });
  };
  const about = step !== null ? <>Read this out loud, {step + 1} of 3: <strong className="font-semibold text-ink">{READ[step] ?? READ[2]}</strong></>
    : bad || (!on ? `${name} answers anybody it hears.`
      : me?.known ? `${name} knows your voice and gets better at it as you talk. Other people and the TV are ignored${me.ignored ? `, ${me.ignored} ${me.ignored === 1 ? "time" : "times"} since OmniHub started` : ""}. Anybody can still say stop.`
      : `${name} learns your voice when you call it by name${me ? `, ${me.calls} of ${me.needed} so far` : ""}. After that it ignores other people and the TV. What it learns stays on this PC.`);
  return (
    <Row title="Know my voice" about={about}>
      <div className="flex flex-wrap items-center gap-2">
        {step !== null ? <button className="btn btn-bare" onClick={end}>Cancel</button> : on && me && (me.known
          ? <button className="btn btn-bare" onClick={() => void attempt(call("DELETE", "/voice/me")).then(look)}>Forget my voice</button>
          : <button className="btn btn-bare" onClick={learn}><MicIcon size={15} />Teach it now</button>)}
        {step === null && <Switch label="Know my voice" on={on} onChange={(know_me) => saveVoice({ know_me })} />}
      </div>
    </Row>
  );
}

/** For people who would rather hear the answers than read them. */
export function Aloud({ brief }: { brief?: boolean }) {
  const v = useStore((s) => s.app!.settings.voice), name = useStore((s) => s.app!.settings.agent.name);
  const [list, setList] = useState(voices);
  const own = useStore((s) => s.own), mine = HERE ? undefined : OWN.find((o) => o.value === v.speaker);
  useEffect(() => { if (!HERE) void call<OwnVoices>("GET", "/voice/own").then((o) => useStore.getState().set({ own: o })).catch(() => undefined); }, []);
  useEffect(() => {
    const look = () => setList(voices());
    look(); window.speechSynthesis?.addEventListener("voiceschanged", look);
    return () => { window.speechSynthesis?.removeEventListener("voiceschanged", look); hush(); };
  }, []);
  const change = (p: Partial<typeof v>) => saveVoice(p);
  return (
    <>
      <Row title="Read answers out loud" about={v.speak === "off" ? `${name} only writes its answers.` : v.speak === "headphones" ? `${name} speaks while your sound goes to headphones. On loudspeakers it only writes.` : `${name} speaks and writes. Start talking, or say stop, and it goes quiet.`}>
        <Picker label="Read answers out loud" align="right" value={v.speak} options={[{ value: "off", label: "Off" }, { value: "headphones", label: "Only with headphones" }, { value: "always", label: "Always" }]} onChange={(x) => { if (x === "off") hush(); void change({ speak: x as typeof v.speak }); }} />
      </Row>
      {v.speak !== "off" && !brief && <><Row title="Its voice" about={mine ? own?.share != null ? `Downloading, ${Math.round(own.share * 100)}%. Until then you hear a voice of your device.` : own?.error ? own.error : own && !own.ready ? "This voice needs a one-time download of 326 MB. It then speaks on this PC, without the internet. It speaks English."
        : "This voice is made on your PC. It speaks English." : HERE ? "These voices come with your device. You can add more in its own settings." : "The first two are OmniHub's own characters. The others come with your device."}>
        <div className="flex flex-wrap items-center gap-2">
          {(list.length > 1 || !HERE) && <Picker label="Its voice" align="right" wide value={mine || list.some((x) => x.name === v.speaker) ? v.speaker : ""} options={[...(HERE ? [] : OWN.map(({ value, label }) => ({ value, label }))), { value: "", label: "Best match on this device" }, ...list.map((x) => ({ value: x.name, label: x.name.replace(/^Microsoft /, "") }))]} onChange={(speaker) => change({ speaker })} />}
          <Picker label="Speed" align="right" value={String(v.rate)} options={[{ value: "0.85", label: "Slower" }, { value: "1", label: "Normal speed" }, { value: "1.25", label: "Faster" }, { value: "1.6", label: "Very fast" }]} onChange={(x) => change({ rate: Number(x) })} />
          {mine && own && !own.ready ? <button className="btn btn-main" disabled={own.share != null} onClick={() => attempt(call<OwnVoices>("POST", "/voice/own"))}><Download size={15} />{own.share != null ? "Downloading" : "Download"}</button>
            : <button className="btn btn-bare" onClick={() => void speak(mine ? mine.hello(name) : `Hi, I'm ${name}. This is how I sound.`, true)}><Volume2 size={15} />Try it</button>}
        </div></Row>
        {mine && <Row title="Talk in character" about={`${name} also chooses its words to match this voice.`}><Switch label="Talk in character" on={v.character} onChange={(character) => change({ character })} /></Row>}</>}
    </>
  );
}

function Language() {
  const v = useStore((s) => s.app!.settings.voice), packs = useStore((s) => s.packs);
  useEffect(() => { void call<typeof packs>("GET", "/voice").then((p) => useStore.getState().set({ packs: p })).catch(() => undefined); }, []);
  const other = packs.find((p) => p.id === "eu");
  return (
    <Row title="Language you speak" about={other?.share != null ? `Downloading, ${Math.round(other.share * 100)}%` : "English is built in. Spanish, French, German, Portuguese, Italian, Polish, Russian and 18 more need a one-time download of 490 MB."}>
      {other && !other.ready ? <button className="btn btn-bare" disabled={other.share != null} onClick={() => attempt(call("POST", "/voice/eu"))}><Download size={15} />Get more languages</button>
        : <Picker label="Language you speak" value={v.language} options={packs.map((p) => ({ value: p.id, label: p.name }))} onChange={(language) => saveVoice({ language })} />}
    </Row>
  );
}

function Device() {
  const mic = useStore((s) => s.app!.settings.voice.mic);
  const [list, setList] = useState<MediaDeviceInfo[]>([]);
  useEffect(() => { void navigator.mediaDevices?.enumerateDevices().then((d) => setList(d.filter((x) => x.kind === "audioinput" && x.deviceId && !["default", "communications"].includes(x.deviceId) && x.label))); }, []);
  return <Row title="Microphone"><Picker label="Microphone" align="right" wide value={list.some((d) => d.deviceId === mic) ? mic : ""}
    options={[{ value: "", label: "The one Windows uses" }, ...list.map((d) => ({ value: d.deviceId, label: d.label }))]} onChange={(m) => saveVoice({ mic: m })} /></Row>;
}

/** On Android the device's own voice recognition does the work. */
function Listening() {
  const v = useStore((s) => s.app!.settings.voice), name = useStore((s) => s.app!.settings.agent.name), a = useAllowed();
  if (!a) return null;
  if (a.hears === "none") return <Row title="Listen to me" about={`This device has no voice recognition, so ${name} reads what you write. You can add one, for example Google's speech app, and come back.`} />;
  if (a.hears === "tap") return <Row title="Listen to me" about={`On this version of Android, tap the round button at the left of ${name}'s bar and talk. It hears one sentence at a time.`}>{!a.mic && <button className="btn btn-quiet h-9" onClick={() => attempt(call("POST", "/device/allow", { what: "mic" }))}>Allow the microphone</button>}</Row>;
  const where = a.local ? "Your words are recognized on this device, and the sound does not leave it." : "Android's voice recognition turns your sentences into text and may use the internet for that.";
  return (
    <>
      <Row title="Listen to me" about={v.on && a.mic ? v.asleep ? a.local ? `${name} waits for its name. Say "Hey ${name}" and it listens again.` : `${name} is not listening. Tap the round button in its bar and it listens again.` : `While its bar is open, just talk. ${where} The text goes to your AI. Say "stop listening" and it leaves you alone until ${a.local ? "you call its name" : "you tap its round button"}.` : `Turn this on once, then just talk while its bar is open. ${where}`}>
        <Switch label="Listen to me" on={v.on && a.mic} onChange={async (on) => { await saveVoice({ on, asleep: false }); if (on && !a.mic) void attempt(call("POST", "/device/allow", { what: "mic" })); }} /></Row>
      {v.on && a.mic && a.local && <Row title="Come when I call" about={`"Hey ${name}" opens the bar when only the round button is there. This uses more battery, and Android shows its microphone sign all the time.`}><Switch label="Come when I call" on={v.call} onChange={(x) => saveVoice({ call: x })} /></Row>}
      {v.on && a.mic && <Row title="Wait for its name during calls and dictation" about={`While another app uses the microphone too, ${name} only reacts to "Hey ${name}". What you say to others stays with them.`}><Switch label="Wait for its name during calls and dictation" on={v.share} onChange={(share) => saveVoice({ share })} /></Row>}
    </>
  );
}

export function VoiceSettings({ brief }: { brief?: boolean }) {
  const v = useStore((s) => s.app!.settings.voice), name = useStore((s) => s.app!.settings.agent.name), set = useStore((s) => s.set);
  return (
    <>
      {HERE ? <Listening /> : <Row title="Listen to me" about={v.on ? v.asleep ? `${name} waits for its name. Say "Hey ${name}" and it listens again.` : `${name} hears you now. While its box is open, just talk. What it hears near the microphone goes to your AI as text. Say "stop listening" and it leaves you alone until you call its name.` : "Turn this on once, then just talk. Your voice becomes text on this PC, and the sound is never saved or sent."}>
        <Switch label="Listen to me" on={v.on} onChange={async (on) => { await saveVoice({ on, asleep: false }); if (on) window.omni?.overlay("peek"); }} /></Row>}
      <Name />
      <Aloud brief={brief} />
      {brief ? <button className="btn btn-bare mt-1 h-8 px-2.5 text-[13px]" onClick={() => set({ settings: "voice" })}>More voice settings</button> : HERE ? null : <>
        <Row title="Come when I call" about={`When its box is closed, "Hey ${name}" brings it back. Turned off, it does not listen while the box is closed.`}><Switch label="Come when I call" on={v.call} onChange={(x) => saveVoice({ call: x })} /></Row>
        <KnowMe />
        <Language />
        <Device />
        <Row title="Wait for its name during calls and dictation" about={`While another program such as Claude, Discord or Teams uses the microphone too, ${name} only reacts to "Hey ${name}". What you say to others stays with them.`}><Switch label="Wait for its name during calls and dictation" on={v.share} onChange={(share) => saveVoice({ share })} /></Row>
        <Row title="Keep listening when I close OmniHub" about="Closing the window then leaves OmniHub next to the clock, where you can also quit it."><Switch label="Keep listening when I close OmniHub" on={v.tray} onChange={(tray) => saveVoice({ tray })} /></Row>
        <Row title="Start with Windows" about="OmniHub starts out of sight, ready to be called."><Switch label="Start with Windows" on={v.startup} onChange={(startup) => saveVoice({ startup })} /></Row>
      </>}
    </>
  );
}
