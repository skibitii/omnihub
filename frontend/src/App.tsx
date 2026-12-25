import { Download, WifiOff, X } from "lucide-react";
import { useEffect, useState } from "react";
import { installApp, killAll, openLink, openThread, OVERLAY, pairLink, PHONE, STAGE } from "./api";
import { Main } from "./screens/Main";
import { Box, Stage } from "./screens/Agent";
import { Settings } from "./screens/Settings";
import { Start, Welcome } from "./screens/Welcome";
import { useStore } from "./store";
import { cx, Mark, Modal } from "./ui/kit";
import { Sidebar } from "./ui/Sidebar";
import { UpdateCard } from "./ui/UpdateCard";
import { watch } from "./update";

if (OVERLAY || STAGE) document.body.classList.add("overlay");

function Toasts() {
  const toasts = useStore((s) => s.toasts);
  return (
    <div aria-live="polite" className="pointer-events-none fixed bottom-6 right-6 z-[60] flex max-w-sm flex-col gap-2 max-md:inset-x-4 max-md:bottom-24">
      {toasts.map((t) => <div key={t.id} className={cx("animate-pop pointer-events-auto rounded-xl border bg-raised px-4 py-3 shadow-pop", t.level === "error" ? "border-bad/50" : "border-edge")}>{t.text}</div>)}
    </div>
  );
}

/** On an Android browser: hand the pairing over to the app, or get the app from the PC. */
function GetApp() {
  const [on, setOn] = useState(() => !window.omni && !PHONE && /Android|CrOS/.test(navigator.userAgent) && !localStorage.getItem("omnihub.noapp"));
  if (!on) return null;
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-line bg-side px-4 py-2 text-[13px]"><span className="min-w-0 flex-1 text-soft">OmniHub is also an Android app.</span>
      <button className="btn btn-quiet h-8 px-3" onClick={() => openLink("/OmniHub.apk")}>Download</button><button className="btn btn-main h-8 px-3" onClick={() => { location.href = pairLink(); }}>Open in the app</button>
      <button className="icon-btn" aria-label="Hide" onClick={() => { localStorage.setItem("omnihub.noapp", "1"); setOn(false); }}><X size={16} /></button></div>
  );
}

/** A finished app, running inside OmniHub so the person can judge it before it is installed. */
function Trying() {
  const { trying: t, set } = useStore();
  const [wide, setWide] = useState(false);
  if (!t) return null;
  const phone = t.path.endsWith(".apk") && !wide, close = () => set({ trying: null });
  return (
    <div role="dialog" aria-modal aria-label={t.name} className="fixed inset-0 z-50 flex flex-col bg-canvas">
      <div className="drag flex h-[52px] shrink-0 items-center gap-2 border-b border-line px-3" style={{ paddingRight: window.omni ? 150 : undefined }}>
        <button className="btn btn-quiet h-8" onClick={close}><X size={15} />Close</button><span className="min-w-0 flex-1 truncate px-2 font-semibold">{t.name}</span>
        {t.path.endsWith(".apk") && <button className="btn btn-bare h-8" onClick={() => setWide(!wide)}>{wide ? "Phone size" : "Full size"}</button>}
        {t.path.endsWith(".exe") && <button className="btn btn-main h-8" onClick={() => { close(); void installApp({ path: t.path, name: `${t.name}.exe`, workspace_id: t.workspace }); }}><Download size={15} />Install</button>}
      </div>
      <div className="grid min-h-0 flex-1 place-items-center bg-side p-4">
        <iframe title={t.name} src={t.url} sandbox="allow-scripts allow-same-origin allow-forms allow-modals allow-downloads" className={cx("bg-white", phone ? "h-full max-h-[860px] w-[400px] max-w-full rounded-[28px] border-[6px] border-lift" : "size-full rounded-xl")} />
      </div>
    </div>
  );
}

export function App() {
  const { phase, app, settings } = useStore();
  const [file, setFile] = useState<{ name: string; content: string } | null>(null);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "n") { e.preventDefault(); void openThread(null); }
      if ((e.ctrlKey || e.metaKey) && e.key === "b") { e.preventDefault(); useStore.setState((s) => ({ sidebar: !s.sidebar })); }
      if (e.ctrlKey && e.altKey && e.key === "End") void killAll();
    };
    const show = (e: Event) => setFile((e as CustomEvent<{ name: string; content: string }>).detail);
    addEventListener("keydown", key); addEventListener("omni:file", show);
    return () => { removeEventListener("keydown", key); removeEventListener("omni:file", show); };
  }, []);
  const ready = !!app && !OVERLAY && !STAGE;
  useEffect(() => (ready ? watch() : undefined), [ready]);
  if (STAGE) return app && <Stage />;
  if (phase === "pair") return <><Start /><Toasts /></>;
  if (!app) return <div className="grid h-full place-items-center"><div className="flex flex-col items-center gap-4 text-dim"><span className="animate-breathe"><Mark size={52} /></span>Starting OmniHub</div></div>;
  if (OVERLAY) return <Box />;
  if (!app.settings.general.onboarded) return <><Welcome /><Toasts /></>;
  return (
    <div className="flex h-full flex-col"><GetApp /><div className="flex min-h-0 flex-1">
      <Sidebar />
      <Main />
      {settings && <Settings />}
      <Trying />
      <UpdateCard />
      {file && <Modal wide title={file.name} onClose={() => setFile(null)}><pre className="overflow-x-auto whitespace-pre font-mono text-[12.5px] leading-relaxed text-soft">{file.content}</pre></Modal>}
      {phase === "offline" && <div role="status" className="fixed left-1/2 top-16 z-50 flex -translate-x-1/2 items-center gap-2 rounded-full border border-edge bg-raised px-4 py-2 shadow-pop"><WifiOff size={15} className="text-warn" />Reconnecting</div>}
      <Toasts />
    </div></div>
  );
}
