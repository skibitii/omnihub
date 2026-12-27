import type { Approval } from "./types";

/** What the person is asked before something that cannot be taken back. Short enough to be read out. */
export function question(a: Approval): string {
  if (typeof a.args.button === "string") {
    const names = a.args.button.split(", ");
    return `Shall I press “${names.filter((x, i) => !names.slice(0, i).some((y) => y.toLowerCase().includes(x.toLowerCase()))).join(", ")}”?`;
  }
  const [, service, what] = /^(.*?): (.*)$/s.exec(a.title) ?? ["", "this plugin", a.title];
  return `Shall I do this in ${service}: ${what.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[_-]+/g, " ").toLowerCase()}?`;
}
/** The same with what it is about, for places without room for a list. */
export function longer(a: Approval): string {
  if (typeof a.args.button === "string") return question(a);
  const about = Object.values(a.args).filter((v) => ["string", "number"].includes(typeof v)).map(String).join(", ").replace(/\s+/g, " ");
  return question(a) + (about ? `\n${about.length > 160 ? `${about.slice(0, 160)}…` : about}` : "");
}
