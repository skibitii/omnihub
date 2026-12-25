/** Reads answers out loud, for people who switched that on. The device's own voices are used, so nothing is sent anywhere. */
import { Echoes, words } from "./echo";
import { call, HERE } from "./api";
import { useStore } from "./store";

const set = () => useStore.getState().app?.settings.voice;
const told = (on: boolean) => { if (!HERE) void call("POST", "/voice/speaking", { on }).catch(() => undefined); };
const own = new Echoes();
/** What a person would read aloud: no links, no signs, no pictures. */
export const aloud = (t: string) => t.replace(/```[\s\S]*?```/g, " ").replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/https?:\/\/\S+/g, "").replace(/[*_`#>|~]+/g, " ")
  .replace(/\p{Extended_Pictographic}|\u200d|\ufe0f/gu, "").replace(/\s+/g, " ").trim();
/** Short pieces, because Chromium goes silent in the middle of long ones. */
export const pieces = (t: string) => (t.match(/[^.!?…]+(?:[.!?…]+|$)(?=\s|$)|\S+/g) ?? []).map((s) => s.trim()).filter(Boolean);

export const voices = (): SpeechSynthesisVoice[] => (window.speechSynthesis?.getVoices() ?? []).filter((v) => v.localService)
  .sort((a, b) => Number(/natural/i.test(b.name)) - Number(/natural/i.test(a.name)) || a.name.localeCompare(b.name));

/** Made on the PC by OmniHub, after a one-time download. */
export const OWN = [{ value: "omni:butler", label: "British butler AI", hello: (n: string) => `Good day. I am ${n}, entirely at your service.` },
  { value: "omni:diva", label: "Fabulous movie diva", hello: (n: string) => `Oh my goodness, hi! I'm ${n}, and I am about to be SO much fun!` }];
const isOwn = (who: string) => !HERE && who.startsWith("omni:");
const make = (text: string, who: string, rate: number) => call<{ sound: string }>("POST", "/voice/say", { text, who, rate }).then((r) => r.sound);
/** Loads the voice, so that the first answer does not have to wait for it. */
export const warm = () => { const v = set(); if (v && isOwn(v.speaker)) void make("", v.speaker, 1).catch(() => undefined); };
/** Long sentences are cut where a person breathes. The start is then heard while the rest is still being made. */
const breaths = (t: string) => pieces(t).flatMap((p) => p.split(/(?<=[,;:])\s+/).reduce<string[]>((all, x) => {
  const last = all[all.length - 1];
  if (last === undefined || (last.length >= 24 && last.length + x.length > 70 && x.length > 11)) all.push(x); else all[all.length - 1] = `${last} ${x}`;
  return all;
}, []));
let sound: HTMLAudioElement | null = null, endSound = () => {};
const play = (wav: string) => new Promise<void>((done, fail) => {
  const a = sound = new Audio(`data:audio/wav;base64,${wav}`);
  endSound = done;
  a.onloadedmetadata = () => { until = Math.max(until, Date.now() + a.duration * 1000 + 1500); own.longer(until); };
  a.onended = () => done(); a.onerror = () => fail(new Error("sound"));
  a.play().catch(fail);
});

/** What was said out loud lately. A long echo is written down only seconds after the voice has ended. */
let lately: { own: Set<string>; end: number }[] = [];
let saying = "", until = 0, turn = 0, phones = false;
const native = () => import("./device/native");
/** For headphones nothing can be heard twice, so talking always interrupts. On loudspeakers the microphone hears the voice too. */
export const speaking = () => !!saying && Date.now() < until;

export async function headphones(): Promise<boolean> {
  try { phones = HERE ? (await native()).quick<boolean>("headphones") : (await call<{ headphones: boolean }>("GET", "/voice/output")).headphones; } catch { phones = false; }
  return phones;
}

export async function speak(text: string, now = false): Promise<void> {
  const v = set(); let t = aloud(text);
  if (!v || !t || (!now && v.speak === "off")) return;
  const mine = ++turn;
  if (!(await headphones()) && !now && v.speak === "headphones") return;
  if (mine !== turn) return;
  hush(); turn = mine;
  saying = t; until = Date.now() + 2500 + (t.length * 95) / v.rate;
  own.speaks(t, Date.now(), until);
  lately = [...lately.filter((x) => Date.now() - x.end < 12000), { own: new Set(words(t)), end: until }].slice(-6);
  if (HERE) return void (await native()).quick("speak", { text: t, rate: v.rate });
  if (isOwn(v.speaker)) {
    const all = breaths(t);
    let i = 0;
    try {
      let next = make(all[0], v.speaker, v.rate);
      for (told(true); i < all.length; i++) {
        const wav = await next;
        if (turn !== mine) return;
        if (i + 1 < all.length) { next = make(all[i + 1], v.speaker, v.rate); next.catch(() => undefined); }
        if (wav) await play(wav);
        if (turn !== mine) return;
      }
      until = Date.now() + 1000; own.quiet(Date.now()); told(false);
      return;
    } catch { if (turn !== mine) return; t = all.slice(i).join(" "); } // not downloaded yet: a voice of the device says the rest
  }
  const list = voices(), lang = navigator.language.slice(0, 2), voice = list.find((x) => x.name === v.speaker) ?? list.find((x) => x.lang.startsWith(lang)) ?? list[0];
  const parts = pieces(t);
  told(true);
  parts.forEach((p, i) => {
    const u = new SpeechSynthesisUtterance(p);
    if (voice) { u.voice = voice; u.lang = voice.lang; }
    u.rate = v.rate;
    if (i === parts.length - 1) u.onend = () => { if (turn === mine) { until = Math.min(until, Date.now() + 1500); own.quiet(Date.now()); told(false); } }; // the last words still echo in the room
    speechSynthesis.speak(u);
  });
}
/** Android says when its voice is done. The last words still echo in the room for a moment. */
export const spoken = () => { until = Math.min(until, Date.now() + 800); own.quiet(Date.now()); };
export function hush(): void {
  if (until) told(false);
  turn++; until = 0; own.quiet(Date.now());
  if (HERE) void native().then((n) => n.quick("hush")).catch(() => undefined); else { window.speechSynthesis?.cancel(); sound?.pause(); sound = null; endSound(); }
}
/** True when the microphone only picked up its own voice from the loudspeakers. */
export function echo(heard: string, done: boolean): boolean {
  if (own.is(heard, done, Date.now())) return !phones;
  const h = words(heard);
  if (phones || !h.length || /^(stop|cancel|quiet|enough|hush)$/.test(h.join(" "))) return false;
  const share = (own: Set<string>) => h.filter((w) => own.has(w)).length / h.length;
  return h.length >= 3 && lately.some((x) => Date.now() - x.end < 12000 && share(x.own) >= 0.75);
}
