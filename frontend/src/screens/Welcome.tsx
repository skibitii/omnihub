import { ArrowLeft, Check, Hand, Loader2, Rocket, Smartphone, Monitor, type LucideIcon } from "lucide-react";
import { useState } from "react";
import { attempt, call, connect, HERE, offered, PHONE, saveSettings, savePair, setPlace } from "../api";
import { useStore } from "../store";
import { useAllowed } from "../ui/allowed";
import { Mark, Row } from "../ui/kit";
import { Before } from "./Account";
import { ProviderList } from "./Providers";

function Choice({ icon: Icon, title, about, main, onClick, disabled }: { icon: LucideIcon; title: string; about: string; main?: boolean; onClick: () => void; disabled?: boolean }) {
  return (
    <button disabled={disabled} onClick={onClick} className={`flex w-full items-start gap-4 rounded-2xl border p-5 text-left transition-colors disabled:opacity-40 ${main ? "border-transparent bg-role text-canvas hover:brightness-110" : "border-edge hover:bg-raised"}`}>
      <Icon size={22} className="mt-0.5 shrink-0" /><span><span className="block text-[17px] font-semibold">{title}</span><span className={`mt-1 block text-[14px] leading-relaxed ${main ? "" : "text-dim"}`}>{about}</span></span>
    </button>
  );
}

/** Android asks these once. Turning them on here means nothing interrupts the work later. */
export function DevicePermissions() {
  const a = useAllowed();
  if (!a) return null;
  const one = (what: "install" | "files" | "notify", title: string, about: string) => (
    <Row title={title} about={about}>{a[what] ? <span className="flex items-center gap-1.5 text-good"><Check size={16} />Allowed</span> : <button className="btn btn-quiet h-9" onClick={() => attempt(call("POST", "/device/allow", { what }))}>Allow</button>}</Row>
  );
  return <>{one("install", "Install the apps it makes", "Android still shows one Install button for each new app. No app is allowed to skip that.")}
    {a.files !== null && one("files", "Work with your files", "Lets every AI you connect read and change files in your shared storage, such as Downloads and Documents.")}
    {one("notify", "Show when it is working", "Keeps the work going while you use other apps.")}</>;
}

export function Welcome() {
  const { app, providers, providersLoading } = useStore();
  const [step, setStep] = useState(0);
  const ready = providers.filter((p) => p.ready && p.models.length && p.id !== "demo");
  const g = app!.settings.general, known = app!.account?.state === "on"; // signed in: their chats are here, and maybe a PC of theirs does the work
  const done = (free: boolean, demo?: boolean) => saveSettings({ general: { ...g, onboarded: true, permission: free ? "bypass" : HERE ? "ask" : "risky", file_access: free ? "all" : "workspace", default_model: demo ? "demo/scripted" : g.default_model } });
  const head = "mt-6 text-balance text-[clamp(28px,4vw,38px)] font-semibold leading-tight tracking-[-.025em]";
  if (step) return (
    <div key="how" className="flex h-full flex-col overflow-y-auto">
      <div className="drag h-10 shrink-0" />
      <div className="mx-auto w-full max-w-[680px] px-6 pb-10">
        <button className="btn btn-bare -ml-3 h-9" onClick={() => setStep(0)}><ArrowLeft size={16} />Your AIs</button>
        <h1 className={head}>How should it work?</h1>
        <p className="mb-7 mt-3 max-w-[58ch] text-[15px] text-dim">This is the only time OmniHub asks. You can change it in Settings.</p>
        {HERE && <div className="mb-7"><DevicePermissions /></div>}
        <div className="space-y-3">
          <Choice main icon={Rocket} title="Do it all for me" onClick={() => done(true)} about={HERE
            ? "You say what you want. Your AIs plan it, write it, test it and hand it to Android to install, without questions in between."
            : "You say what you want. Your AIs plan it, write it, run it, test it and install it, without questions in between. Every AI you connect can use your files, run commands and control this PC. Only commands that could wipe or break Windows still ask."} />
          <Choice icon={Hand} title="Ask me first" onClick={() => done(false)} about={HERE ? "Each step waits for your yes, and the AIs only see their own project folder." : "The AIs stay in their project folder. Commands and mouse control wait for your yes."} />
        </div>
      </div>
    </div>
  );
  return (
    <div className="flex h-full flex-col overflow-y-auto">
      <div className="drag h-10 shrink-0" />
      <div className="mx-auto w-full max-w-[680px] px-6 pb-10">
        <Mark size={52} />
        <h1 className={head}>Connect your AIs</h1>
        <p className="mb-8 mt-3 max-w-[58ch] text-[15px] text-dim">OmniHub puts them to work as one team. {ready.length ? `It already found ${ready.map((p) => p.name).join(" and ")}, so you can go on right away.` : HERE ? "Sign in with your ChatGPT account, or add another AI. One is enough, more work better together." : "Sign in with your ChatGPT account, use another AI, or run a free model on this PC. One is enough, more work better together."}</p>
        <Before />
        <ProviderList brief />
      </div>
      <div className="sticky bottom-0 mt-auto border-t border-line bg-canvas py-4"><div className="mx-auto flex max-w-[680px] flex-wrap items-center gap-3 px-6">
        <button className="btn btn-main h-10 px-5" disabled={!ready.length && !known} onClick={() => setStep(1)}>{!ready.length && !known && providersLoading ? <><Loader2 size={15} className="animate-spin" />Looking for AIs</> : "Continue"}</button>
        {HERE ? <button className="btn btn-bare h-10" onClick={() => setPlace(null)}>Use my PC instead</button> : <button className="btn btn-bare h-10" onClick={() => done(false, true)}>Look around with a demo model</button>}</div></div>
    </div>
  );
}

/** First start of the Android app. */
export function Start() {
  const [pair, setPair] = useState(!PHONE || !!offered.link);
  if (pair) return <Pair back={PHONE ? () => setPair(false) : undefined} />;
  return (
    <div className="flex h-full items-center overflow-y-auto px-6 py-10"><div className="mx-auto w-full max-w-md">
      <Mark size={52} /><h1 className="mb-7 mt-6 text-balance text-3xl font-semibold leading-tight tracking-[-.02em]">Where should your AIs work?</h1>
      <div className="space-y-3">
        <Choice main icon={Smartphone} title="On this device" about="Makes and installs apps right here. No PC needed. You sign in to your AI in the next step." onClick={() => setPlace("here")} />
        <Choice icon={Monitor} title="On my PC" about="This device becomes the remote of OmniHub on your Windows PC, with everything the PC can do." onClick={() => setPair(true)} />
      </div>
    </div></div>
  );
}

function Pair({ back }: { back?: () => void }) {
  const [link, setLink] = useState(offered.link);
  const [busy, setBusy] = useState(false);
  const go = async () => {
    const m = /^(https?:\/\/[^/#?]+).*[#&?]pair=([\w-]+)/.exec(link.trim());
    if (!m) return void useStore.getState().toast("That is not a pairing link. Copy it from OmniHub on your PC.", "error");
    setBusy(true); savePair({ url: m[1], token: m[2] });
    if (await attempt(call("GET", "/ping"))) { useStore.setState({ phase: "starting" }); await connect(); } else localStorage.removeItem("omnihub.pair");
    setBusy(false);
  };
  return (
    <div className="flex h-full items-center overflow-y-auto px-6 py-10"><div className="mx-auto w-full max-w-md">
      {back ? <button className="btn btn-bare -ml-3 h-9" onClick={back}><ArrowLeft size={16} />Back</button> : <Mark size={52} />}<h1 className="mt-6 text-3xl font-semibold leading-tight tracking-[-.02em]">Pair with your PC</h1>
      <p className="mt-3 text-[15px] text-dim">Your agents run on your PC. This app is the remote.</p>
      <ol className="my-6 list-decimal space-y-2 pl-5 text-soft marker:text-dim"><li>On your PC, open OmniHub, then Settings, then Phone and devices.</li><li>Turn on devices on this network and restart OmniHub.</li><li>Scan the code with this device's camera, then choose Open in the app. Or paste the pairing link here. Both devices must be on the same Wi-Fi.</li></ol>
      <form onSubmit={(e) => { e.preventDefault(); void go(); }} className="space-y-3"><input className="field h-11" aria-label="Pairing link" placeholder="http://192.168.1.20:8765/#pair=" autoCapitalize="off" autoCorrect="off" value={link} onChange={(e) => setLink(e.target.value)} />
        <button className="btn btn-main h-11 w-full" disabled={!link.trim() || busy}>Pair</button></form>
    </div></div>
  );
}
