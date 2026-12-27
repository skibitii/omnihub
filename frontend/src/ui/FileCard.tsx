import { Download, FolderOpen, Globe, Monitor, Package, Play, QrCode } from "lucide-react";
import { useState } from "react";
import { attempt, call, HERE, bring, installApp, PHONE, tryApp, type AppFile } from "../api";
import { useStore } from "../store";
import { cx } from "./kit";

interface Link { link: string; url: string; qr: string }

/** A finished app: look at it, open it, or get it onto a device. */
export function FileCard({ file }: { file: AppFile }) {
  const { app, set, installed, threadId } = useStore();
  const [share, setShare] = useState<Link | null>(null);
  const [busy, setBusy] = useState(false);
  const away = !!file.workspace_id && !!app && !app.workspaces.some((w) => w.id === file.workspace_id), was = app?.threads.find((t) => t.id === threadId)?.config.home;
  const home = file.on ? { kind: "pc", id: file.on, name: app?.account?.pcs?.find((p) => p.id === file.on)?.name ?? (was?.id === file.on ? was.name : "") } : was;
  const ws = app?.workspaces.find((w) => w.id === file.workspace_id) ?? app?.workspaces[0];
  if (!ws) return null;
  const pc = file.path.endsWith(".exe"), site = file.path.endsWith(".zip"), mine = { ...file, workspace_id: ws.id }, there = HERE && !!file.package && installed.includes(file.package);
  const at = `/workspaces/${ws.id}`, q = `?path=${encodeURIComponent(file.path)}`;
  const Icon = pc ? Monitor : site ? Globe : Package;
  return (
    <section aria-label={file.name} className="my-2 rounded-2xl border border-edge bg-side p-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <span className="grid size-11 shrink-0 place-items-center rounded-xl bg-role text-canvas"><Icon size={22} /></span>
        <div className="min-w-0 flex-1 basis-40"><p className="truncate text-[15px] font-semibold">{file.name.replace(/\.(apk|exe|zip)$/, "")}</p>
          <p className="text-[13px] text-dim">{pc ? "Windows program" : site ? "Website" : "Android app"}, {file.size < 1e6 ? `${Math.max(1, Math.round(file.size / 1e3))} KB` : `${(file.size / 1e6).toFixed(1)} MB`}</p></div>
        {away ? <div className="flex flex-wrap items-center gap-3"><span className="text-[13px] text-dim">{busy ? "Fetching it" : `On ${home?.name || "your other device"}`}</span>
          {HERE && home?.kind === "pc" && <button className="btn btn-main h-9" disabled={busy} onClick={async () => { setBusy(true); await bring(file, home.id, threadId!); setBusy(false); }}><Download size={15} />{file.path.endsWith(".apk") ? "Install here" : "Get it here"}</button>}</div>
        : <div className="flex flex-wrap gap-2">
          {window.omni && <button className="icon-btn size-9" aria-label="Show file" title="Show file" onClick={() => window.omni!.reveal(`${ws.path}\\${file.path.replace(/\//g, "\\")}`)}><FolderOpen size={16} /></button>}
          {file.folder && (HERE || window.omni) && !(pc && window.omni) && <button className={cx("btn h-9", site ? "btn-main" : "btn-quiet")} onClick={() => tryApp(mine)}><Play size={15} />{site ? "Open" : "Try it"}</button>}
          {site || (pc && HERE) ? HERE && <button className={cx("btn h-9", site ? "btn-quiet" : "btn-main")} onClick={() => installApp(mine)}><Download size={15} />Save to Downloads</button>
            : pc ? window.omni && <button className="btn btn-main h-9" onClick={() => attempt(call("POST", `${at}/launch${q}`))}><Play size={15} />Open</button>
            : window.omni ? <button className="btn btn-main h-9" aria-expanded={!!share} onClick={async () => setShare(share ? null : (await attempt(call<Link>("POST", `${at}/share${q}`))) ?? null)}><QrCode size={15} />Put it on a phone</button>
            : there ? <button className="btn btn-main h-9" onClick={() => attempt(call("POST", "/device/launch", { package: file.package }))}><Play size={15} />Open</button>
            : <button className="btn btn-main h-9" onClick={() => installApp(mine)}><Download size={15} />{PHONE ? "Install" : "Download"}</button>}
        </div>}
      </div>
      {share && (share.url
        ? <div className="mt-4 flex flex-wrap items-center gap-5 border-t border-line pt-4"><img alt="Download code" className="size-36 rounded-xl bg-white p-2" src={`data:image/svg+xml;utf8,${encodeURIComponent(share.qr)}`} />
          <div className="max-w-xs text-soft"><p className="font-medium text-ink">Scan it with the phone's camera</p><p className="mt-1">The phone downloads the app and asks before it installs. Use the same Wi-Fi as this PC. The code works for 15 minutes.</p></div></div>
        : <div className="mt-4 flex flex-wrap items-center gap-3 border-t border-line pt-4 text-soft"><span className="min-w-0 flex-1">Phones can't reach this PC yet. Turn on devices first.</span><button className="btn btn-quiet h-9" onClick={() => set({ settings: "devices" })}>Open device settings</button></div>)}
    </section>
  );
}
