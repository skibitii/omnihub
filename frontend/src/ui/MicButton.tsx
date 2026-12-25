import { Mic as Icon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { PHONE } from "../api";
import { useStore } from "../store";
import { canListen, Mic } from "../voice";
import { cx } from "./kit";

/** Voice to text for a chat. Click once, talk, and click again or send. */
export function MicButton({ said, hearing, off }: { said: (text: string) => void; hearing: (text: string) => void; off: unknown }) {
  const [on, setOn] = useState(false);
  const mic = useRef<Mic | null>(null), glow = useRef<HTMLSpanElement>(null), toast = useStore((s) => s.toast);
  const end = () => { if (!mic.current) return; mic.current.stop(); mic.current = null; setOn(false); hearing(""); window.omni?.hush(false); };
  useEffect(() => end, []);
  useEffect(end, [off]);
  useEffect(() => {
    if (!on) return;
    const t = setInterval(() => { if (glow.current) glow.current.style.transform = `scale(${1 + (mic.current?.level ?? 0) * 0.25})`; }, 70);
    return () => clearInterval(t);
  }, [on]);
  if (!PHONE && !canListen()) return null;
  const click = async () => {
    if (on) return end();
    if (PHONE) {
      try { const t = await (await import("../device/native")).dictate(); if (t) said(t); } catch (e) { toast((e as Error).message, "error"); }
      return;
    }
    setOn(true); window.omni?.hush(true);
    mic.current = new Mic("type", (h) => {
      if (h.type === "partial") hearing(h.text);
      else if (h.type === "said") { hearing(""); said(h.text); }
      else if (h.type === "nothing") hearing("");
      else if (h.type === "error") { end(); toast(h.text, "error"); }
    });
  };
  return (
    <button className={cx("icon-btn relative", on && "text-role")} aria-pressed={on} aria-label={on ? "Stop voice typing" : "Voice typing"} title={on ? "Stop voice typing" : "Voice typing"} onClick={click}>
      {on && <span ref={glow} className="absolute inset-0.5 rounded-full bg-role/20 transition-transform duration-75" />}<Icon size={17} className="relative" />
    </button>
  );
}
