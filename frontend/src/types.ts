export type Mode = "auto" | "chat" | "pipeline" | "computer" | "overlay";
export type Effort = "low" | "medium" | "high" | "max";
export type Permission = "ask" | "risky" | "bypass";

export type Speed = "deliberate" | "balanced" | "fast";
/** Something Omni Agent draws on the screen. Positions are shares of the screen, 0 to 1. */
export interface Mark { kind: "point" | "circle" | "box" | "arrow" | "note" | "draw"; x: number; y: number; to_x: number; to_y: number; text: string; points: [number, number][] }

export interface Routine { id: string; name: string; steps: { do: string }[]; when: { at: string; days: number[] } | null }
export interface Timer { id: string; label: string; ends: number; done: boolean }
export interface Pack { id: string; name: string; size: number; ready: boolean; share: number | null }

export interface Diff { path: string; diff: string }
export type Part =
  | { type: "text"; text: string }
  | { type: "reasoning"; text: string }
  | { type: "image"; media_type: string; data: string }
  | { type: "tool"; id: string; name: string; title: string; args: Record<string, unknown>;
      state: "waiting" | "running" | "done" | "error" | "denied"; result?: string; diff?: Diff | null; file?: { path: string; name: string; size: number; workspace_id: string | null; on?: string; folder?: string; package?: string; install?: boolean } }
  | { type: "notice"; text: string }
  | { type: "handoff"; from: string[]; to: string[]; stage: string; artifact?: string }
  | { type: "plan"; summary: string; steps: { title: string; agents: { role: string; model: string }[] }[] }
  | { type: "checkin"; round: number; decision?: string; feedback?: string };

export type AppFile = NonNullable<Extract<Part, { type: "tool" }>["file"]>;

export interface Message {
  id: string; thread_id: string; run_id: string | null; kind: "user" | "assistant" | "handoff" | "plan" | "checkin" | "system";
  role_id: string | null; role_name: string | null; model: string | null; content: string; parts: Part[];
  usage: { tokens?: number; cost?: number | null; beside?: boolean }; status: "streaming" | "done" | "error" | "stopped" | "interrupted" | "replaced"; created: number;
}
export interface ThreadConfig {
  mode: Mode; role: string; model: string; effort: Effort | "auto"; permission: Permission; pipeline: string;
  team: Record<string, string>; device?: string; from?: "agent";
  home?: { id: string; name: string; kind: "pc" | "android" }; /** where this chat was made, and where its files are */
  place?: string; /** who works on it when somebody writes here: "here", or the id of a PC */
}
export interface Thread { id: string; title: string; kind: "chat" | "room"; workspace_id: string | null; config: ThreadConfig; updated: number }
export interface Run {
  id: string; thread_id: string; kind: Mode; status: "running" | "awaiting_human" | "done" | "error" | "stopped" | "interrupted";
  error: string | null; tokens: number; cost: number; state: { stage?: string; round?: number; pipeline?: Pipeline; planning?: boolean; progress?: { done: string[]; left: string[]; learned: string[] }; rounds?: number;
    vars?: Record<string, string>; done?: string[]; fixes?: number; files?: AppFile[]; ask?: string; added?: string[] };
}
export interface Rules {
  prompt?: string; prompt_mode?: "append" | "replace"; allowed_tools?: string[] | null; blocked_tools?: string[];
  temperature?: number | null; max_tokens?: number | null; effort?: Effort | null;
}
export interface Role { id: string; name: string; color: string; tools: "none" | "read" | "exec" | "all"; prompt: string; model?: string; rules?: Rules }
export interface Stage { id: string; title: string; prompt?: string; back_to?: string; human?: boolean; only_on_changes?: boolean; agents?: { role: string; output: string; tools?: string; model?: string }[] }
export interface Pipeline { id: string; name: string; plain?: boolean; stages: Stage[] }
export interface ModelRow { ref: string; name: string; vision: boolean; local: boolean; size?: number; auto?: boolean }
export interface Provider {
  id: string; name: string; kind: "cloud" | "cli" | "local"; ready: boolean; detail: string; needs: string; models: ModelRow[]; setup?: "install" | "signin";
  keyed: boolean; custom: boolean; allowed: boolean; own_loop: boolean; computer: boolean;
}
export interface McpServer {
  id: string; name: string; transport: "stdio" | "http" | "sse"; command?: string; args?: string[]; url?: string; enabled: boolean;
  state: string; error: string; tools: { name: string; description: string }[]; env_keys: string[]; header_keys: string[];
}
export interface Settings {
  global_rules: Rules; roles: Role[]; model_rules: Record<string, Rules>; pipelines: Pipeline[];
  endpoints: { id: string; name: string; base_url: string }[]; prices: Record<string, number[]>;
  general: { auto_update?: boolean; enter?: boolean; notify?: boolean; awake?: boolean; local_only: boolean; default_model: string; onboarded: boolean; allow_lan: boolean; permission: Permission; file_access: "workspace" | "all" };
  limits: { max_tokens_per_run: number; max_cost_per_run: number; call_timeout_s: number; retries: number; max_steps: number; shell_timeout_s: number };
  computer: { kill_hotkeys: string[]; overlay_hotkey: string; monitor: number; max_edge: number; action_delay_ms: number;
    overlay_fps: number; overlay_max_edge: number; overlay_max_steps: number; game_input: boolean; coord_space: Record<string, string> };
  agent: { ready: boolean; speed: Speed; model: string; instructions: string; name: string; sounds: string[]; hear: boolean; talk: "quiet" | "some" | "much"; think: Effort | "auto"; calm: boolean; hat?: boolean };
  voice: { on: boolean; asleep?: boolean; language: string; call: boolean; mic: string; tray: boolean; startup: boolean; know_me: boolean; share: boolean; speak: "off" | "headphones" | "always"; speaker: string; rate: number; character: boolean };
}
export interface Workspace { id: string; name: string; path: string }
export interface Memory { id: string; title: string; content: string; pinned: boolean | number; source: string; updated: number }
export interface Artifact { id: string; thread_id: string; name: string; kind: string; content: string; created: number }
export interface Approval { id: string; run_id: string; thread_id: string; role: string; tool: string; title: string; risk: string; args: Record<string, unknown>; diff?: Diff | null }
export interface Interrupted { run_id: string; thread_id: string; title: string; kind: Mode; stage?: string; when: number }
/** Signing in with Google, so everything is on every device. new: a passphrase has to be chosen. locked: it has to be entered. again: Google wants a new sign-in. */
export interface Account { available: boolean; state: "out" | "new" | "locked" | "on" | "again"; email: string; last: number; keys: boolean; busy: boolean; step: string; error: string; folder: string;
  me: string; remote: boolean; /** this PC takes messages from the person's other devices */ pcs: { id: string; name: string }[]; far: Record<string, Far> }
/** A message to the AIs of another PC, and how far that is. off: nobody took it, so it was taken back. lost: nothing was heard for a while. */
export interface Far { id: string; name: string; sent: string; state: "sending" | "working" | "question" | "off" | "error" | "lost"; text: string; question?: (Approval & { kind: "approval" }) | { kind: "check"; id: string } | null }
export interface AppState {
  version: string; threads: Thread[]; workspaces: Workspace[]; memories: Memory[]; settings: Settings; runs: Run[];
  approvals: Approval[]; recovery: Interrupted[]; mcp: McpServer[]; paused?: boolean; account?: Account;
}
