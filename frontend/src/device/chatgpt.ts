/** ChatGPT with the person's own plan, for the Android app. Same behaviour as backend/omnihub/providers/chatgpt.py.
 *  This is OpenAI's "Sign in with ChatGPT" for open-source apps: https://developers.openai.com/siwc/token-sharing-open-source
 *  An app that is sold needs a client of its own from OpenAI: set CLIENT to it. */
import OpenAI from "openai";
import type { Provider } from "../types";
import { AIError, type Ask, type Piece, type Reply } from "./models";
import { nativeFetch, quick, slow } from "./native";

const AUTH = (import.meta.env.VITE_OPENAI_AUTH as string | undefined) ?? "https://auth.openai.com";
const API = (import.meta.env.VITE_OPENAI_API as string | undefined) ?? "https://api.openai.com/v1";
const RESOURCE = "https://api.openai.com/v1";
const CLIENT = "dynamic_agent_client"; // OpenAI hands out a client of its own for each person who signs in
const PLAN = "chatgpt.tokens.use.direct";
const SCOPES = `openid profile email offline_access resource.invoke ${PLAN}`;
const BACK = "/auth/callback"; // OpenAI only lets the port change between two sign-ins
const GROUP = "omnihub"; // OpenAI wants tools in a named group when a plan pays for the request
const ENDED = ["invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired", "refresh_token_invalidated", "refresh_token_reused"];
const AGAIN = "ChatGPT ended the sign-in. Sign in again in Settings, under Models.";
const FORGED = "The sign-in could not be verified, so nothing was connected. Try it again.";
const LIMIT = "Your ChatGPT plan has reached its usage limit, or the one you set for OmniHub. Manage it at https://chatgpt.com/settings/usage.";

interface Tokens { client: string; access: string; refresh: string; id: string; until: number; scopes: string[] }
interface Saved { host?: string; last?: string; accounts?: Record<string, { sub: string; email: string }>; tokens?: Tokens }
type Got = { access_token: string; refresh_token?: string; id_token?: string; expires_in?: number; scope?: string };

const load = (): Saved => { try { return JSON.parse(quick<string>("secret", { name: "chatgpt" }) || "{}") as Saved; } catch { return {}; } };
/** Accounts that were used before are remembered without their tokens, as OpenAI asks for. */
const keep = (change: Partial<Saved>) => { quick("setSecret", { name: "chatgpt", value: JSON.stringify({ ...load(), ...change }) }); };
const b64 = (a: Uint8Array) => btoa(String.fromCharCode(...a)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const random = (n: number) => b64(crypto.getRandomValues(new Uint8Array(n)));
const open = <T,>(part: string) => JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(part.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0)))) as T;
const seconds = () => Date.now() / 1000;

class Ended extends AIError {}
async function trade(form: Record<string, string>): Promise<Got> {
  let r: Response, got: Partial<Got> & { error?: string | { code?: string } };
  try {
    r = await nativeFetch(`${AUTH}/api/accounts/oauth/token`, { method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" }, body: new URLSearchParams(form).toString() });
    got = (await r.json()) as typeof got;
  } catch { throw new AIError("ChatGPT's sign-in could not be reached. Check the connection."); }
  if (r.ok && got.access_token) return got as Got;
  if (r.status >= 500) throw new AIError("ChatGPT's sign-in has a problem right now. Try again in a minute.");
  const code = typeof got.error === "object" ? got.error?.code : got.error;
  throw ENDED.includes(code ?? "") ? new Ended(AGAIN, false, 0, true) : new AIError(AGAIN, false, 0, true);
}

/** Makes sure that the answer is OpenAI's, and meant for this sign-in. */
async function check(token: string, client: string, nonce: string): Promise<{ sub: string; email?: string }> {
  try {
    const [head, body, sig] = token.split(".");
    const h = open<{ alg: string; kid: string }>(head), who = open<{ iss: string; aud: string | string[]; sub: string; email?: string; nonce?: string; exp: number }>(body);
    const { keys } = (await (await nativeFetch(`${AUTH}/.well-known/jwks.json`)).json()) as { keys: { kid: string; kty: string; n: string; e: string }[] };
    const k = keys.find((x) => x.kid === h.kid && x.kty === "RSA");
    const right = h.alg === "RS256" && k && quick<boolean>("signed", { n: k.n, e: k.e, text: `${head}.${body}`, sig });
    if (right && who.iss === AUTH && [who.aud].flat().includes(client) && who.exp > seconds() - 120 && who.nonce === nonce && who.sub) return who;
  } catch { /* below */ }
  throw new AIError(FORGED);
}
const tokens = (client: string, got: Got, old?: Tokens): Tokens => ({
  client, access: got.access_token, refresh: got.refresh_token || old?.refresh || "", id: got.id_token || old?.id || "",
  until: seconds() + (got.expires_in || 3600), scopes: got.scope ? got.scope.split(" ") : old?.scopes ?? [],
});

/** Opens ChatGPT in the browser. `other`: not the account that was used last. The promise ends when the person is back. */
export function begin(other: boolean): Promise<string> {
  const s = load(), accounts = s.accounts ?? {};
  const host = s.host ?? `urn:uuid:${crypto.randomUUID?.() ?? uuid()}`;
  if (!s.host) keep({ host });
  const before = other ? "" : s.tokens?.client || s.last || "", known = before in accounts ? before : "";
  const nonce = random(24), verifier = random(48);
  const { port, ticket } = quick<{ port: number; ticket: string }>("signin", { path: BACK });
  const redirect = `http://127.0.0.1:${port}${BACK}`;
  const q = new URLSearchParams({ client_id: known || CLIENT, ext_agent_host_id: host, response_type: "code", redirect_uri: redirect, scope: SCOPES, resource: RESOURCE, state: ticket, nonce, code_challenge_method: "S256", code_challenge: quick<string>("sha256", { text: verifier }) });
  if (!known) q.set("agent_name_hint", "OmniHub");
  if (known && s.tokens?.client === known && s.tokens.id) q.set("id_token_hint", s.tokens.id);
  if (known && accounts[known].email) q.set("login_hint", accounts[known].email);
  const done = (async () => {
    const back = new URLSearchParams(await slow<string>("signedIn", {}));
    const client = known || back.get("client_id") || "", code = back.get("code");
    if (back.get("state") !== ticket || (back.get("iss") ?? AUTH).replace(/\/$/, "") !== AUTH) throw new AIError(FORGED);
    if (!code || !client || client === CLIENT || (back.get("client_id") ?? client) !== client) throw new AIError("ChatGPT did not finish the sign-in. Start it again in OmniHub.");
    const got = await trade({ grant_type: "authorization_code", client_id: client, code, code_verifier: verifier, redirect_uri: redirect, resource: RESOURCE });
    const who = await check(got.id_token ?? "", client, nonce), all = load().accounts ?? {};
    if (all[client] && all[client].sub !== who.sub) throw new AIError("That was a different ChatGPT account. Choose \"Use another account\" to connect it.");
    const t = tokens(client, got);
    keep({ accounts: { ...all, [client]: { sub: who.sub, email: who.email ?? "" } }, last: client, tokens: t });
    return t.scopes.includes(PLAN) ? "You are signed in with ChatGPT." : "You are signed in with ChatGPT, but OmniHub may not use your plan. Sign in again and allow it, or connect another AI.";
  })();
  quick("browse", { url: `${AUTH}/api/accounts/authorize?${q}` });
  return done;
}
/** Only pages on a secure address have crypto.randomUUID. */
function uuid(): string {
  const a = crypto.getRandomValues(new Uint8Array(16));
  a[6] = (a[6] & 15) | 64; a[8] = (a[8] & 63) | 128;
  const h = [...a].map((x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

let renewing: Promise<string> | null = null; // each refresh key works once, so two requests must not renew at the same time
async function key(refused = ""): Promise<string> {
  if (renewing) return renewing;
  const t = load().tokens;
  if (!t?.access) throw new AIError("Sign in with ChatGPT first. It is in Settings, under Models.", false, 0, true);
  if (t.until > seconds() + 120 && t.access !== refused) return t.access;
  renewing = (async () => {
    try {
      const next = tokens(t.client, await trade({ grant_type: "refresh_token", client_id: t.client, refresh_token: t.refresh, resource: RESOURCE }), t);
      keep({ tokens: next });
      return next.access;
    } catch (e) { if (e instanceof Ended) keep({ tokens: undefined }); throw e; } finally { renewing = null; }
  })();
  return renewing;
}

/** Ends the session here and at OpenAI. False when OpenAI could not be told. */
export async function signOut(): Promise<boolean> {
  await renewing?.catch(() => undefined);
  const t = load().tokens;
  keep({ tokens: undefined });
  if (!t?.refresh) return true;
  for (const wait of [0, 1000, 3000]) {
    await new Promise((ok) => setTimeout(ok, wait));
    try {
      const r = await nativeFetch(`${AUTH}/api/accounts/oauth/revoke`, { method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" }, body: new URLSearchParams({ token: t.refresh, token_type_hint: "refresh_token", client_id: t.client }).toString() });
      if (r.status < 500) return r.ok;
    } catch { /* once more */ }
  }
  return false;
}

function explain(code = "", status?: number, text = "", param?: string | null): AIError {
  if (code === "subscription_sharing_usage_limit_exceeded") return new AIError(LIMIT, false, 900, true);
  if (code === "subscription_sharing_user_not_eligible") return new AIError("This ChatGPT account cannot use its plan in other apps. A work account may need its admin to allow it.", false, 3600, true);
  if (code === "subscription_sharing_usage_unavailable" || code === "subscription_sharing_user_unavailable") return new AIError("ChatGPT could not check your plan just now. Try again in a minute.", false, 60, true);
  if (code === "subscription_sharing_unsupported_capability" && param === "model") return new AIError("ChatGPT does not offer it to this account.", true);
  if (status === 401 || code === "subscription_sharing_invalid_user") return new AIError(AGAIN, false, 0, true);
  if (status === 403) return new AIError(`OpenAI did not allow this ChatGPT account to be used here. ${text.slice(0, 200)}`.trim(), false, 3600, true);
  if (status === 404) return new AIError("ChatGPT does not offer it to this account.", true);
  if (status === 429) return new AIError("ChatGPT: rate limit reached.", false, 600);
  return new AIError(`ChatGPT: ${text.slice(0, 300) || "the request failed"}`);
}

export async function describe(p: Provider): Promise<Provider> {
  const s = load(), email = s.accounts?.[s.tokens?.client ?? ""]?.email;
  if (!s.tokens?.access) return p;
  if (!s.tokens.scopes.includes(PLAN)) return { ...p, detail: "Signed in, but OmniHub may not use the plan yet" };
  try {
    const get = async (k: string) => nativeFetch(`${API}/models`, { headers: { Authorization: `Bearer ${k}` } });
    let k = await key(), r = await get(k);
    if (r.status === 401) { k = await key(k); r = await get(k); }
    const b = (await r.json()) as { models?: { slug: string; display_name?: string; visibility?: string; input_modalities?: string[] }[]; error?: { code?: string; message?: string }; detail?: string };
    if (!r.ok) throw explain(b.error?.code, r.status, b.error?.message ?? String(b.detail ?? ""));
    const models = (b.models ?? []).filter((m) => m.visibility === "list").map((m) => ({ ref: `chatgpt/${m.slug}`, name: m.display_name || m.slug, vision: (m.input_modalities ?? ["image"]).includes("image"), local: false }));
    return { ...p, models, ready: true, detail: email ? `Signed in as ${email}` : "Signed in" };
  } catch (e) { return { ...p, detail: !load().tokens ? "Not signed in" : e instanceof AIError ? e.message : "Could not reach ChatGPT. Check the connection." }; }
}

export async function ask(q: Ask, model: string): Promise<Reply> {
  type Item = OpenAI.Responses.ResponseInputItem;
  const shot = (data: string, type: string) => ({ type: "input_image" as const, detail: "high" as const, image_url: `data:${type};base64,${data}` });
  const input: Item[] = [];
  for (const m of q.messages) {
    if (m.raw?.ref === q.ref) { input.push(...(m.raw.value as Item[])); continue; }
    const content: unknown[] = [];
    for (const p of m.parts as Piece[]) {
      if (p.type === "text") content.push({ type: m.role === "assistant" ? "output_text" : "input_text", text: p.text });
      else if (p.type === "image") content.push(shot(p.data, p.media_type));
      else if (p.type === "call") input.push({ type: "function_call", call_id: p.id, name: p.name, arguments: JSON.stringify(p.args), namespace: GROUP });
      else input.push({ type: "function_call_output", call_id: p.id, output: [{ type: "input_text", text: p.text || "(no output)" }, ...(p.image ? [shot(p.image, p.image.startsWith("/9j/") ? "image/jpeg" : "image/png")] : [])] });
    }
    if (content.length) input.push({ role: m.role, content } as Item);
  }
  const body: OpenAI.Responses.ResponseCreateParamsStreaming = {
    model, input, instructions: q.system, store: false, stream: true, include: ["reasoning.encrypted_content"],
    reasoning: { summary: "auto", ...(q.effort ? { effort: (q.effort === "max" ? "xhigh" : q.effort) as "low" } : {}) },
    ...(q.tools.length ? { tools: [{ type: "namespace" as const, name: GROUP, description: "What you can do in OmniHub, the app you work in.", tools: q.tools.map((t) => ({ type: "function" as const, name: t.name, description: t.description, parameters: t.schema, strict: false })) }] } : {}),
  };
  const send = (k: string) => new OpenAI({ apiKey: k, baseURL: API, fetch: nativeFetch, dangerouslyAllowBrowser: true, maxRetries: 0 }).responses.create(body, { signal: q.signal });
  try {
    const k = await key();
    const stream = await send(k).catch(async (e: unknown) => { if ((e as { status?: number }).status === 401) return send(await key(k)); throw e; });
    let end: OpenAI.Responses.Response | null = null;
    for await (const ev of stream) {
      if (ev.type === "response.output_text.delta") q.text?.(ev.delta);
      else if (ev.type === "response.reasoning_summary_text.delta") q.think?.(ev.delta);
      else if (ev.type === "response.completed" || ev.type === "response.incomplete") end = ev.response;
      else if (ev.type === "response.failed") throw explain(ev.response.error?.code, undefined, ev.response.error?.message);
      else if (ev.type === "error") throw explain(ev.code ?? "", undefined, ev.message);
    }
    if (!end) throw new AIError("ChatGPT closed the connection early.");
    const done = end.status === "completed", said = end.output.flatMap((o) => (o.type === "message" ? o.content : []));
    const calls = done ? end.output.flatMap((o) => (o.type === "function_call" ? [{ id: o.call_id, name: o.name, args: parse(o.arguments) }] : [])) : [];
    return {
      text: said.map((c) => (c.type === "output_text" ? c.text : "")).join(""), calls, model: end.model, raw: end.output, tokens: end.usage?.total_tokens ?? 0,
      stop: said.some((c) => c.type === "refusal") ? "refusal" : !done ? "length" : calls.length ? "tools" : "end",
    };
  } catch (e) {
    if (e instanceof AIError || (e instanceof DOMException && e.name === "AbortError")) throw e;
    if (e instanceof OpenAI.APIUserAbortError) throw new DOMException("Stopped", "AbortError");
    if (e instanceof OpenAI.APIError && e.status) throw explain(e.code ?? "", e.status, e.message, e.param);
    throw new AIError("Could not reach ChatGPT. Check the connection.");
  }
}
function parse(raw: string): Record<string, unknown> { try { const v: unknown = JSON.parse(raw || "{}"); if (v && typeof v === "object" && !Array.isArray(v)) return v as Record<string, unknown>; } catch { /* below */ } return { __invalid: raw }; }
