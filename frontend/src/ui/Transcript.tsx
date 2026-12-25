import { AppWindow, ArrowRight, Check, ChevronRight, CircleAlert, Copy, Eye, FilePen, FileSearch, FileText, Globe, ListTree,
  Loader2, Monitor, MousePointer2, Package, Play, Plug, Terminal, X, Zap, type LucideIcon, Search, Users, PanelsTopLeft, MousePointerClick, ScanText } from "lucide-react";
import { memo, useMemo, useState, type ReactNode } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { modelName, roleOf, usage, useStore } from "../store";
import type { Diff, Message, Part } from "../types";
import { USAGE, type AppFile } from "../api";
import { FileCard } from "./FileCard";
import { cx, Dot, roleStyle } from "./kit";

const ICONS: Record<string, LucideIcon> = {
  read_file: FileText, write_file: FilePen, edit_file: FilePen, list_files: ListTree, search_files: FileSearch, run_command: Terminal,
  computer: MousePointer2, screenshot: Eye, watch_screen: Eye, react: Zap, show_on_screen: MousePointer2, open_url: Globe, open_app: AppWindow, build_apk: Package, build_windows_app: Monitor, try_app: Play,
  read_window: ScanText, read_screen: ScanText, use_controls: MousePointerClick, use_screen: MousePointerClick, touch: MousePointerClick, window: PanelsTopLeft, look_up: Search, files: FileSearch, team: Users, hand_over: Users,
};

/** Why something did not work. A used-up ChatGPT plan comes with the way to change that. */
export function Trouble({ text }: { text: string }) {
  if (!text.includes(USAGE)) return <>{text}</>;
  return (
    <span className="min-w-0"><span className="block font-medium">Usage limit reached</span>{text.replace(` Manage it at ${USAGE}.`, "")}
      <a className="btn btn-main mt-2.5 flex h-8 w-fit" href={USAGE} target="_blank" rel="noreferrer">Manage usage</a></span>
  );
}

/** Phones reach OmniHub over plain http, where browsers switch the clipboard API off. */
function copyText(text: string) {
  if (navigator.clipboard) return void navigator.clipboard.writeText(text);
  const t = Object.assign(document.createElement("textarea"), { value: text });
  document.body.append(t); t.select(); document.execCommand("copy"); t.remove();
}

export function CopyButton({ text, className }: { text: string; className?: string }) {
  const [ok, setOk] = useState(false);
  return (
    <button className={cx("icon-btn size-7", className)} aria-label={ok ? "Copied" : "Copy"} title={ok ? "Copied" : "Copy"}
      onClick={() => { copyText(text); setOk(true); setTimeout(() => setOk(false), 1400); }}>
      {ok ? <Check size={14} className="text-good" /> : <Copy size={14} />}
    </button>
  );
}

const textOf = (n: ReactNode): string => (typeof n === "string" ? n : Array.isArray(n) ? n.map(textOf).join("") :
  n && typeof n === "object" && "props" in n ? textOf((n.props as { children?: ReactNode }).children) : "");

export const Prose = memo(({ text }: { text: string }) => (
  <div className="prose-chat">
    <Markdown remarkPlugins={[remarkGfm]} components={{
      a: ({ children, href }) => <a href={href} target="_blank" rel="noreferrer noopener">{children}</a>,
      pre: ({ children }) => {
        const cls = (children as { props?: { className?: string } })?.props?.className ?? "";
        const code = textOf(children).replace(/\n$/, "");
        return (
          <div className="group/code overflow-hidden rounded-xl border border-line bg-side">
            <div className="flex h-9 items-center justify-between border-b border-line pl-3.5 pr-1.5 text-[12.5px] text-dim">
              <span>{cls.replace("language-", "") || "text"}</span><CopyButton text={code} />
            </div>
            <pre className="overflow-x-auto p-3.5 font-mono text-[13px] leading-relaxed text-soft">{code}</pre>
          </div>
        );
      },
    }}>{text}</Markdown>
  </div>
));

const diffLines = (d: Diff) => d.diff.split("\n").filter((l) => !/^(---|\+\+\+) /.test(l));
const Counts = ({ lines }: { lines: string[] }) => (
  <span className="flex shrink-0 gap-2 tabular-nums"><span className="text-good">+{lines.filter((l) => l.startsWith("+")).length}</span><span className="text-bad">-{lines.filter((l) => l.startsWith("-")).length}</span></span>
);
const DiffLines = ({ lines }: { lines: string[] }) => (
  <div className="max-h-96 overflow-auto py-1.5 font-mono text-[12.5px] leading-[1.65]">
    <div className="w-max min-w-full">{lines.slice(0, 1200).map((l, i) => (
      <div key={i} className={cx("whitespace-pre px-3.5", l.startsWith("+") ? "bg-good/10 text-good" : l.startsWith("-") ? "bg-bad/10 text-bad"
        : l.startsWith("@@") ? "py-1 text-dim" : "text-soft")}>{l || " "}</div>
    ))}</div>
  </div>
);

export function DiffView({ diff, open = true }: { diff: Diff; open?: boolean }) {
  const lines = useMemo(() => diffLines(diff), [diff]);
  return (
    <details open={open} className="group/diff overflow-hidden rounded-xl border border-line bg-side">
      <summary className="flex h-10 list-none items-center gap-2.5 px-3 text-[13px] hover:bg-raised">
        <ChevronRight size={14} className="shrink-0 text-dim transition-transform group-open/diff:rotate-90" />
        <span className="min-w-0 truncate font-mono text-[12.5px]">{diff.path}</span>
        <span className="ml-auto"><Counts lines={lines} /></span>
      </summary>
      <div className="border-t border-line"><DiffLines lines={lines} /></div>
    </details>
  );
}

function headline(p: Extract<Part, { type: "tool" }>): string {
  const a = p.args;
  if (p.name === "computer" && Array.isArray(a.actions))
    return (a.actions as Record<string, unknown>[]).map((x) => [String(x.action).replace("_", " "), x.keys ?? (x.text ? `"${String(x.text).slice(0, 40)}"` : "")].filter(Boolean).join(" ")).join(", ");
  if (p.name === "react" && Array.isArray(a.rules)) return `${a.rules.length} ${a.rules.length === 1 ? "rule" : "rules"} for ${a.seconds ?? 20} seconds`;
  if (p.name === "show_on_screen" && Array.isArray(a.marks)) return (a.marks as { text?: string; kind: string }[]).map((m) => m.text || m.kind).join(", ") || "clear";
  if (["use_controls", "use_screen", "touch", "window"].includes(p.name)) return Array.isArray(a.actions) ? (a.actions as Record<string, unknown>[]).map((x) => [String(x.do ?? "").replace("_", " "), x.window ?? (x.text ? `"${String(x.text).slice(0, 40)}"` : "")].filter(Boolean).join(" ")).join(", ") : "";
  if (["read_window", "read_screen"].includes(p.name)) return String(a.find ?? "");
  if (p.name === "team") return String(a.text ?? a.do ?? "");
  if (p.name === "look_up") return String(a.query ?? a.url ?? "");
  if (p.name === "screenshot") return a.zoom ? "closer" : "";
  if (p.name === "try_app") return `${a.folder ?? ""}${a.screen ? `, ${a.screen} size` : ""}`;
  return String(a.path ?? a.command ?? a.pattern ?? a.url ?? a.name ?? a.title ?? a.Path ?? a.CommandLine ?? Object.values(a)[0] ?? "");
}

function ToolRow({ part }: { part: Extract<Part, { type: "tool" }> }) {
  const [open, setOpen] = useState(false);
  const Icon = ICONS[part.name] ?? Plug;
  const busy = part.state === "running" || part.state === "waiting";
  return (
    <div className="text-[13px]">
      <button onClick={() => setOpen(!open)} aria-expanded={open}
        className="group/tool flex w-full items-center gap-2.5 rounded-lg py-1.5 pr-2 text-left text-dim transition-colors hover:text-ink">
        {busy ? <Loader2 size={15} className="shrink-0 animate-spin text-role" /> : part.state === "done" ? <Icon size={15} className="shrink-0" />
          : <CircleAlert size={15} className="shrink-0 text-bad" />}
        <span className="shrink-0 font-medium text-soft">{part.title}</span>
        <span className="min-w-0 truncate font-mono text-[12.5px]">{headline(part)}</span>
        {part.diff && <Counts lines={diffLines(part.diff)} />}
        {part.state === "waiting" && <span className="shrink-0 text-warn">Waiting for you</span>}
        {part.state === "denied" && <span className="shrink-0 text-bad">Denied</span>}
        <ChevronRight size={14} className={cx("ml-auto shrink-0 opacity-0 transition group-hover/tool:opacity-100", open && "rotate-90 opacity-100")} />
      </button>
      {open && !part.diff && (
        <div className="mb-2 mt-1 space-y-2 rounded-xl border border-line bg-side p-3 font-mono text-[12.5px]">
          <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words text-soft">{JSON.stringify(part.args, null, 2)}</pre>
          {part.result && <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-words border-t border-line pt-2 text-dim">{part.result}</pre>}
        </div>
      )}
      {open && part.diff && <div className="mb-2 mt-1 overflow-hidden rounded-xl border border-line bg-side"><DiffLines lines={diffLines(part.diff)} /></div>}
    </div>
  );
}

function Reasoning({ text, live }: { text: string; live: boolean }) {
  return (
    <details className="group/think text-[13.5px] text-dim">
      <summary className="flex w-fit list-none items-center gap-1.5 rounded-lg py-1 hover:text-ink">
        <span className={cx(live && "animate-breathe")}>{live ? "Thinking" : "Thought it through"}</span>
        <ChevronRight size={14} className="transition-transform group-open/think:rotate-90" />
      </summary>
      <div className="my-1.5 whitespace-pre-wrap border-l-2 border-line pl-4 leading-relaxed">{text.trim()}</div>
    </details>
  );
}

/** Testers end with a line that is meant for OmniHub, not for people. */
const verdictless = (t: string) => t.replace(/^\W*VERDICT\W{0,6}(PASS|FIX)?\W*$/gim, "").trim();

/** The relay: a rail in the speaking role's colour. A handoff is where it changes. */
export const MessageView = memo(({ m, children, made }: { m: Message; children?: ReactNode; made?: AppFile[] }) => {
  const app = useStore((s) => s.app);
  const providers = useStore((s) => s.providers);
  if (m.kind === "user") {
    const images = m.parts.filter((p) => p.type === "image");
    return (
      <div className="flex justify-end py-3">
        <div className="max-w-[85%] rounded-2xl rounded-br-md bg-lift px-4 py-2.5">
          {images.map((p, i) => <img key={i} src={`data:${p.media_type};base64,${p.data}`} alt="Attached" className="mb-2 max-h-64 rounded-lg" />)}
          <div className="whitespace-pre-wrap text-[15px] leading-relaxed [overflow-wrap:anywhere]">{m.content}</div>
        </div>
      </div>
    );
  }
  if (m.kind === "handoff") {
    const h = m.parts.find((p) => p.type === "handoff");
    if (!h) return null;
    const from = h.from.map((r) => roleOf(app, r)), to = h.to.map((r) => roleOf(app, r));
    return (
      <div className="relative flex items-center gap-3 py-2.5 pl-8 text-[13.5px]">
        <span aria-hidden className="absolute bottom-0 left-[7px] top-0 w-[2px]" style={{ background: `linear-gradient(${from[0].color}, ${to[0].color})` }} />
        <div className="flex min-w-0 flex-wrap items-center gap-x-2.5 gap-y-1 rounded-xl bg-raised px-3.5 py-2">
          {from.map((r) => <span key={r.id} className="flex items-center gap-1.5 text-soft"><Dot color={r.color} />{r.name}</span>)}
          <ArrowRight size={14} className="text-dim" aria-label="handed off to" />
          {to.map((r) => <span key={r.id} className="flex items-center gap-1.5 font-medium"><Dot color={r.color} />{r.name}</span>)}
          <span className="text-dim">{h.stage}</span>
        </div>
      </div>
    );
  }
  if (m.kind === "plan") {
    const p = m.parts.find((x) => x.type === "plan");
    if (!p) return null;
    return (
      <section aria-label="Plan" className="my-3 rounded-2xl border border-line bg-side px-4 py-3.5">
        {p.summary && <p className="mb-3 text-[15px]">{p.summary}</p>}
        <ol className="space-y-2">{p.steps.map((s, i) => (
          <li key={i} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 text-[13.5px]">
            <span className="flex w-40 shrink-0 items-center gap-2 font-medium"><span className="flex -space-x-0.5">{s.agents.map((a, n) => <Dot key={n} color={roleOf(app, a.role).color} />)}</span><span className="truncate">{s.title}</span></span>
            <span className="min-w-0 text-dim">{s.agents.map((a) => `${roleOf(app, a.role).name} on ${modelName(providers, a.model)}`).join(", ")}</span>
          </li>
        ))}</ol>
      </section>
    );
  }
  if (m.kind === "system") return <div className="py-3 text-center text-[13px] text-dim">{m.content}</div>;

  const checkin = m.kind === "checkin";
  if (m.status === "replaced" && !m.parts.some((p) => (p.type === "text" && p.text.trim()) || p.type === "tool")) return null; // another AI took over right away
  const role = checkin ? { name: "Your check-in", color: "#ededf0" } : roleOf(app, m.role_id);
  const live = m.status === "streaming";
  const last = m.parts.at(-1);
  // Only the newest build of each app; older ones were overwritten.
  const files = new Map(m.parts.flatMap((p) => (p.type === "tool" && p.file ? [[p.file.path, p.file] as const] : [])));
  return (
    <article style={roleStyle(role.color)} className="group/msg relative pb-7 pl-8 pt-1">
      <span aria-hidden className="absolute bottom-0 left-[7px] top-3 w-[2px] bg-role opacity-45" />
      <span aria-hidden className="absolute left-0 top-[9px] grid size-4 place-items-center rounded-full bg-canvas">
        <Dot color={role.color} size={10} live={live} />
      </span>
      <header className="mb-1.5 flex h-7 items-center gap-2.5">
        <span className="font-semibold">{checkin ? role.name : m.role_name ?? role.name}</span>
        <span className="truncate text-[13px] text-dim">{modelName(providers, m.model)}</span>
        {!live && !checkin && <span className="ml-auto flex shrink-0 items-center gap-1 text-[12.5px] text-dim opacity-0 transition-opacity focus-within:opacity-100 group-hover/msg:opacity-100">
          {!!m.usage.tokens && <span>{usage(m.usage.tokens, m.usage.cost)}</span>}
          {m.content && <CopyButton text={m.content} />}
        </span>}
      </header>
      <div className="space-y-2.5">
        {m.parts.map((p, i) => {
          if (p.type === "text") return verdictless(p.text) ? <Prose key={i} text={verdictless(p.text)} /> : null;
          if (p.type === "reasoning") return p.text.trim() ? <Reasoning key={i} text={p.text} live={live && p === last} /> : null;
          if (p.type === "tool") return <ToolRow key={p.id} part={p} />;
          if (p.type === "notice") return <div key={i} className="rounded-lg bg-warn/10 px-3 py-2 text-[13.5px] text-warn">{p.text}</div>;
          return null;
        })}
        {live && (!last || (last.type === "tool" && last.state !== "running" && last.state !== "waiting")) && (
          <div role="status" aria-label="Working" className="h-[3px] w-28 overflow-hidden rounded-full bg-lift"><div className="h-full w-1/3 rounded-full bg-role" style={{ animation: "travel 1.3s linear infinite" }} /></div>
        )}
        {(made ?? [...files.values()]).map((f) => <FileCard key={f.path} file={f} />)}
        {children}
        {m.status === "error" && <div className="flex gap-2 rounded-lg bg-bad/10 px-3 py-2 text-[13.5px] text-bad"><CircleAlert size={16} className="mt-0.5 shrink-0" /><Trouble text={app?.runs.find((r) => r.id === m.run_id)?.error ?? "This reply failed."} /></div>}
        {m.status === "replaced" && <div className="text-[13px] text-dim">Handed over to another AI</div>}
        {(m.status === "stopped" || m.status === "interrupted") && <div className="flex items-center gap-1.5 text-[13px] text-dim"><X size={14} />{m.status === "stopped" ? "Stopped" : "Cut off when the app closed"}</div>}
      </div>
    </article>
  );
});
