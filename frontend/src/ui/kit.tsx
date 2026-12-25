import { Check, ChevronDown, X } from "lucide-react";
import { useEffect, useId, useRef, useState, type CSSProperties, type ReactNode } from "react";

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");
export const roleStyle = (color?: string) => (color ? ({ "--role": color } as CSSProperties) : undefined);

export function Dot({ color, size = 8, live }: { color: string; size?: number; live?: boolean }) {
  return <span className={cx("inline-block shrink-0 rounded-full", live && "animate-breathe")} style={{ background: color, width: size, height: size }} />;
}

export function Mark({ size = 26 }: { size?: number }) {
  return <img src="./icon.svg" width={size} height={size} alt="" className="rounded-[7px]" draggable={false} />;
}

/** Closes on Escape or a click elsewhere. */
export function usePopover() {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const down = (e: PointerEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); setOpen(false); } };
    addEventListener("pointerdown", down); addEventListener("keydown", key, true);
    return () => { removeEventListener("pointerdown", down); removeEventListener("keydown", key, true); };
  }, [open]);
  return { open, setOpen, ref };
}

export interface Option { value: string; label: string; hint?: string; color?: string; group?: string; icon?: ReactNode; disabled?: boolean }

export function Picker({ value, options, onChange, label, icon, align = "left", search, up, wide, empty, plain, tight }: {
  value: string; options: Option[]; onChange: (v: string) => void; label: string; icon?: ReactNode; align?: "left" | "right";
  search?: boolean; up?: boolean; wide?: boolean; empty?: ReactNode; plain?: boolean; tight?: boolean;
}) {
  const { open, setOpen, ref } = usePopover();
  const [q, setQ] = useState("");
  const id = useId();
  const cur = options.find((o) => o.value === value);
  const list = options.filter((o) => !q || `${o.label} ${o.group ?? ""}`.toLowerCase().includes(q.toLowerCase()));
  return (
    <div ref={ref} className="relative min-w-0" data-nodrag>
      <button type="button" aria-haspopup="listbox" aria-expanded={open} aria-controls={id} aria-label={`${label}: ${cur?.label ?? "not set"}`} title={label}
        onClick={() => { setOpen(!open); setQ(""); }}
        className={cx("flex max-w-full items-center rounded-lg transition-colors", tight ? "h-7 gap-1 px-1.5 text-[12.5px]" : "h-8 gap-2 px-2.5 text-[13px] font-medium",
          plain ? "w-full border border-edge bg-side hover:border-dim" : "hover:bg-lift", open && !plain && "bg-lift", cur && !tight ? "text-ink" : "text-dim")}>
        {cur?.color ? <Dot color={cur.color} /> : cur?.icon ?? icon}
        <span className="truncate">{cur?.label ?? label}</span>
        <ChevronDown size={14} className="ml-auto shrink-0 text-dim" />
      </button>
      {open && (
        <div id={id} role="listbox" aria-label={label}
          className={cx("animate-pop absolute z-50 max-h-[min(420px,60vh)] overflow-y-auto rounded-xl border border-edge bg-raised p-1.5 shadow-pop",
            wide ? "w-80 max-w-[86vw]" : "min-w-56", align === "right" ? "right-0" : "left-0", up ? "bottom-full mb-2" : "top-full mt-2")}>
          {search && <input autoFocus className="field mb-1.5 h-9" placeholder={`Search ${label.toLowerCase()}`} value={q} onChange={(e) => setQ(e.target.value)} />}
          {list.map((o, i) => (
            <div key={o.value}>
              {o.group && o.group !== list[i - 1]?.group && <div className="px-2.5 pb-1 pt-2.5 text-xs text-dim">{o.group}</div>}
              <button type="button" role="option" aria-selected={o.value === value} disabled={o.disabled}
                onClick={() => { onChange(o.value); setOpen(false); }}
                className="flex w-full items-start gap-2.5 rounded-lg px-2.5 py-2 text-left hover:bg-lift disabled:opacity-40">
                {(o.color || o.icon) && <span className="mt-[5px] grid w-4 shrink-0 place-items-center text-dim">{o.color ? <Dot color={o.color} size={9} /> : o.icon}</span>}
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">{o.label}</span>
                  {o.hint && <span className="block text-[12.5px] leading-snug text-dim">{o.hint}</span>}
                </span>
                {o.value === value && <Check size={15} className="mt-0.5 shrink-0 text-role" />}
              </button>
            </div>
          ))}
          {!list.length && <div className="p-3 text-dim">{q ? "Nothing matches." : empty ?? "Nothing to choose yet."}</div>}
        </div>
      )}
    </div>
  );
}

export function Switch({ on, onChange, label }: { on: boolean; onChange: (v: boolean) => void; label: string }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} onClick={() => onChange(!on)}
      className="relative h-[22px] w-10 shrink-0 rounded-full transition-colors" style={{ background: on ? "var(--role)" : "var(--color-edge)" }}>
      <span className={cx("absolute left-[3px] top-[3px] size-4 rounded-full transition-transform duration-200", on ? "translate-x-[18px] bg-canvas" : "bg-soft")} />
    </button>
  );
}

export function Row({ title, about, children, stack }: { title: string; about?: ReactNode; children?: ReactNode; stack?: boolean }) {
  return (
    <div className={cx("border-b border-line py-4 last:border-0", !stack && "flex flex-wrap items-center justify-between gap-x-8 gap-y-3")}>
      <div className="min-w-0 max-w-xl flex-1 basis-60">
        <div className="font-medium">{title}</div>
        {about && <div className="mt-0.5 text-[13px] text-dim">{about}</div>}
      </div>
      {children && <div className={stack ? "mt-3" : "shrink-0"}>{children}</div>}
    </div>
  );
}

export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return (
    <dialog ref={ref} onClose={onClose} onClick={(e) => e.target === ref.current && onClose()} aria-label={title}
      className={cx("m-auto w-full rounded-2xl border border-edge bg-raised p-0 text-ink shadow-pop backdrop:bg-black/60", wide ? "max-w-3xl" : "max-w-lg")}>
      <div className="flex items-center justify-between border-b border-line px-5 py-3.5">
        <h2 className="text-base font-semibold">{title}</h2>
        <button className="icon-btn" aria-label="Close" onClick={onClose}><X size={17} /></button>
      </div>
      <div className="max-h-[70vh] overflow-y-auto p-5">{children}</div>
    </dialog>
  );
}
