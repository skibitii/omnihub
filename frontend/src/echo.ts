/** Tells the helper's own voice, picked up from the loudspeakers, from a person who is talking to it.
 *
 *  The text of an echo often arrives seconds after the voice has stopped, and also after somebody interrupted it. So what counts is not
 *  whether it is speaking now, but whether the sound began while it was. */
export interface Spoken { words: string[]; from: number; end: number }
export const words = (t: string) => t.toLowerCase().normalize("NFKD").match(/[\p{L}\p{N}]+/gu) ?? [];
const STOP = /^(stop|cancel|quiet|enough|hush)( (it|that|now|please))?$/;
/** The last words still echo in the room for a moment. */
const ROOM = 900;

/** How many of the heard words were said by it, in the same order. */
export function overlap(heard: string[], own: string[]): number {
  let row = new Array<number>(own.length + 1).fill(0);
  for (const h of heard) {
    const next = [0];
    own.forEach((o, i) => next.push(o === h || (h.length > 4 && o.length > 4 && (o.startsWith(h) || h.startsWith(o))) ? row[i] + 1 : Math.max(row[i + 1], next[i])));
    row = next;
  }
  return row[own.length];
}

export class Echoes {
  private said: Spoken[] = [];
  private began = 0;
  private seen = 0;

  /** It starts to say something. `end` is a guess until `quiet` is called. */
  speaks(text: string, now: number, end: number) {
    this.quiet(now);
    this.said = [...this.said.filter((s) => s.end > now - 30_000), { words: words(text), from: now, end }];
  }
  /** It takes longer than expected. */
  longer(end: number) { const s = this.said.at(-1); if (s) s.end = Math.max(s.end, end); }
  /** It has stopped, by itself or because somebody interrupted it. */
  quiet(now: number) { const s = this.said.at(-1); if (s) s.end = Math.min(s.end, now); }

  /** True when what was heard is its own voice. `done`: this is the final text of what was heard. */
  is(heard: string, done: boolean, now: number): boolean {
    const h = words(heard);
    if (!h.length) return false;
    if (!this.began || now - this.seen > 8000) this.began = now - h.length * 320 - (done ? 700 : 0); // nobody told when it began, so it is worked out
    const began = this.began;
    this.seen = now;
    if (done) this.began = 0;
    if (STOP.test(h.join(" "))) return false;
    // Two sentences right after each other are often heard as one
    const own = this.said.filter((s) => began < s.end + ROOM && now > s.from).flatMap((s) => s.words);
    return own.length > 0 && overlap(h, own) / h.length >= 0.6;
  }
}
