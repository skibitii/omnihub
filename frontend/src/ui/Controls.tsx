import { FastForward, Gauge, Shield, ShieldAlert, ShieldCheck } from "lucide-react";
import { PERMISSIONS, saveAgent } from "../api";
import { roleOf, useStore } from "../store";
import type { Provider, Speed, ThreadConfig } from "../types";
import { Picker, type Option } from "./kit";

/** The setting that leaves the choice to OmniHub. */
export const BEST: Option = { value: "auto", label: "Best AI for the job", hint: "OmniHub picks, and switches if one is unavailable" };

export type Change = (c: Partial<ThreadConfig>) => void;

export function modelOptions(providers: Provider[], computer = false): Option[] {
  const demo = useStore.getState().app?.settings.general.default_model.startsWith("demo/");
  return providers.filter((p) => p.ready && p.allowed && (p.id !== "demo" || demo) && (!computer || p.computer)).flatMap((p) => p.models.map((m) => ({ value: m.ref, label: m.name, group: p.name })));
}

export function RolePicker({ config, change }: { config: ThreadConfig; change: Change }) {
  const app = useStore((s) => s.app)!;
  return <Picker label="Role" value={config.role} onChange={(role) => change({ role, model: roleOf(app, role).model || "auto" })}
    options={app.settings.roles.map((r) => ({ value: r.id, label: r.name, color: r.color }))} />;
}

export const SPEEDS: Option[] = [
  { value: "deliberate", label: "Deliberate", hint: "Slow enough to follow every step" },
  { value: "balanced", label: "Balanced", hint: "Quick, with a mouse you can follow" },
  { value: "fast", label: "Fast", hint: "No pauses, and a quicker AI. Best for games" },
];
/** Omni Agent has one speed and one model for everything it does. */
export function AgentPickers({ up }: { up?: boolean }) {
  const { providers, app } = useStore();
  const a = app!.settings.agent;
  return (
    <>
      <Picker label="Speed" up={up} wide icon={<FastForward size={15} />} align="right" value={a.speed} options={SPEEDS} onChange={(v) => saveAgent({ speed: v as Speed })} />
      <Picker label="Model" search wide up={up} align="right" value={a.model} options={[BEST, ...modelOptions(providers, true)]} onChange={(model) => saveAgent({ model })} />
    </>
  );
}

/** Model, effort and permission for this chat. They sit in the message box, and in a sheet on phones. */
export function RunPickers({ config, change, up }: { config: ThreadConfig; change: Change; up?: boolean }) {
  const { providers, set } = useStore();
  const Lock = { ask: ShieldCheck, risky: Shield, bypass: ShieldAlert }[config.permission];
  if (config.mode === "overlay") return <AgentPickers up={up} />;
  const computer = config.mode === "computer";
  return (
    <>
      <Picker label="Permission" wide up={up} align="right" value={config.permission} onChange={(p) => change({ permission: p as ThreadConfig["permission"] })}
        options={PERMISSIONS.map((p) => ({ ...p, icon: p.value === config.permission ? <Lock size={15} className={p.value === "bypass" ? "text-bad" : "text-dim"} /> : undefined }))} />
      <Picker label="Effort" up={up} icon={<Gauge size={15} />} align="right" value={config.effort} onChange={(e) => change({ effort: e as ThreadConfig["effort"] })}
        options={[{ value: "auto", label: "Auto effort", hint: "Follow your rules" }, { value: "low", label: "Low effort", hint: "Fastest" }, { value: "medium", label: "Medium effort" }, { value: "high", label: "High effort" }, { value: "max", label: "Max effort", hint: "Slowest and most thorough" }]} />
      <Picker label="Model" search wide up={up} align="right" value={config.model} onChange={(model) => change({ model })} options={providers.some((p) => p.ready) ? [BEST, ...modelOptions(providers, computer)] : []}
        empty={<button className="text-left text-ink underline underline-offset-4" onClick={() => set({ settings: "models" })}>Connect a model in Settings</button>} />
    </>
  );
}
