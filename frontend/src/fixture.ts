import { useStore } from "./store";
import type { AppState, Message, Provider, Run } from "./types";

const now = Date.now() / 1000;
const roles = [["architect", "Lead Architect", "#7db1ff"], ["messenger", "Messenger", "#f0c35a"], ["designer", "Designer", "#ec8fc6"], ["qa", "QA Tester", "#6fd6ac"], ["auditor", "Code Auditor", "#f39072"], ["art", "Art and Vision", "#b8a0ff"]]
  .map(([id, name, color]) => ({ id, name, color, tools: "all" as const, prompt: "" }));
const pipeline = { id: "build", name: "Design, build and review", stages: [
  { id: "draft", title: "Draft spec", agents: [{ role: "designer", output: "draft" }] }, { id: "refine", title: "Sharpen spec", agents: [{ role: "messenger", output: "refined" }] },
  { id: "finalize", title: "Finalize spec", agents: [{ role: "architect", output: "spec" }] }, { id: "build", title: "Build and test", agents: [{ role: "architect", output: "build" }] },
  { id: "review", title: "Review", agents: [{ role: "qa", output: "qa" }, { role: "designer", output: "ideas" }] }, { id: "checkin", title: "Your check-in", human: true },
  { id: "fix", title: "Fix", only_on_changes: true, agents: [{ role: "architect", output: "build" }] }, { id: "deliver", title: "Deliver", agents: [{ role: "messenger", output: "summary" }] }] };
const config = { mode: "chat" as const, role: "architect", model: "claude-code/opus", effort: "auto" as const, permission: "risky" as const, pipeline: "build", team: {} };
const msg = (m: Partial<Message>): Message => ({ id: Math.random().toString(36), thread_id: "t1", run_id: "r1", kind: "assistant", role_id: null, role_name: null, model: "claude-code/opus", content: "", parts: [], usage: {}, status: "done", created: now, ...m });

export function loadFixture(which: string) {
  const room = which === "team" || which === "build" || which === "checkin";
  const run: Run = { id: "r1", thread_id: "t1", kind: "pipeline", status: which === "checkin" ? "awaiting_human" : "running", error: null, tokens: 84200, cost: 0.62, state: { stage: which === "checkin" ? "checkin" : "build", pipeline } };
  const app: AppState = {
    version: "1.0.0", workspaces: [{ id: "w1", name: "Habit tracker", path: "C:\\Projects\\habits" }], memories: [], recovery: [], mcp: [],
    threads: [["t1", room ? "Habit tracker with streaks" : "Fix the login redirect loop", 0], ["t2", "Compare two database designs", 0], ["t3", "Name ideas for a bakery", 1], ["t4", "Weekly report script", 3]]
      .map(([id, title, d]) => ({ id: String(id), title: String(title), kind: id === "t1" && room ? "room" as const : "chat" as const, workspace_id: "w1", config: { ...config, mode: id === "t1" && room ? "pipeline" as const : "chat" as const }, updated: now - Number(d) * 86400 })),
    settings: { global_rules: {}, roles, model_rules: {}, pipelines: [pipeline], endpoints: [], prices: {}, general: { local_only: false, default_model: "claude-code/opus", onboarded: which !== "welcome", allow_lan: false, permission: "risky", file_access: "workspace" },
      limits: { max_tokens_per_run: 2e6, max_cost_per_run: 5, call_timeout_s: 900, retries: 2, max_steps: 60, shell_timeout_s: 180 },
      computer: { kill_hotkeys: ["ctrl+shift+esc", "ctrl+alt+end"], overlay_hotkey: "Control+Alt+Space", monitor: 1, max_edge: 1456, action_delay_ms: 80, overlay_fps: 4, overlay_max_edge: 1280, overlay_max_steps: 80, game_input: false, coord_space: {} },
      agent: { ready: which !== "agent-new", speed: "balanced", model: "auto", instructions: "", name: "Jarvis", sounds: [], hear: true, talk: "some", think: "auto", calm: true },
      voice: { on: false, asleep: false, language: "en", call: true, mic: "", tray: true, startup: false, know_me: true, share: true, speak: "off", speaker: "", rate: 1, character: true } },
    runs: which !== "build" && which !== "checkin" ? [] : [run],
    approvals: which === "build" ? [{ id: "a1", run_id: "r1", thread_id: "t1", role: "architect", tool: "run_command", title: "Run command", risk: "exec", args: { command: "npm install\nnpm test" } }] : [],
  };
  const p = (id: string, name: string, kind: Provider["kind"], models: string[][]): Provider => ({ id, name, kind, ready: true, detail: "Signed in", needs: "", keyed: false, custom: false, allowed: true, own_loop: false, computer: true, models: models.map(([m, n]) => ({ ref: `${id}/${m}`, name: n, vision: true, local: false })) });
  const diff = "--- a/src/streak.ts\n+++ b/src/streak.ts\n@@ -1,4 +1,8 @@\n-export const streak = (days) => days.length;\n+/** Counts consecutive days, ending today or yesterday. */\n+export function streak(days: string[], today: string): number {\n+  const done = new Set(days);\n+  let day = done.has(today) ? today : previous(today);\n+  let n = 0;\n+  while (done.has(day)) { n++; day = previous(day); }\n+  return n;\n+}";
  const list: Message[] = [msg({ kind: "user", content: "Build a habit tracker with streaks. It should work offline and be nice to use on a phone." })];
  list.push(msg({ role_id: "designer", role_name: "Designer", model: "antigravity/gemini-4-neon", content: "x", usage: { tokens: 9100, cost: null }, parts: [{ type: "reasoning", text: "People open this for ten seconds a day." }, { type: "text", text: "People will open this for about ten seconds a day, so **checking off a habit has to be the first thing on screen**.\n\n- One tap marks today as done, with an undo\n- Streaks survive until the end of the next day, so a late night does not break them\n- Everything is stored on the device" }] }),
    msg({ kind: "handoff", parts: [{ type: "handoff", from: ["designer"], to: ["architect"], stage: "Build and test" }] }),
    msg({ role_id: "architect", role_name: "Lead Architect", content: "x", status: which === "checkin" ? "done" : "streaming", usage: { tokens: 48200, cost: 0.41 }, parts: [
      { type: "text", text: "I'll start with the streak logic, because the rest depends on it." },
      { type: "tool", id: "1", name: "list_files", title: "List files", args: { path: "src" }, state: "done", result: "src/streak.ts" },
      { type: "tool", id: "2", name: "edit_file", title: "Edit file", args: { path: "src/streak.ts" }, state: "done", diff: { path: "src/streak.ts", diff } },
      ...(which === "checkin" ? [{ type: "text" as const, text: "The tracker works offline and all 14 tests pass. Run it with:\n\n```powershell\nnpm run dev\n```" }] : [{ type: "tool" as const, id: "3", name: "run_command", title: "Run command", args: { command: "npm test" }, state: "waiting" as const }])] }));
  if (which === "checkin") list.push(msg({ kind: "handoff", parts: [{ type: "handoff", from: ["architect"], to: ["qa", "designer"], stage: "Review" }] }),
    msg({ role_id: "qa", role_name: "QA Tester", model: "antigravity/gemini-4-carbon", content: "x", usage: { tokens: 12000, cost: null }, parts: [{ type: "text", text: "Tests pass. One problem: **medium**, the undo button disappears after two seconds, which is too short on a phone." }] }),
    msg({ kind: "checkin", model: null, parts: [{ type: "checkin", round: 1 }] }));
  useStore.setState({ phase: "ready", app, providersLoading: false, threadId: which === "build" || which === "checkin" ? "t1" : null, settings: (which.startsWith("set-") ? which.slice(4) : null) as null, messages: { t1: list }, artifacts: { t1: [] }, panel: which === "build" ? "changes" : null, section: room ? "rooms" : "chats",
    providers: [p("claude-code", "Claude Code CLI", "cli", [["opus", "Claude Opus (latest)"], ["sonnet", "Claude Sonnet (latest)"], ["haiku", "Claude Haiku (latest)"]]), p("antigravity", "Google Antigravity CLI", "cli", [["gemini-4-neon", "Gemini Neon"], ["gemini-4-carbon", "Gemini Carbon"]]),
      { ...p("anthropic", "Anthropic", "cloud", []), ready: false, keyed: true, detail: "No API key" }, { ...p("openai", "OpenAI", "cloud", []), ready: false, keyed: true, detail: "No API key" },
      { ...p("gemini", "Google Gemini", "cloud", []), ready: false, keyed: true, detail: "No API key" }, { ...p("ollama", "Ollama", "local", []), ready: false, detail: "Not installed" }] });
}
