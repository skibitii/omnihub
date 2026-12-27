import { Check, ExternalLink, FolderOpen, Loader2, RefreshCw, Trash2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { attempt, call, HERE, loadProviders, PHONE, signIn, USAGE, watchProviders } from "../api";
import { useStore } from "../store";
import type { Provider } from "../types";
import { Dot } from "../ui/kit";

const LINKS: Record<string, [string, string]> = {
  anthropic: ["Get a key", "https://platform.claude.com/settings/keys"], openai: ["Get a key", "https://platform.openai.com/api-keys"], gemini: ["Get a key", "https://aistudio.google.com/apikey"],
  ollama: ["Download Ollama", "https://ollama.com/download"], lmstudio: ["Download LM Studio", "https://lmstudio.ai"], "claude-code": ["How to install", "https://code.claude.com/docs/en/setup"], antigravity: ["How to install", "https://antigravity.google"],
};
const ABOUT: Record<string, string> = {
  chatgpt: "GPT models with the ChatGPT account you already have. No API key.",
  openrouter: "One sign-in for Claude, GPT, Gemini and many more. It has free models. For the rest you add credit there.",
  "claude-code": "Uses Claude Code on this PC, with your own Claude account.", antigravity: "Uses the Antigravity CLI you have installed. It cannot control the screen from here.",
  anthropic: "Claude models, billed to your Claude Console account.", openai: "GPT models, billed to your OpenAI account.", gemini: "Gemini models through Google AI Studio.",
  ollama: "Free models that run on this PC.", lmstudio: "Models you loaded in LM Studio. Turn on its local server.", llamacpp: "Runs a single .gguf file.", demo: "Scripted replies for trying OmniHub without a model.",
};

function KeyForm({ p }: { p: Provider }) {
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true);
    if (await attempt(call("PUT", `/keys/${p.id}`, { value: value.trim() }))) { setValue(""); await loadProviders(); }
    setBusy(false);
  };
  return (
    <form onSubmit={save} className="mt-3 flex gap-2">
      <input className="field" type="password" autoComplete="off" spellCheck={false} aria-label={`${p.name} API key`} placeholder={p.ready ? "Paste a new key to replace the saved one" : "Paste your API key"} value={value} onChange={(e) => setValue(e.target.value)} />
      <button className="btn btn-main" disabled={!value.trim() || busy}>{busy ? <Loader2 size={15} className="animate-spin" /> : "Save key"}</button>
    </form>
  );
}

export function ProviderCard({ p }: { p: Provider }) {
  const [open, setOpen] = useState(false);
  const link = LINKS[p.id];
  const setup = window.omni && !p.ready ? p.setup : undefined; // opens a window on the PC, so only there
  const prepare = (console: boolean) => void attempt(call("POST", "/providers/claude-code/setup", { console }), "Go on in the Claude Code window");
  const signs = p.id === "openrouter" || p.id === "chatgpt", out = p.detail === "Not signed in";
  const hasKey = p.keyed && p.detail !== "No API key" && p.detail !== "No key" && !/no (api )?key/i.test(p.detail);
  return (
    <div className="border-b border-line py-4 last:border-0">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <Dot color={p.ready ? "var(--color-good)" : "var(--color-edge)"} />
        <div className="min-w-0 flex-1 basis-56">
          <div className="flex flex-wrap items-baseline gap-x-2"><span className="font-medium">{p.name}</span><span className={`truncate text-[13px] ${p.ready ? "text-good" : "text-dim"}`}>{p.detail}</span></div>
          <div className="text-[13px] text-dim">{setup === "install" ? "Set up downloads Claude Code from Anthropic and opens Anthropic's sign-in page." : setup === "signin" ? "Sign in opens Anthropic's own sign-in page." : ABOUT[p.id] ?? "Your own OpenAI-compatible server."}{p.ready && p.models.length > 0 && ` ${p.models.length} ${p.models.length === 1 ? "model" : "models"}.`}</div>
        </div>
        <div className="flex flex-wrap items-center gap-2 max-sm:w-full max-sm:pl-5 empty:hidden">
        {setup && <button className="btn btn-bare h-8 max-sm:-ml-3" onClick={() => prepare(true)}>Use a Console account</button>}
        {setup && <button className="btn btn-main h-9 px-4" onClick={() => prepare(false)}>{setup === "install" ? "Set up" : "Sign in"}</button>}
        {!p.ready && !setup && link && <a className="btn btn-bare h-8 max-sm:-ml-3 max-sm:order-1" href={link[1]} target="_blank" rel="noreferrer">{link[0]}<ExternalLink size={13} /></a>}
        {signs && !p.ready && <button className="btn btn-main h-9 px-4" {...(p.id === "chatgpt" ? { "data-oai-siwc-button": "" } : {})} onClick={() => void signIn(p.id)}>{p.id === "chatgpt" ? "Continue with ChatGPT" : "Sign in"}</button>}
        {p.id === "chatgpt" && p.ready && <a className="btn btn-quiet h-8" href={USAGE} target="_blank" rel="noreferrer">Manage usage<ExternalLink size={13} /></a>}
        {p.id === "chatgpt" && !out && <button className="btn btn-quiet h-8" onClick={() => void signIn(p.id, true)}>Use another account</button>}
        {signs && !out && <button className="btn btn-quiet h-8" onClick={async () => { await attempt(call("DELETE", `/keys/${p.id}`), "Signed out"); void loadProviders(); }}>Sign out</button>}
        {p.keyed && !signs && <button className="btn btn-quiet h-8" aria-expanded={open} onClick={() => setOpen(!open)}>{hasKey ? "Change key" : "Add key"}</button>}
        {hasKey && !signs && open && <button className="icon-btn" aria-label={`Remove the ${p.name} key`} title="Remove key" onClick={async () => { await attempt(call("DELETE", `/keys/${p.id}`), "Key removed"); void loadProviders(); }}><Trash2 size={15} /></button>}
        {p.custom && <button className="icon-btn" aria-label={`Remove ${p.name}`} title="Remove server" onClick={async () => { await attempt(call("DELETE", `/endpoints/${p.id}`), "Server removed"); void loadProviders(); }}><Trash2 size={15} /></button>}
        </div>
      </div>
      {open && <KeyForm p={p} />}
    </div>
  );
}

const SUGGESTED = [["qwen3:8b", "5 GB, a good all-rounder"], ["gemma3:4b", "3 GB, can see images"], ["qwen2.5-coder:7b", "5 GB, for code"], ["llama3.2:3b", "2 GB, for slower PCs"]];

function LocalModels({ ollama }: { ollama?: Provider }) {
  const pull = useStore((s) => s.pull);
  const [name, setName] = useState("");
  const [gguf, setGguf] = useState("");
  const get = (model: string) => attempt(call("POST", "/ollama/pull", { model }));
  if (!ollama?.ready) return <p className="py-3 text-[13px] text-dim">Start Ollama to download models here and to load .gguf files.</p>;
  return (
    <div className="space-y-4 py-3">
      {ollama.models.length > 0 && <ul>{ollama.models.map((m) => (
        <li key={m.ref} className="flex items-center gap-3 py-1"><span className="flex-1 truncate">{m.name}</span>{!!m.size && <span className="text-[13px] text-dim">{(m.size / 1e9).toFixed(1)} GB</span>}
          <button className="icon-btn" aria-label={`Delete ${m.name}`} title="Delete from this PC" onClick={async () => { if (confirm(`Delete ${m.name} from this PC?`)) { await attempt(call("POST", "/ollama/remove", { model: m.name }), "Model deleted"); void loadProviders(); } }}><Trash2 size={15} /></button></li>
      ))}</ul>}
      {pull && !pull.done ? (
        <div role="status"><div className="mb-1.5 flex justify-between text-[13px]"><span>Getting {pull.model}</span><span className="text-dim">{pull.percent == null ? pull.status : `${Math.round(pull.percent)}%`}</span></div>
          <div className="h-1.5 overflow-hidden rounded-full bg-lift"><div className="h-full rounded-full bg-role transition-[width]" style={{ width: `${pull.percent ?? 4}%` }} /></div></div>
      ) : (
        <>
          <div className="grid gap-2 sm:grid-cols-2">{SUGGESTED.map(([m, about]) => (
            <button key={m} onClick={() => get(m)} className="rounded-xl border border-line px-3.5 py-2.5 text-left hover:border-edge hover:bg-raised"><span className="block font-medium">{m}</span><span className="text-[13px] text-dim">{about}</span></button>
          ))}</div>
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); void get(name.trim()); }}><input className="field" placeholder="Or type any model name from ollama.com" value={name} onChange={(e) => setName(e.target.value)} /><button className="btn btn-quiet" disabled={!name.trim()}>Download</button></form>
          <form className="flex gap-2" onSubmit={async (e) => { e.preventDefault(); if (await attempt(call("POST", "/ollama/gguf", { path: gguf }))) setGguf(""); }}>
            <input className="field" placeholder="Load a .gguf file from this PC" value={gguf} onChange={(e) => setGguf(e.target.value)} />
            {window.omni && <button type="button" className="btn btn-quiet px-2.5" aria-label="Choose a .gguf file" onClick={async () => setGguf((await window.omni!.pickFile("gguf")) ?? gguf)}><FolderOpen size={16} /></button>}
            <button className="btn btn-quiet" disabled={!gguf.trim()}>Load</button></form>
        </>
      )}
      {pull?.error && <p className="text-[13px] text-bad">{pull.error}</p>}
    </div>
  );
}

function AddServer() {
  const [f, setF] = useState({ name: "", base_url: "", key: "" });
  return (
    <form className="grid gap-2 py-3 sm:grid-cols-2" onSubmit={async (e) => { e.preventDefault(); if (await attempt(call("POST", "/endpoints", f), "Server added")) { setF({ name: "", base_url: "", key: "" }); void loadProviders(); } }}>
      <input className="field" required placeholder="Name" aria-label="Name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
      <input className="field" required placeholder="https://example.com/v1" aria-label="Address" value={f.base_url} onChange={(e) => setF({ ...f, base_url: e.target.value })} />
      <input className="field" type="password" autoComplete="off" placeholder="API key, if it needs one" aria-label="API key" value={f.key} onChange={(e) => setF({ ...f, key: e.target.value })} />
      <button className="btn btn-quiet justify-self-start">Add server</button>
    </form>
  );
}

const SIGN = ["chatgpt", "openrouter"];
export function ProviderList({ brief }: { brief?: boolean }) {
  const { providers, providersLoading } = useStore();
  useEffect(watchProviders, []);
  const of = (k: Provider["kind"]) => providers.filter((p) => p.kind === k && p.id !== "demo");
  const group = (title: string, list: Provider[]) => !!list.length && <section className="mb-7"><h3 className="text-[15px] font-semibold">{title}</h3>{list.map((p) => <ProviderCard key={p.id} p={p} />)}</section>;
  if (!providers.length) return <div className="flex items-center gap-2 py-8 text-dim"><Loader2 size={16} className="animate-spin" />Looking for models</div>;
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-[13px] text-dim"><span className="flex items-center gap-1.5"><Check size={14} className="shrink-0 text-good" />{HERE ? "Keys are encrypted by Android and stay on this device." : "Keys are kept in Windows Credential Manager, never in a file."}</span>
        <button className="btn btn-bare h-8 max-sm:-ml-3" disabled={providersLoading} onClick={loadProviders}><RefreshCw size={14} className={providersLoading ? "animate-spin" : ""} />Check again</button></div>
      {(HERE || !PHONE) && group("Sign in with your browser", of("cloud").filter((p) => SIGN.includes(p.id)))}
      {group("AI apps on this PC", of("cli"))}
      {group("API keys", of("cloud").filter((p) => !SIGN.includes(p.id)))}
      {group(HERE ? "On your network" : "On this PC", of("local"))}
      {!brief && <>{!HERE && <section className="mb-7"><h3 className="text-[15px] font-semibold">Download local models</h3><LocalModels ollama={providers.find((p) => p.id === "ollama")} /></section>}
        </>}
      {(HERE || !brief) && <section className="mb-7"><h3 className="text-[15px] font-semibold">Add your own server</h3><p className="mt-1 text-[13px] text-dim">Any OpenAI-compatible service works{HERE ? ", also a model running on a PC in your network" : ""}.</p><AddServer /></section>}
    </>
  );
}
