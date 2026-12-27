import { UserRound } from "lucide-react";
import { useRef, useState } from "react";
import { attempt, call, HERE, saveSettings } from "../api";
import { useStore } from "../store";
import type { Settings } from "../types";
import { Row, Switch } from "../ui/kit";

const ago = (t: number) => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : new Date(t * 1000).toLocaleDateString(); };
const device = HERE ? "this device" : "this PC";

/** Asks for a passphrase. fresh: a new one, so it is typed twice. */
function Words({ fresh, button, go, cancel }: { fresh?: boolean; button: string; go: (words: string) => Promise<unknown>; cancel?: () => void }) {
  const [a, setA] = useState("");
  const [b, setB] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const short = a.trim().length < 10, other = !!b && a !== b;
  const type = show ? "text" : "password";
  return (
    <form className="mt-3 max-w-md space-y-2.5" onSubmit={async (e) => { e.preventDefault(); setBusy(true); await go(a); setBusy(false); }}>
      <input className="field" type={type} autoComplete={fresh ? "new-password" : "current-password"} aria-label="Passphrase" placeholder={fresh ? "Choose a passphrase, 10 characters or more" : "Your passphrase"} value={a} onChange={(e) => setA(e.target.value)} />
      {fresh && <input className="field" type={type} autoComplete="new-password" aria-label="The same again" placeholder="The same again" value={b} onChange={(e) => setB(e.target.value)} />}
      {other && <p className="text-[13px] text-bad">The two are not the same.</p>}
      <label className="flex w-fit items-center gap-2.5 text-soft"><input type="checkbox" className="size-4 accent-[var(--role)]" checked={show} onChange={(e) => setShow(e.target.checked)} />Show it</label>
      <div className="flex gap-2"><button className="btn btn-main" disabled={busy || !a.trim() || (fresh && (short || a !== b))}>{busy ? "One moment" : button}</button>{cancel && <button type="button" className="btn btn-bare" onClick={cancel}>Cancel</button>}</div>
    </form>
  );
}

/** For a new device of somebody who already uses OmniHub. */
export function Before() {
  const a = useStore((x) => x.app?.account);
  const [open, setOpen] = useState(false);
  if (!a?.available && (!a || a.state === "out")) return null;
  return open || a.state !== "out" ? <SignedIn /> : <button className="btn btn-quiet mb-6" onClick={() => setOpen(true)}><UserRound size={16} />I used OmniHub before</button>;
}

function SignedIn() {
  const a = useStore((x) => x.app!.account!);
  const [ask, setAsk] = useState<"" | "rename" | "restart" | "out">("");
  const post = (what: string, body: object = {}, ok?: string) => attempt(call("POST", `/account/${what}`, body), ok);
  const start = async () => { const r = await attempt(call<{ url: string }>("POST", "/account/signin")); if (r?.url) window.open(r.url, "_blank"); };
  if (a.state === "out") return (
    <section className="mb-8">
      <p className="max-w-[60ch] text-soft">Sign in with Google and your chats, memories, team and settings are on every phone and computer where you use OmniHub.</p>
      <p className="mt-2 max-w-[60ch] text-[13px] text-dim">They are kept in a hidden folder of your own Google Drive, locked with a passphrase only you know. Neither Google nor the makers of OmniHub can read them, and OmniHub cannot see your other files.</p>
      <button className="btn btn-main mt-4" onClick={start}>Sign in with Google</button>
      {a.error && <p className="mt-2 text-[13px] text-bad">{a.error}</p>}
    </section>
  );
  return (
    <section className="mb-8">
      <Row title={a.email || "Signed in with Google"} about={a.busy ? `Saving${a.step ? `, ${a.step}` : ""}` : a.state === "on" ? (a.last ? `Everything is saved, ${ago(a.last)}` : "Not saved yet") : a.state === "again" ? "Google wants you to sign in again" : "One more step"}>
        <div className="flex flex-wrap gap-2">{a.state === "again" ? <button className="btn btn-main" onClick={start}>Sign in again</button> : a.state === "on" && <button className="btn btn-quiet" disabled={a.busy} onClick={() => post("sync")}>Save now</button>}
          <button className="btn btn-bare" onClick={() => setAsk(ask === "out" ? "" : "out")}>Sign out</button></div>
      </Row>
      {a.error && <p className="mt-2 text-[13px] text-bad">{a.error}</p>}
      {ask === "out" && <div className="mt-3 rounded-2xl border border-edge p-4"><p>Everything on {device} stays here.</p>
        <div className="mt-3 flex flex-wrap gap-2"><button className="btn btn-main" onClick={() => { void post("signout"); setAsk(""); }}>Sign out</button><button className="btn btn-danger" onClick={() => { void post("signout", { on: true }, "Deleted from your Drive"); setAsk(""); }}>Sign out and delete it from my Drive</button><button className="btn btn-bare" onClick={() => setAsk("")}>Cancel</button></div></div>}
      {a.state === "new" && <div className="mt-4"><h3 className="font-semibold">Choose a passphrase</h3><p className="mt-1 max-w-[60ch] text-dim">It locks everything before it leaves {device}. You type it once on each new device. Write it down somewhere safe: nobody can look it up or reset it for you.</p><Words fresh button="Lock and save" go={(words) => post("unlock", { words })} /></div>}
      {a.state === "locked" && ask !== "restart" && <div className="mt-4"><h3 className="font-semibold">Enter your passphrase</h3><p className="mt-1 text-dim">The one you chose on your first device.</p><Words button="Open" go={(words) => post("unlock", { words })} /><button className="mt-3 text-[13px] text-dim underline" onClick={() => setAsk("restart")}>I forgot it</button></div>}
      {ask === "restart" && <div className="mt-4"><h3 className="font-semibold">Start over</h3><p className="mt-1 max-w-[60ch] text-warn">This deletes what is saved in your Drive and saves everything from {device} again, with a new passphrase. What is only on another device stays there and joins in once you enter the new passphrase on it.</p><Words fresh button="Delete and start over" go={async (words) => { await post("restart", { words }); setAsk(""); }} cancel={() => setAsk("")} /></div>}
      {a.state === "on" && <>
        <Row title="Take my AI keys along" about="Your API keys come to your other devices too, locked like the rest. Sign-ins with ChatGPT, Claude or plugins stay on each device."><Switch label="Take my AI keys along" on={a.keys} onChange={(on) => post("keys", { on })} /></Row>
        {!HERE && <Row title="Use this PC from my other devices" about="Write to the AIs on this PC from your phone or another computer where you are signed in, from anywhere. OmniHub has to be running here. They may do what the Permissions page allows."><Switch label="Use this PC from my other devices" on={a.remote} onChange={(on) => attempt(call("POST", "/far/allow", { on }))} /></Row>}
        {HERE && <Row title="My PCs" about={a.pcs.length ? `You can write to ${a.pcs.map((p) => p.name).join(" and ")} from here: choose it next to the text box.` : "To write to a PC from here, turn on \"Use this PC from my other devices\" in OmniHub on that PC. It is on this same page there."} />}
        <Row title="Passphrase" about="Devices that are already signed in go on without the new one."><button className="btn btn-quiet" onClick={() => setAsk(ask === "rename" ? "" : "rename")}>Change</button></Row>
        {ask === "rename" && <Words fresh button="Change it" go={async (words) => { await post("rename", { words }, "Passphrase changed"); setAsk(""); }} cancel={() => setAsk("")} />}
        <p className="mt-3 max-w-[60ch] text-[13px] text-dim">What each device may do without asking, its microphone and its screen are set on that device. Files your AIs made stay where they were made.</p>
      </>}
    </section>
  );
}

function Backup() {
  const [ask, setAsk] = useState<"" | "save" | "open">("");
  const [keys, setKeys] = useState(false);
  const [text, setText] = useState("");
  const file = useRef<HTMLInputElement>(null);
  const save = async (words: string) => {
    const r = await attempt(call<{ path: string }>("POST", "/backup", { words, on: keys }));
    if (!r) return;
    setAsk(""); useStore.getState().toast(HERE ? "The backup is in your Downloads" : "The backup is saved", "info"); window.omni?.reveal(r.path);
  };
  const open = async (words: string) => {
    const r = await attempt(call<{ chats: number; memories: number }>("POST", "/backup/restore", { words, text }));
    if (r) { setAsk(""); setText(""); useStore.getState().toast(`Restored ${r.chats} ${r.chats === 1 ? "chat" : "chats"} and ${r.memories} ${r.memories === 1 ? "memory" : "memories"}`, "info"); }
  };
  return (
    <>
      <Row title="Backup file" about="Chats, memories, team and settings in one file, locked with a passphrase. Opens on Windows and Android."><button className="btn btn-quiet" onClick={() => setAsk(ask === "save" ? "" : "save")}>Save a backup</button></Row>
      {ask === "save" && <div className="pb-4"><label className="mt-3 flex w-fit items-center gap-2.5 text-soft"><input type="checkbox" className="size-4 accent-[var(--role)]" checked={keys} onChange={(e) => setKeys(e.target.checked)} />Also my AI keys</label><Words fresh button="Save the file" go={save} cancel={() => setAsk("")} /></div>}
      <Row title="Restore" about="Adds what is in a backup to what you have. Nothing is deleted."><button className="btn btn-quiet" onClick={() => file.current?.click()}>Choose a file</button>
        <input ref={file} type="file" hidden onChange={async (e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) { setText(await f.text()); setAsk("open"); } }} /></Row>
      {ask === "open" && <div className="pb-4"><Words button="Restore" go={open} cancel={() => setAsk("")} /></div>}
    </>
  );
}

export function AccountPage({ s, children }: { s: Settings; children?: React.ReactNode }) {
  const a = useStore((x) => x.app!.account);
  return (
    <>
      {a && (a.available || a.state !== "out") && <SignedIn />}
      <h3 className="mb-1 text-[15px] font-semibold">On {device}</h3>
      <Row title="Chats are always saved" about={<>Every chat is kept on {device} by itself, also without signing in and without internet.{a?.folder && <span className="block break-all text-[13px]">{a.folder}</span>}</>}>{a?.folder && window.omni && <button className="btn btn-quiet" onClick={() => window.omni!.reveal(a.folder)}>Show</button>}</Row>
      <Backup />
      {!HERE && <Row title="Local only" about="Blocks every cloud model and web plugin, and saving to your Google Drive. Only models on this PC or your network can be used."><Switch label="Local only" on={s.general.local_only} onChange={(local_only) => saveSettings({ general: { ...s.general, local_only } })} /></Row>}
      {children}
    </>
  );
}
