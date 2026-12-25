import { ArrowUpCircle } from "lucide-react";
import { PHONE } from "../api";
import { useStore } from "../store";
import { byItself, check, install, later, UPDATES } from "../update";

/** Asks once for each new version. "Later" leaves a quiet line above Settings. */
export function UpdateCard() {
  const { update: u, app } = useStore();
  if (!u || u.step === "later") return null;
  const busy = app?.runs.some((r) => r.status === "running");
  return (
    <section aria-label="Update" className="animate-pop fixed right-4 top-16 z-[55] w-[330px] rounded-2xl border border-edge bg-raised p-4 shadow-pop max-md:inset-x-4 max-md:w-auto">
      <h2 className="flex items-center gap-2 font-semibold"><ArrowUpCircle size={17} className="text-role" />OmniHub {u.version} is out</h2>
      {u.step === "new" ? <>
        {u.notes && <p className="mt-2 max-h-40 overflow-y-auto whitespace-pre-line text-[13px] leading-relaxed text-soft">{u.notes}</p>}
        <p className="mt-2 text-[13px] leading-relaxed text-dim">{byItself() && !app?.settings.general.local_only ? PHONE ? "It installs by itself after you leave OmniHub. The first time, press Update, because Android wants your OK." : "It installs by itself when nobody has used this PC for three minutes, or when you quit OmniHub. You can also do it now." : busy ? "Your AIs are still working. Updating now stops them, and you can continue afterwards." : PHONE ? "Android may ask you to confirm. Your chats and settings stay." : "OmniHub closes for a minute and opens again by itself. Your chats and settings stay."}</p>
        <div className="mt-3 flex gap-2"><button className="btn btn-main h-8 px-4" onClick={() => void install()}>Update</button><button className="btn btn-quiet h-8 px-3" onClick={later}>Later</button></div>
      </> : <>
        <div role="progressbar" aria-label="Download" aria-valuenow={Math.round(u.share * 100)} className="mt-3 h-1.5 overflow-hidden rounded-full bg-lift"><div className="h-full rounded-full bg-role transition-[width]" style={{ width: `${u.share * 100}%` }} /></div>
        <p role="status" className="mt-2 text-[13px] text-soft">{u.step === "loading" ? `Downloading, ${Math.round(u.share * 100)}%` : PHONE ? "Installing. If Android asks, press Update. OmniHub closes for a moment." : "Installing. OmniHub opens again by itself in about a minute."}</p>
      </>}
    </section>
  );
}

export function UpdateRow() {
  const { update: u, set } = useStore();
  if (u?.step !== "later") return null;
  return <button className="mx-3 mb-1 flex h-10 items-center gap-2.5 rounded-lg px-2.5 text-role hover:bg-raised" onClick={() => set({ update: { ...u, step: "new" }, drawer: false })}><ArrowUpCircle size={17} />Update to {u.version}</button>;
}

export const CheckButton = () => (UPDATES ? <button className="mt-0.5 block text-soft underline-offset-4 hover:text-ink hover:underline" onClick={() => void check(true)}>Look for updates</button> : null);
