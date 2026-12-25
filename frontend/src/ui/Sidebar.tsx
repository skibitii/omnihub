import { Archive, Brain, ChevronRight, Download, File as FileIcon, Folder, FolderOpen, FolderPlus, MessageSquare, MousePointerClick, PanelLeftClose, Pin, PinOff, Plus,
  Search, Settings as Cog, Trash2, Users, type LucideIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { attempt, call, HERE, openThread } from "../api";
import { activeRun, OMNI, roleOf, useStore, type Section } from "../store";
import type { Thread, Workspace } from "../types";
import { cx, Dot, Mark, roleStyle } from "./kit";
import { UpdateRow } from "./UpdateCard";

const TABS = ([
  { id: "chats", label: "Chats", icon: MessageSquare }, { id: "rooms", label: "Team rooms", icon: Users },
  { id: "workspaces", label: "Workspaces", icon: Folder }, { id: "memory", label: "Memory", icon: Brain }, { id: "files", label: "Files", icon: FileIcon },
] as { id: Section; label: string; icon: LucideIcon }[]).filter((t) => !HERE || t.id !== "workspaces");

function day(ts: number): string {
  const d = new Date(ts * 1000), now = new Date();
  const days = Math.floor((new Date(now.toDateString()).getTime() - new Date(d.toDateString()).getTime()) / 864e5);
  return days <= 0 ? "Today" : days === 1 ? "Yesterday" : days < 7 ? "This week" : days < 31 ? "This month" : "Older";
}

function Threads({ kind, q }: { kind: Thread["kind"] | "agent"; q: string }) {
  const { app, threadId } = useStore();
  const list = (app?.threads ?? []).filter((t) => (t.config.mode === "overlay" ? "agent" : t.kind) === kind && t.title.toLowerCase().includes(q.toLowerCase()));
  if (!list.length) return <Empty text={q ? "Nothing matches." : kind === "agent" ? "What you ask Omni Agent to do will show up here." : kind === "chat" ? "Your chats will show up here." : "Switch to Team mode and send a request to open a room."} />;
  return <>{list.map((t, i) => {
    const run = activeRun(app, t.id);
    const head = day(t.updated);
    return (
      <div key={t.id}>
        {(i === 0 || head !== day(list[i - 1].updated)) && <div className="px-2.5 pb-1 pt-3.5 text-xs text-dim">{head}</div>}
        <div className={cx("group relative flex items-center rounded-lg", t.id === threadId ? "bg-lift" : "hover:bg-raised")}>
          <button className="flex min-w-0 flex-1 items-center gap-2.5 px-2.5 py-2 text-left" onClick={() => attempt(openThread(t.id))}>
            {run ? <Dot live={run.status === "running"} color={run.status === "running" ? roleOf(app, t.config.role).color : "var(--color-warn)"} /> : null}
            <span className={cx("truncate", t.id === threadId ? "text-ink" : "text-soft")}>{t.title}</span>
          </button>
          <button className="icon-btn mr-1 hidden size-7 group-focus-within:grid group-hover:grid" aria-label={`Archive ${t.title}`} title="Archive"
            onClick={() => attempt(call("PATCH", `/threads/${t.id}`, { archived: true }))}><Archive size={14} /></button>
        </div>
      </div>
    );
  })}</>;
}

const Empty = ({ text }: { text: string }) => <p className="px-2.5 py-4 text-[13px] leading-relaxed text-dim">{text}</p>;

function Workspaces() {
  const spaces = useStore((s) => s.app?.workspaces) ?? [];
  const [path, setPath] = useState("");
  const add = async (p: string | null) => { if (p && (await attempt(call("POST", "/workspaces", { path: p }), "Workspace added"))) setPath(""); };
  return (
    <div className="space-y-1 pt-2">
      {spaces.map((w) => (
        <div key={w.id} className="group flex items-center rounded-lg pr-1 hover:bg-raised">
          <button className="min-w-0 flex-1 px-2.5 py-2 text-left" onClick={() => window.omni?.reveal(w.path)}>
            <div className="truncate text-soft">{w.name}</div><div className="truncate text-xs text-dim">{w.path}</div>
          </button>
          <button className="icon-btn hidden size-7 group-hover:grid" aria-label={`Remove ${w.name} from the list`} title="Remove from list. The folder stays."
            onClick={() => attempt(call("DELETE", `/workspaces/${w.id}`))}><Trash2 size={14} /></button>
        </div>
      ))}
      {window.omni ? <button className="btn btn-bare w-full justify-start px-2.5" onClick={async () => add(await window.omni!.pickFolder())}><FolderPlus size={16} />Add a folder</button>
        : <form onSubmit={(e) => { e.preventDefault(); void add(path); }}><input className="field" placeholder="Folder path on your PC" value={path} onChange={(e) => setPath(e.target.value)} /></form>}
    </div>
  );
}

function Memories({ q }: { q: string }) {
  const list = (useStore((s) => s.app?.memories) ?? []).filter((m) => `${m.title} ${m.content}`.toLowerCase().includes(q.toLowerCase()));
  const [text, setText] = useState("");
  return (
    <div className="space-y-1.5 pt-2">
      <form onSubmit={async (e) => { e.preventDefault(); if (text.trim() && (await attempt(call("POST", "/memories", { content: text })))) setText(""); }}>
        <input className="field" placeholder="Something every agent should know" value={text} onChange={(e) => setText(e.target.value)} />
      </form>
      {list.map((m) => (
        <div key={m.id} className="group rounded-lg px-2.5 py-2 hover:bg-raised">
          <div className="flex items-center gap-1">
            <span className={cx("min-w-0 flex-1 truncate", m.pinned ? "text-soft" : "text-dim")}>{m.title}</span>
            <button className="icon-btn hidden size-6 group-hover:grid" title={m.pinned ? "Stop sharing with agents" : "Share with agents"} aria-label={m.pinned ? "Unpin" : "Pin"}
              onClick={() => attempt(call("PATCH", `/memories/${m.id}`, { pinned: !m.pinned }))}>{m.pinned ? <PinOff size={13} /> : <Pin size={13} />}</button>
            <button className="icon-btn hidden size-6 group-hover:grid" aria-label="Delete memory" title="Delete" onClick={() => attempt(call("DELETE", `/memories/${m.id}`))}><Trash2 size={13} /></button>
          </div>
          <p className="line-clamp-3 text-[12.5px] leading-snug text-dim">{m.content}</p>
        </div>
      ))}
      {!list.length && <Empty text={q ? "Nothing matches." : "Pinned memories are given to every agent in every chat."} />}
    </div>
  );
}

interface Entry { name: string; path: string; dir: boolean; size: number }
function Tree({ ws, path, depth, open }: { ws: Workspace; path: string; depth: number; open: (e: Entry) => void }) {
  const [list, setList] = useState<Entry[] | null>(null);
  const [shown, setShown] = useState<Record<string, boolean>>({});
  useEffect(() => { void attempt(call<Entry[]>("GET", `/workspaces/${ws.id}/files?path=${encodeURIComponent(path)}`)).then((l) => setList(l ?? [])); }, [ws.id, path]);
  if (list && !list.length && !depth) return <Empty text="This workspace is empty. Files that agents create will show up here." />;
  return <>{list?.map((e) => (
    <div key={e.path}>
      <button style={{ paddingLeft: 10 + depth * 14 }} onClick={() => (e.dir ? setShown({ ...shown, [e.path]: !shown[e.path] }) : open(e))}
        className="flex w-full items-center gap-2 rounded-lg py-1.5 pr-2 text-left text-soft hover:bg-raised">
        {e.dir ? <ChevronRight size={14} className={cx("shrink-0 text-dim transition-transform", shown[e.path] && "rotate-90")} /> : <FileIcon size={14} className="shrink-0 text-dim" />}
        <span className="truncate">{e.name}</span>
      </button>
      {e.dir && shown[e.path] && <Tree ws={ws} path={e.path} depth={depth + 1} open={open} />}
    </div>
  ))}</>;
}

function Files() {
  const { app, threadId, set } = useStore();
  const [pick, setPick] = useState<string | null>(null);
  const cur = pick ?? app?.threads.find((t) => t.id === threadId)?.workspace_id ?? app?.workspaces[0]?.id;
  const ws = app?.workspaces.find((w) => w.id === cur);
  if (!ws) return <Empty text="Add a workspace folder to browse its files." />;
  return (
    <div className="pt-2">
      <div className="mb-2 flex items-center gap-1">
        <select aria-label="Workspace" className="field h-9 py-0" value={ws.id} onChange={(e) => setPick(e.target.value)}>
          {app!.workspaces.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
        </select>
        {window.omni && <button className="icon-btn" title="Open folder" aria-label="Open folder" onClick={() => window.omni!.reveal(ws.path)}><FolderOpen size={16} /></button>}
        {!HERE && <button className="icon-btn" title="Export chats, rules and artifacts" aria-label="Export" onClick={() => set({ settings: "data" })}><Download size={16} /></button>}
      </div>
      <Tree key={ws.id} ws={ws} path="" depth={0} open={async (e) => {
        const f = await attempt(call<{ content: string }>("GET", `/workspaces/${ws.id}/file?path=${encodeURIComponent(e.path)}`));
        if (f) dispatchEvent(new CustomEvent("omni:file", { detail: { name: e.path, content: f.content } }));
      }} />
    </div>
  );
}

export function Sidebar() {
  const { section, sidebar, drawer, set } = useStore();
  const [q, setQ] = useState("");
  const body = { agent: <Threads kind="agent" q={q} />, chats: <Threads kind="chat" q={q} />, rooms: <Threads kind="room" q={q} />, workspaces: <Workspaces />, memory: <Memories q={q} />, files: <Files /> }[section];
  return (
    <>
      {drawer && <button aria-label="Close menu" className="fixed inset-0 z-30 bg-black/60 md:hidden" onClick={() => set({ drawer: false })} />}
      <aside aria-label="Navigation" className={cx("z-40 flex h-full w-[272px] shrink-0 flex-col bg-side transition-[margin,transform] duration-200 ease-out-soft max-md:fixed max-md:inset-y-0 max-md:left-0",
        drawer ? "max-md:translate-x-0" : "max-md:-translate-x-full", !sidebar && "md:-ml-[272px]")}>
        <div className="drag flex h-[52px] shrink-0 items-center gap-2.5 pl-4 pr-2">
          <Mark /><span className="text-[15px] font-semibold tracking-[-.01em]">OmniHub</span>
          <button className="icon-btn ml-auto" aria-label="Hide sidebar" title="Hide sidebar" onClick={() => set({ sidebar: false, drawer: false })}><PanelLeftClose size={17} /></button>
        </div>
        <div className="space-y-2 px-3 pb-2">
          <button className="btn w-full justify-start bg-raised px-3 hover:bg-lift" onClick={() => { set({ section: section === "agent" ? "chats" : section }); void openThread(null); }}><Plus size={16} />New chat<kbd className="ml-auto font-sans text-xs text-dim max-md:hidden">Ctrl N</kbd></button>
          {<button style={roleStyle(OMNI.color)} aria-current={section === "agent"} onClick={() => { set({ section: "agent" }); setQ(""); void openThread(null); }}
            className={cx("btn w-full justify-start px-3", section === "agent" ? "bg-role text-canvas" : "bg-raised hover:bg-lift")}><MousePointerClick size={16} className={section === "agent" ? "" : "text-role"} />Omni Agent</button>}
          <nav className="flex justify-between" aria-label="Sections">
            {TABS.map((t) => (
              <button key={t.id} title={t.label} aria-label={t.label} aria-current={section === t.id} onClick={() => { set({ section: t.id }); setQ(""); }}
                className={cx("grid h-9 w-11 place-items-center rounded-lg transition-colors", section === t.id ? "bg-lift text-ink" : "text-dim hover:text-ink")}><t.icon size={17} /></button>
            ))}
          </nav>
        </div>
        <div className="flex items-center justify-between px-5 pt-2"><h2 className="font-semibold">{TABS.find((t) => t.id === section)?.label ?? "Earlier tasks"}</h2></div>
        {(section === "agent" || section === "chats" || section === "rooms" || section === "memory") && (
          <label className="mx-3 mt-2 flex h-8 items-center gap-2 rounded-lg px-2.5 text-dim focus-within:bg-raised hover:bg-raised">
            <Search size={14} /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search" className="w-full bg-transparent text-ink outline-none placeholder:text-dim" />
          </label>
        )}
        <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-3">{body}</div>
        <UpdateRow />
        <button className="m-3 mt-0 flex h-10 items-center gap-2.5 rounded-lg px-2.5 text-soft hover:bg-raised hover:text-ink" onClick={() => set({ settings: "models", drawer: false })}><Cog size={17} />Settings</button>
      </aside>
    </>
  );
}
