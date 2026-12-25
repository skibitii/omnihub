/** The AIs the Android app can talk to by itself. Same behaviour as backend/omnihub/providers. */
import Anthropic from "@anthropic-ai/sdk";
import OpenAI from "openai";
import type { Provider, Settings } from "../types";
import * as chatgpt from "./chatgpt";
import { nativeFetch, quick } from "./native";

export type Piece =
  | { type: "text"; text: string } | { type: "image"; media_type: string; data: string }
  | { type: "call"; id: string; name: string; args: Record<string, unknown> }
  | { type: "result"; id: string; error: boolean; text: string; image?: string };
export interface Msg { role: "user" | "assistant"; parts: Piece[]; raw?: { ref: string; value: unknown } }
export interface Tool { name: string; description: string; schema: Record<string, unknown> }
export interface Ask {
  ref: string; system: string; messages: Msg[]; tools: Tool[]; effort?: string; max?: number; signal: AbortSignal;
  text?: (t: string) => void; think?: (t: string) => void;
}
export interface Reply { text: string; calls: { id: string; name: string; args: Record<string, unknown> }[]; stop: "end" | "tools" | "length" | "refusal"; tokens: number; raw: unknown; model: string }

/** A failure worth telling the person about. Another AI may still be able to do the job. */
export class AIError extends Error {
  /** gone: this account cannot use the model at all. rest: seconds until it makes sense to try it again. whole: no other model of this account can do it either. */
  constructor(text: string, public gone = false, public rest = 0, public whole = false) { super(text); }
}
const GONE = /no longer (available|supported)|not found|not supported|does not exist|deprecated|retired|shut down|decommissioned|no endpoints/i;
/** Pictures of the screen are JPEG, tests of apps are PNG. */
const picture = (data: string) => (data.startsWith("/9j/") ? "image/jpeg" as const : "image/png" as const);
/** Highest version first, finished models before previews. */
const newest = (a: string, b: string) => {
  const v = (s: string) => (/\d+(\.\d+)*/.exec(s)?.[0] ?? "0").split(".").map(Number), x = v(a), y = v(b);
  for (let i = 0; i < 3; i++) if ((x[i] ?? 0) !== (y[i] ?? 0)) return (y[i] ?? 0) - (x[i] ?? 0);
  const p = (s: string) => Number(/preview|exp|beta/.test(s));
  return p(a) - p(b) || a.localeCompare(b);
};

/** OpenRouter lets people sign in with the browser, so nobody has to copy a key. */
export const OPENROUTER = (import.meta.env.VITE_OPENROUTER as string | undefined) ?? "https://openrouter.ai";
const MAKERS = /^(anthropic|openai|google)\//;
const BASE: Record<string, string> = { openrouter: `${OPENROUTER}/api/v1`, openai: "https://api.openai.com/v1", gemini: "https://generativelanguage.googleapis.com/v1beta/openai/" };
const NAMES: Record<string, string> = { chatgpt: "ChatGPT", openrouter: "OpenRouter", anthropic: "Claude (Anthropic API)", openai: "OpenAI API", gemini: "Gemini (Google AI)" };
const CHAT = /^(gpt-|o\d|chatgpt)/;
const NOT_CHAT = /audio|realtime|image|tts|transcribe|embed|moderation|search|instruct|live|codex-mini-latest/;
const FALLBACK = /^claude-(fable-5|opus-5|sonnet-5-[56])/;
const LEGACY = /^claude-(haiku-4-5|opus-4-5|sonnet-4-5|3)/;

const secret = (id: string) => quick<string>("secret", { name: id });
const claude = (key = secret("anthropic")) => new Anthropic({ apiKey: key, fetch: nativeFetch, dangerouslyAllowBrowser: true, maxRetries: 2 });
const compatible = (id: string, base: string) => new OpenAI({ apiKey: secret(id) || "none", baseURL: base, fetch: nativeFetch, dangerouslyAllowBrowser: true, maxRetries: 2 });
export const split = (ref: string): [string, string] => [ref.slice(0, ref.indexOf("/")), ref.slice(ref.indexOf("/") + 1)];

function explain(e: unknown, who: string): Error {
  if (e instanceof DOMException && e.name === "AbortError") return e;
  if (e instanceof Anthropic.APIUserAbortError || e instanceof OpenAI.APIUserAbortError) return new DOMException("Stopped", "AbortError");
  const status = (e as { status?: number }).status;
  const text = (e as Error).message ?? String(e);
  if (status === 401 || status === 403 || /api key not valid/i.test(text)) return new AIError(who === "OpenRouter" ? "OpenRouter ended the sign-in. Sign in again in Settings." : `${who} rejected the API key. Check it in Settings.`);
  if (status === 402) return new AIError(`${who}: the account is out of credit.`, false, 600);
  if (status === 404 || status === 410 || (status === 400 && /model/i.test(text) && GONE.test(text))) return new AIError(`${who} no longer offers it to this account.`, true);
  if (status === 429 && /limit: 0\b/.test(text)) return new AIError("this account has no quota for it.", false, 86400);
  if (status === 429) return new AIError(/insufficient_quota|credit/i.test(text) ? `${who}: the account is out of credit.` : `${who}: rate limit reached.`, false, 600);
  if (status === undefined) return new AIError(`Could not reach ${who}. Check the connection.`);
  return new AIError(`${who} error ${status}: ${text.slice(0, 300)}`);
}

export async function describe(s: Settings): Promise<Provider[]> {
  const entries = [...Object.keys(NAMES).map((id) => ({ id, name: NAMES[id], base: BASE[id], custom: false })), ...s.endpoints.map((e) => ({ id: e.id, name: e.name, base: e.base_url, custom: true }))];
  return Promise.all(entries.map(async (e): Promise<Provider> => {
    const local = e.custom && /^https?:\/\/(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|[^/.]+(:|\/|$)|[^/]+\.local)/.test(e.base);
    const p: Provider = { id: e.id, name: e.name, kind: local ? "local" : "cloud", ready: false, detail: e.id === "openrouter" || e.id === "chatgpt" ? "Not signed in" : "No key yet", needs: "", models: [], keyed: true, custom: e.custom, allowed: local || !s.general.local_only, own_loop: false, computer: true };
    const row = (id: string, name = id) => ({ ref: `${e.id}/${id}`, name, vision: !e.custom, local });
    if (e.id === "chatgpt") return chatgpt.describe(p);
    if (!e.custom && !secret(e.id)) return p;
    try {
      if (e.id === "anthropic") { for await (const m of claude().models.list()) p.models.push(row(m.id, m.display_name)); }
      else if (e.id === "openrouter") {
        type Row = { id: string; name?: string; created?: number; supported_parameters?: string[]; architecture?: { input_modalities?: string[]; output_modalities?: string[] } };
        const c = compatible(e.id, e.base), me = (await c.get("/key")) as { data?: { is_free_tier?: boolean } }, free = !!me.data?.is_free_tier, list: Row[] = [];
        for await (const m of c.models.list()) list.push(m as Row);
        p.models = list.filter((m) => m.supported_parameters?.includes("tools") && (m.architecture?.output_modalities ?? ["text"]).includes("text")).sort((a, b) => (b.created ?? 0) - (a.created ?? 0))
          .map((m) => ({ ...row(m.id, m.name ?? m.id), vision: !!m.architecture?.input_modalities?.includes("image"), auto: free ? m.id.endsWith(":free") : MAKERS.test(m.id) && !m.id.includes(":") }));
      } else {
        const list: { id: string; created?: number }[] = [];
        for await (const m of compatible(e.id, e.base).models.list()) list.push({ id: m.id.replace(/^models\//, ""), created: m.created });
        list.sort((a, b) => (e.id === "gemini" ? 0 : (b.created ?? 0) - (a.created ?? 0)) || newest(a.id, b.id));
        p.models = list.filter((m) => e.custom || (!NOT_CHAT.test(m.id) && !/embedding/.test(m.id) && (e.id === "gemini" ? m.id.startsWith("gemini") : CHAT.test(m.id)))).map((m) => row(m.id));
      }
      return { ...p, ready: true, detail: e.custom ? "Connected" : e.id === "openrouter" ? "Signed in" : "Key saved" };
    } catch (x) { return { ...p, detail: explain(x, e.name).message }; }
  }));
}

export async function ask(q: Ask, s: Settings): Promise<Reply> {
  const [id, model] = split(q.ref);
  const own = s.endpoints.find((e) => e.id === id);
  const who = own?.name ?? NAMES[id];
  if (!who) throw new AIError("This AI was removed.");
  if (id === "chatgpt") return chatgpt.ask(q, model);
  try { return id === "anthropic" ? await askClaude(q, model) : await askCompatible(q, model, compatible(id, own?.base_url ?? BASE[id])); } catch (e) { throw e instanceof AIError ? e : explain(e, who); }
}

async function askClaude(q: Ask, model: string): Promise<Reply> {
  type Block = Anthropic.Beta.BetaContentBlockParam;
  const block = (p: Piece): Block => {
    if (p.type === "text") return { type: "text", text: p.text || "(empty)" };
    if (p.type === "image") return { type: "image", source: { type: "base64", media_type: p.media_type as "image/png", data: p.data } };
    if (p.type === "call") return { type: "tool_use", id: p.id, name: p.name, input: p.args };
    return { type: "tool_result", tool_use_id: p.id, is_error: p.error, content: [{ type: "text", text: p.text || "(no output)" }, ...(p.image ? [{ type: "image" as const, source: { type: "base64" as const, media_type: picture(p.image), data: p.image } }] : [])] };
  };
  const legacy = LEGACY.test(model);
  const params = {
    model, max_tokens: Math.min(q.max ?? 64000, 64000), cache_control: { type: "ephemeral" as const }, system: q.system,
    messages: q.messages.map((m) => ({ role: m.role, content: m.raw?.ref === q.ref ? (m.raw.value as Block[]) : m.parts.map(block) })),
    ...(q.tools.length ? { tools: q.tools.map((t) => ({ name: t.name, description: t.description, input_schema: t.schema as Anthropic.Beta.BetaTool.InputSchema, eager_input_streaming: true })) } : {}),
    ...(legacy ? {} : { thinking: { type: "adaptive" as const, display: "summarized" as const }, ...(q.effort ? { output_config: { effort: q.effort as "low" } } : {}) }),
    // If a safety check declines, another Claude model finishes the reply.
    ...(FALLBACK.test(model) ? { betas: ["server-side-fallback-2026-07-01"], fallbacks: "default" as const } : {}),
  };
  const stream = claude().beta.messages.stream(params, { signal: q.signal });
  for await (const ev of stream) {
    if (ev.type === "content_block_delta" && ev.delta.type === "text_delta") q.text?.(ev.delta.text);
    if (ev.type === "content_block_delta" && ev.delta.type === "thinking_delta") q.think?.(ev.delta.thinking);
  }
  const m = await stream.finalMessage();
  if ((m.stop_reason as string) === "schema_enforcement_failed") throw new AIError("Claude's output did not match the tool format.");
  const stop = m.stop_reason === "tool_use" ? "tools" : m.stop_reason === "refusal" ? "refusal" : m.stop_reason === "max_tokens" || m.stop_reason === "model_context_window_exceeded" ? "length" : "end";
  return {
    text: m.content.flatMap((b) => (b.type === "text" ? [b.text] : [])).join(""), stop, model: m.model,
    calls: stop === "tools" ? m.content.flatMap((b) => (b.type === "tool_use" ? [{ id: b.id, name: b.name, args: b.input as Record<string, unknown> }] : [])) : [],
    tokens: m.usage.input_tokens + m.usage.output_tokens + (m.usage.cache_creation_input_tokens ?? 0), raw: m.content,
  };
}

async function askCompatible(q: Ask, model: string, client: OpenAI): Promise<Reply> {
  type Param = OpenAI.Chat.Completions.ChatCompletionMessageParam;
  const messages: Param[] = [{ role: "system", content: q.system }];
  for (const m of q.messages) {
    if (m.role === "assistant") {
      const calls = m.parts.flatMap((p) => (p.type === "call" ? [{ id: p.id, type: "function" as const, function: { name: p.name, arguments: JSON.stringify(p.args) } }] : []));
      const text = m.parts.flatMap((p) => (p.type === "text" ? [p.text] : [])).join("\n");
      messages.push(m.raw?.ref === q.ref ? (m.raw.value as Param) : { role: "assistant", content: text || null, ...(calls.length ? { tool_calls: calls } : {}) });
      continue;
    }
    for (const p of m.parts) if (p.type === "result") messages.push({ role: "tool", tool_call_id: p.id, content: p.text || "(no output)" });
    const rest = m.parts.flatMap((p): OpenAI.Chat.Completions.ChatCompletionContentPart[] => p.type === "text" ? [{ type: "text", text: p.text }]
      : p.type === "image" ? [{ type: "image_url", image_url: { url: `data:${p.media_type};base64,${p.data}` } }]
      : p.type === "result" && p.image ? [{ type: "text", text: "The picture that belongs to the last tool result:" }, { type: "image_url", image_url: { url: `data:${picture(p.image)};base64,${p.image}` } }] : []);
    if (rest.length) messages.push({ role: "user", content: rest });
  }
  const stream = await client.chat.completions.create({
    model, messages, stream: true, stream_options: { include_usage: true },
    ...(q.tools.length ? { tools: q.tools.map((t) => ({ type: "function" as const, function: { name: t.name, description: t.description, parameters: t.schema } })) } : {}),
  }, { signal: q.signal });
  let text = "", stop = "", tokens = 0;
  type Thought = { type?: string; index?: number | null } & Record<string, unknown>;
  const thoughts: Thought[] = [];
  // Unknown fields are kept: Gemini needs its thought signatures back.
  const calls: ({ id: string; type: "function"; function: { name: string; arguments: string } } & Record<string, unknown>)[] = [];
  for await (const ev of stream) {
    if (ev.usage) tokens = ev.usage.total_tokens;
    const c = ev.choices?.[0];
    if (!c) continue;
    if (c.finish_reason) stop = c.finish_reason;
    const d = c.delta as typeof c.delta & { reasoning_content?: string; reasoning?: string; reasoning_details?: Thought[] };
    const think = d?.reasoning_content ?? d?.reasoning;
    if (think) q.think?.(think);
    for (const t of d?.reasoning_details ?? []) {
      const same = t.index == null ? undefined : thoughts.find((x) => x.type === t.type && x.index === t.index);
      if (!same) { thoughts.push({ ...t }); continue; }
      for (const [k, v] of Object.entries(t)) if (v != null) same[k] = ["text", "summary", "data"].includes(k) ? `${same[k] ?? ""}${v}` : v;
    }
    if (d?.content) { text += d.content; q.text?.(d.content); }
    for (const t of d?.tool_calls ?? []) {
      const { index, id, type: _t, function: f, ...extra } = t;
      const at = index ?? calls.length;
      const x = (calls[at] ??= { id: id || `call_${Date.now()}_${at}`, type: "function", function: { name: "", arguments: "" } });
      Object.assign(x, extra);
      if (f?.name) x.function.name += f.name;
      if (f?.arguments) x.function.arguments += f.arguments;
    }
  }
  const list = calls.filter(Boolean);
  return {
    text, tokens, model, stop: stop === "length" ? "length" : list.length ? "tools" : stop === "content_filter" ? "refusal" : "end",
    calls: stop === "length" ? [] : list.map((c) => ({ id: c.id, name: c.function.name, args: parse(c.function.arguments) })),
    raw: { role: "assistant", content: text || null, ...(thoughts.length ? { reasoning_details: thoughts } : {}), ...(list.length ? { tool_calls: list } : {}) },
  };
}
function parse(raw: string): Record<string, unknown> { try { const v: unknown = JSON.parse(raw || "{}"); if (v && typeof v === "object" && !Array.isArray(v)) return v as Record<string, unknown>; } catch { /* below */ } return { __invalid: raw }; }
