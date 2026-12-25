/** The microphone. Sound goes to the engine on this computer, which turns it into text. Nothing is recorded. */
import { connection } from "./api";
import { useStore } from "./store";

export type Heard = { type: "ready" | "wake" | "name" | "nothing" | "learned" } | { type: "partial" | "said" | "error" | "learning" | "shared"; text: string };
export type Mode = "type" | "talk" | "name" | "learn";

const TAP = `registerProcessor("tap", class extends AudioWorkletProcessor {
  constructor() { super(); this.a = new Int16Array(1600); this.n = 0; }
  process([[x]]) {
    if (x) for (const v of x) { this.a[this.n++] = Math.max(-1, Math.min(1, v)) * 32767; if (this.n === 1600) { this.port.postMessage(this.a.slice()); this.n = 0; } }
    return true;
  }
});`;

const why = (e: Error) => e.name === "NotAllowedError" ? "Windows does not let OmniHub use the microphone. Turn it on in Windows Settings, under Privacy, Microphone."
  : e.name === "NotFoundError" || e.name === "OverconstrainedError" ? "No microphone was found." : e.name === "NotReadableError" ? "Another program is using the microphone." : e.message;

export class Mic {
  level = 0;
  private mode: Mode;
  private on: (h: Heard) => void;
  private stream?: MediaStream;
  private sound?: AudioContext;
  private sock?: WebSocket;
  private over = false;
  private again = 0;

  constructor(mode: Mode, on: (h: Heard) => void) { this.mode = mode; this.on = on; void this.start(); }

  private async start(): Promise<void> {
    try {
      const id = useStore.getState().app?.settings.voice.mic;
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true, ...(id && { deviceId: id }) } });
      if (this.over) return stream.getTracks().forEach((t) => t.stop());
      this.stream = stream;
      stream.getTracks()[0].onended = () => this.retry(); // unplugged: go on with another one
      const sound = (this.sound = new AudioContext({ sampleRate: 16000 }));
      const code = URL.createObjectURL(new Blob([TAP], { type: "text/javascript" }));
      await sound.audioWorklet.addModule(code);
      URL.revokeObjectURL(code);
      if (this.over) return this.close();
      const tap = new AudioWorkletNode(sound, "tap", { numberOfOutputs: 0 });
      sound.createMediaStreamSource(stream).connect(tap);
      const c = connection()!;
      const sock = (this.sock = new WebSocket(`${c.url.replace(/^http/, "ws")}/voice`));
      sock.onopen = () => sock.send(JSON.stringify({ token: c.token, mode: this.mode }));
      sock.onmessage = (m) => { const h = JSON.parse(m.data as string) as Heard; if (h.type === "ready") this.again = 0; if (!this.over) this.on(h); };
      sock.onclose = () => { if (this.sock === sock) this.retry(); };
      tap.port.onmessage = (m) => {
        const a = m.data as Int16Array;
        let sum = 0;
        for (const v of a) sum += v * v;
        this.level = Math.min(1, Math.sqrt(sum / a.length) / 3500);
        if (sock.readyState === WebSocket.OPEN) sock.send(a.buffer as ArrayBuffer);
      };
    } catch (e) {
      if (!this.over) this.on({ type: "error", text: why(e as Error) });
      this.retry();
    }
  }

  private retry() {
    this.close();
    if (!this.over) setTimeout(() => { if (!this.over) void this.start(); }, Math.min(15000, 1000 * 2 ** this.again++));
  }

  private close() {
    const s = this.sock;
    this.sock = undefined;
    s?.close();
    this.stream?.getTracks().forEach((t) => { t.onended = null; t.stop(); });
    void this.sound?.close().catch(() => undefined);
    this.stream = this.sound = undefined;
    this.level = 0;
  }

  /** "awake" is how long the next words need no name in front. */
  set(mode: Mode, awake = 0) {
    this.mode = mode;
    if (this.sock?.readyState === WebSocket.OPEN) this.sock.send(JSON.stringify({ mode, awake }));
  }
  stop() { this.over = true; this.close(); }
}

/** Web pages may only use the microphone on a safe address, which a phone's browser on the home network is not. */
export const canListen = () => !!navigator.mediaDevices && window.isSecureContext && location.host !== "app.local";

export function chime() {
  const a = new AudioContext();
  [0, 0.22, 0.44, 1.2, 1.42, 1.64].forEach((at, i) => {
    const o = a.createOscillator(), g = a.createGain();
    o.frequency.value = [660, 830, 990][i % 3];
    g.gain.setValueAtTime(0, a.currentTime + at); g.gain.linearRampToValueAtTime(0.22, a.currentTime + at + 0.02); g.gain.exponentialRampToValueAtTime(0.001, a.currentTime + at + 0.5);
    o.connect(g).connect(a.destination); o.start(a.currentTime + at); o.stop(a.currentTime + at + 0.55);
  });
  setTimeout(() => void a.close(), 2600);
}
