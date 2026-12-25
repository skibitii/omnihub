"""Hears what this computer plays: how loud, how high, from which side, and sounds it has learned. Nothing is recorded to disk and no sound leaves the computer.

An AI needs a second or more to answer, which is too slow for a monster in a game. So known sounds are recognized here, in a fraction of a second, and can
set off keys at once."""
from __future__ import annotations

import base64
import ctypes
import io
import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import win

log = logging.getLogger("omnihub")
RATE, HOP, SIZE = 48000, 1024, 2048
BANDS = 28
SECOND = RATE / HOP                 # steps in a second
KEEP = int(60 * SECOND)             # a minute of numbers, 30 seconds of sound, only in memory
POOL, PARTS = 4, 4                  # a sound is compared in pieces of a third of a second
LAZY = 30.0                         # stops listening when nobody has asked for so long
QUIET = -75.0


def percent(db: float) -> int:
    return round(max(0.0, min(1.0, (db + 60) / 60)) * 100)


class Loopback:
    """The sound of the default output device, as Windows mixes it. Read with read() until it is empty."""

    def __init__(self) -> None:
        comtypes = win.com()
        from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
        P, U, V, I, L = ctypes.POINTER, ctypes.c_uint, ctypes.c_void_p, ctypes.c_int, ctypes.c_longlong

        class Format(ctypes.Structure):
            _pack_ = 1
            _fields_ = [("tag", ctypes.c_ushort), ("channels", ctypes.c_ushort), ("rate", U), ("bytes", U), ("align", ctypes.c_ushort), ("bits", ctypes.c_ushort), ("extra", ctypes.c_ushort)]

        class Capture(IUnknown):
            _iid_ = GUID("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}")
            _methods_ = [COMMETHOD([], HRESULT, "Get", (["in"], P(V)), (["in"], P(U)), (["in"], P(U)), (["in"], V), (["in"], V)),
                         COMMETHOD([], HRESULT, "Release_", (["in"], U)), COMMETHOD([], HRESULT, "Next", (["out"], P(U)))]

        class Client(IUnknown):
            _iid_ = GUID("{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}")
            _methods_ = [COMMETHOD([], HRESULT, "Initialize", (["in"], I), (["in"], U), (["in"], L), (["in"], L), (["in"], P(Format)), (["in"], V)),
                         *(COMMETHOD([], HRESULT, n, (["in"], V)) for n in ("a", "b", "c")), COMMETHOD([], HRESULT, "d", (["in"], V), (["in"], V), (["in"], V)),
                         COMMETHOD([], HRESULT, "e", (["in"], V)), COMMETHOD([], HRESULT, "f", (["in"], V), (["in"], V)), COMMETHOD([], HRESULT, "Start"),
                         COMMETHOD([], HRESULT, "Stop"), COMMETHOD([], HRESULT, "g"), COMMETHOD([], HRESULT, "h", (["in"], V)),
                         COMMETHOD([], HRESULT, "Service", (["in"], P(GUID)), (["out"], P(P(Capture))))]

        class Device(IUnknown):
            _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
            _methods_ = [COMMETHOD([], HRESULT, "Activate", (["in"], P(GUID)), (["in"], U), (["in"], V), (["out"], P(P(Client)))), COMMETHOD([], HRESULT, "a", (["in"], U), (["in"], V)),
                         COMMETHOD([], HRESULT, "Id", (["out"], P(ctypes.c_wchar_p)))]

        class Devices(IUnknown):
            _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
            _methods_ = [COMMETHOD([], HRESULT, "a", (["in"], I), (["in"], I), (["in"], V)), COMMETHOD([], HRESULT, "Default", (["in"], I), (["in"], I), (["out"], P(P(Device))))]

        self._devices = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), Devices, comtypes.CLSCTX_ALL)
        device = self._devices.Default(0, 0)
        self.id = device.Id()
        self._client = device.Activate(ctypes.byref(Client._iid_), comtypes.CLSCTX_ALL, None)
        # 0x20000: listen to an output. The other two let Windows convert to stereo at 48 kHz, whatever the device uses
        self._client.Initialize(0, 0x00020000 | 0x80000000 | 0x08000000, 2_000_000, 0, ctypes.byref(Format(3, 2, RATE, RATE * 8, 8, 32, 0)), None)
        self._capture = self._client.Service(ctypes.byref(Capture._iid_))
        self._client.Start()

    def moved(self) -> bool:
        """True when the user has switched to other headphones or speakers."""
        return self._devices.Default(0, 0).Id() != self.id

    def read(self) -> Any:
        import numpy as np
        out = []
        while self._capture.Next():
            at, n, flags = ctypes.c_void_p(), ctypes.c_uint(), ctypes.c_uint()
            self._capture.Get(ctypes.byref(at), ctypes.byref(n), ctypes.byref(flags), None, None)
            if n.value:
                out.append(np.zeros((n.value, 2), np.float32) if flags.value & 2 else np.ctypeslib.as_array(ctypes.cast(at, ctypes.POINTER(ctypes.c_float)), (n.value, 2)).copy())
            self._capture.Release_(n.value)
        return np.concatenate(out) if out else np.zeros((0, 2), np.float32)

    def close(self) -> None:
        try:
            self._client.Stop()
        except Exception:  # the device is gone
            pass
        self._capture = self._client = self._devices = None  # let go on the thread that made them


class Hearing:
    def __init__(self, folder: Path, source: Callable[[], Any] = Loopback, clock: Callable[[], float] = time.monotonic):
        self.file, self.source, self.clock = folder / "sounds.json", source, clock
        self.known: dict[str, dict[str, Any]] = {}
        self.active: dict[str, float] = {}      # name: when it was last heard
        self._run: dict[str, int] = {}
        self.on_known: Callable[[str, str], None] | None = None
        self.reflexes: list[dict[str, Any]] = []
        self.on_reflex: Callable[[dict[str, Any]], None] | None = None
        self.deaf = 0.0                         # until then it is the helper's own voice
        self.error = ""
        self._wanted = 0.0
        self._thread: threading.Thread | None = None
        self._lock = threading.RLock()
        self._ready = threading.Event()
        self._clear()
        try:
            self.known = {k: v for k, v in json.loads(self.file.read_text("utf-8")).items() if v.get("chunks")}
        except (OSError, ValueError):
            pass

    def _clear(self) -> None:
        import numpy as np
        self._rest = np.zeros((0, 2), np.float32)
        self._last = np.zeros(SIZE, np.float32)
        self._raw: list[Any] = []
        self.steps = 0
        self.bands = np.full((KEEP, BANDS), QUIET, np.float32)
        self.over = np.zeros((KEEP, BANDS), np.float32)     # how far each band is above what has been there all along
        self.level = np.full(KEEP, QUIET, np.float32)
        self.side = np.zeros(KEEP, np.float32)              # -1 left, 1 right
        self.own = np.zeros(KEEP, bool)
        self._floor: Any = None
        self._even: Any = None
        edges = np.geomspace(60, 10000, BANDS + 1) * SIZE / RATE
        self._from = np.floor(edges[:-1]).astype(int)
        self._to = np.maximum(np.ceil(edges[1:]).astype(int), self._from + 1)
        self._window = np.hanning(SIZE).astype(np.float32)

    # listening -------------------------------------------------------------
    def want(self, wait: float = 0.0) -> bool:
        """Listens from now on, until nobody has asked for a while."""
        with self._lock:
            self._wanted = self.clock() + LAZY
            if not self._thread or not self._thread.is_alive():
                self.error = ""
                self._ready.clear()
                self._clear()
                self._thread = threading.Thread(target=self._listen, name="omnihub-sound", daemon=True)
                self._thread.start()
        if wait:
            self._ready.wait(wait)
        return not self.error

    def stop(self) -> None:
        with self._lock:
            self._wanted, self.reflexes = 0.0, []
            self._raw = []

    def _listen(self) -> None:
        import numpy as np
        src, looked, quiet_since = None, 0.0, 0.0
        try:
            while self.clock() < self._wanted or self.reflexes:
                try:
                    if src is None:
                        src = self.source()
                        looked = quiet_since = self.clock()
                        self._ready.set()
                    x = src.read()
                    now = self.clock()
                    if len(x):
                        quiet_since = now
                    elif now - quiet_since > 0.06:  # Windows sends nothing at all while nothing plays
                        x = np.zeros((int((now - quiet_since) * RATE), 2), np.float32)
                        quiet_since = now
                    if len(x):
                        self.feed(x)
                    if now - looked > 1:
                        looked = now
                        if src.moved():
                            src.close()
                            src = None
                            continue
                    time.sleep(0.006)
                except Exception as e:
                    if src is None and not self._ready.is_set():
                        raise
                    log.info("sound device: %s", e)  # unplugged: go on with the next one
                    if src is not None:
                        src.close()
                    src = None
                    time.sleep(0.5)
        except Exception as e:
            self.error = "This computer has no sound output that can be heard."
            log.warning("cannot hear the computer: %s", e)
            self._ready.set()
        finally:
            if src is not None:
                src.close()

    def feed(self, x: Any) -> None:
        import numpy as np
        with self._lock:
            self._raw.append(x.mean(axis=1))
            while sum(map(len, self._raw)) - len(self._raw[0]) > 30 * RATE:
                self._raw.pop(0)
            self._rest = np.concatenate([self._rest, x])
            while len(self._rest) >= HOP:
                self._step(self._rest[:HOP])
                self._rest = self._rest[HOP:]

    def _step(self, x: Any) -> None:
        import numpy as np
        mono = x.mean(axis=1)
        self._last = np.concatenate([self._last[HOP:], mono])
        power = np.abs(np.fft.rfft(self._last * self._window)) ** 2 / (SIZE * SIZE / 16)
        total = np.concatenate([[0], np.cumsum(power)])
        bandpower = total[self._to] - total[self._from]
        bands = np.maximum(10 * np.log10(bandpower + 1e-12), QUIET)
        left, right = (float(np.sqrt(np.mean(x[:, i] ** 2))) for i in (0, 1))
        # steady noise jumps up and down a lot in narrow bands, so what stands out is judged over a tenth of a second
        self._even = bandpower if self._even is None else self._even + 0.35 * (bandpower - self._even)
        steady = np.maximum(10 * np.log10(self._even + 1e-12), QUIET)
        if self._floor is None:
            self._floor = steady.copy()
        self._floor += np.where(steady < self._floor, 0.03, 0.004) * (steady - self._floor)
        i = self.steps % KEEP
        self.bands[i] = bands
        self.over[i] = np.clip(steady - self._floor - 5, 0, 40)
        self.level[i] = max(20 * np.log10(np.sqrt((left * left + right * right) / 2) + 1e-9), QUIET)
        self.side[i] = (right - left) / (right + left + 1e-6) if left + right > 1e-4 else 0
        self.own[i] = self.clock() < self.deaf
        self.steps += 1
        if self.steps % 2 == 0:
            self._compare()

    def _recent(self, data: Any, n: int, ago: int = 0) -> Any:
        import numpy as np
        n = min(n, self.steps - ago, KEEP - ago)
        return data[np.arange(self.steps - ago - n, self.steps - ago) % KEEP] if n > 0 else data[:0]

    def played(self, heard: Any, rate: int = 16000) -> float:
        """How much of what a microphone just heard is this computer's own sound, from 0 to 1: a video, a game, or the helper's own voice.
        Both are compared by how each band gets louder and quieter, because a room and a loudspeaker change everything else."""
        import numpy as np
        size, hop = round(SIZE * rate / RATE), HOP * rate / RATE
        n = int((len(heard) - size) / hop) + 1
        with self._lock:
            there = self._recent(self.bands, n + int(2 * SECOND)).copy()
        spare = len(there) - n
        if n < 0.4 * SECOND or spare < 0 or there.max() < -60:
            return 0.0
        use = self._to <= size // 2
        x = np.stack([heard[round(i * hop):round(i * hop) + size] for i in range(n)]) * np.hanning(size)
        total = np.cumsum(np.abs(np.fft.rfft(x)) ** 2 / (size * size / 16), axis=1)
        total = np.concatenate([np.zeros((n, 1)), total], axis=1)
        mic = 10 * np.log10(total[:, self._to[use]] - total[:, self._from[use]] + 1e-12)

        def moves(a: Any) -> Any:
            a = np.maximum(a, a.max(axis=0) - 18)
            return a - a.mean(axis=0)
        mic, best = moves(mic), 0.0
        for s in range(spare + 1):  # nobody knows exactly how late the sound arrives
            pc = moves(there[s:s + n, use])
            best = max(best, float((mic * pc).sum() / np.sqrt((mic * mic).sum() * (pc * pc).sum() + 1e-9)))
        return best

    # known sounds ------------------------------------------------------------
    @staticmethod
    def _pieces(over: Any) -> Any:
        """Every stretch of a third of a second, as one row of numbers that does not depend on how loud it is."""
        import numpy as np
        n = len(over) // POOL
        if n < PARTS:
            return np.zeros((0, PARTS * BANDS), np.float32)
        p = over[len(over) - n * POOL:].reshape(n, POOL, BANDS).mean(axis=1)
        rows = np.stack([p[i:i + PARTS].ravel() for i in range(n - PARTS + 1)])
        size = np.linalg.norm(rows, axis=1, keepdims=True)
        return np.where(rows.mean(axis=1, keepdims=True) > 1.2, rows / np.maximum(size, 1e-6), 0).astype(np.float32)

    def _compare(self) -> None:
        import numpy as np
        now = self.clock()
        if self.own[(self.steps - 1) % KEEP]:
            return
        if self.known:
            piece = self._pieces(self._recent(self.over, POOL * PARTS))
            if len(piece) and piece.any():
                best = max((self._alike(k, piece[0]) - v["least"], k) for k, v in self.known.items())
                for k in self.known:  # a crash can look like a roar for a moment, so a long sound has to go on for a fifth of a second
                    self._run[k] = self._run.get(k, 0) + 1 if best[0] >= 0 and k == best[1] else 0
                if best[0] >= 0 and self._run[best[1]] >= (4 if len(self.known[best[1]]["chunks"]) > 8 else 1):
                    new = now - self.active.get(best[1], -99) > 1.5
                    self.active[best[1]] = now
                    if new and self.on_known:
                        self.on_known(best[1], self.about(1.0, name=False))
        for r in list(self.reflexes):
            if now - r.get("last", -99) >= float(r.get("every") or 3) and self.true(r["when"]):
                r["last"] = now
                r["count"] = r.get("count", 0) + 1
                if self.on_reflex:
                    self.on_reflex(r)

    def _alike(self, name: str, piece: Any) -> float:
        """How much it is like the sound, or 0 when it is more like something that was mistaken for it before."""
        import numpy as np
        v = self.known[name]
        if "np" not in v:
            v["np"] = np.array(v["chunks"], np.float32), np.array(v.get("not") or np.zeros((1, PARTS * BANDS)), np.float32)
        yes, no = (float(np.max(x @ piece)) for x in v["np"])
        return yes if yes > no else 0.0

    def named(self, name: str) -> str | None:
        return next((k for k in self.known if k.lower() == name.strip().lower()), None)

    def learn(self, name: str, seconds: float = 8, wrong: bool = False) -> str:
        """Learns the sound that stood out most in the last seconds, or adds it as one more example. Keeps only numbers about it, not the sound.
        wrong: it was not that sound, although it was taken for it."""
        import numpy as np
        old = self.named(name)
        if wrong and not old:
            raise ValueError(f"No sound called {name} has been learned.")
        name = old or name.strip()
        with self._lock:
            n = min(int(max(1, min(seconds, 50)) * SECOND), self.steps)
            over = self._recent(self.over, n).copy()
            over[self._recent(self.own, n)] = 0
            e = np.convolve(over.mean(axis=1), np.ones(5) / 5, "same") if n > 20 else np.zeros(1)
            top = int(np.argmax(e))
            if e[top] < 1.5:
                raise ValueError("Nothing stood out in that time. Let it play again and learn it right after.")
            a = b = top
            gap = 0
            while a > 0 and top - a < 2 * SECOND and gap < 8:
                a -= 1
                gap = 0 if e[a] > 0.35 * e[top] else gap + 1
            a, gap = a + gap, 0
            while b < n - 1 and b - top < 2 * SECOND and gap < 8:
                b += 1
                gap = 0 if e[b] > 0.35 * e[top] else gap + 1
            b -= gap
            if b - a < POOL * PARTS:  # a short sound comes with a little of what is around it
                a = max(0, b - POOL * PARTS)
            chunks = self._pieces(over[a:b + 1])
            chunks = chunks[chunks.any(axis=1)]
            if not len(chunks):
                raise ValueError("That sound was too short to learn. Let it play again.")
            whole = self._recent(self.over, KEEP)
            start = len(whole) - n + a
            # the seconds before it are left out, because they are often its own quiet beginning
            others = np.concatenate([self._pieces(whole[:max(0, start - 140)]), self._pieces(whole[start + (b - a) + 60:])])
            like = float((others @ chunks.T).max()) if len(others) else 0.0
            new = np.round(chunks, 3).tolist()
            if wrong:
                self.known[name] = {**self.known[name], "not": [*self.known[name].get("not", []), *new][-120:]}
                self.known[name].pop("np", None)
                self.active.pop(name, None)
                self._save()
                return f"Noted that this was not {name}."
            before = self.known.get(name, {})
            self.known[name] = {**before, "chunks": [*before.get("chunks", []), *new][-120:], "seconds": round((b - a) / SECOND, 1),
                                "least": round(min(0.92, max(before.get("least", 0), 0.82 if len(new) > 8 else 0.76, like + 0.04)), 3)}
            self.known[name].pop("np", None)
            self.active[name] = self.clock()
            self._save()
        return f"Learned {name}: {(b - a) / SECOND:.1f} seconds, {self._sort(over[a:b + 1])}." + (" It is a lot like other sounds here, so it can be mistaken." if like > 0.87 else "")

    def forget(self, name: str) -> bool:
        hit = self.named(name)
        if hit is None:
            return False
        del self.known[hit]
        self.active.pop(hit, None)
        self._save()
        return True

    def _save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps({k: {x: y for x, y in v.items() if x != "np"} for k, v in self.known.items()}), "utf-8")
        tmp.replace(self.file)

    # what it is like -----------------------------------------------------------
    BAND = {"low": slice(0, 9), "mid": slice(9, 19), "high": slice(19, BANDS), "any": slice(0, BANDS)}

    def loud(self, band: str = "any", seconds: float = 0.1, ago: float = 0.0) -> int:
        import numpy as np
        n, back = max(1, int(seconds * SECOND)), int(ago * SECOND)
        if band == "any":
            v = self._recent(self.level, n, back)
        else:
            v = 10 * np.log10((10 ** (self._recent(self.bands, n, back)[:, self.BAND[band]] / 10)).sum(axis=1) + 1e-12)
        return percent(float(v.mean())) if len(v) else 0

    def true(self, c: dict[str, Any]) -> bool:
        """Whether a condition holds right now."""
        if name := (c.get("name") or "").lower():
            if not any(k.lower() == name and self.clock() - t < 0.4 for k, t in self.active.items()):
                return False
        band = c.get("band") or "any"
        if c.get("louder_than") is not None and self.loud(band) <= c["louder_than"]:
            return False
        if c.get("rising") and not (self.loud(band, 0.25) - self.loud(band, 0.3, 1.0) >= 8 and self.loud(band) > 15):
            return False
        if side := c.get("side"):
            v = self._recent(self.side, 8)
            m = float(v.mean()) if len(v) else 0.0
            if not (m < -0.12 if side == "left" else m > 0.12):
                return False
        return True

    def check(self, c: dict[str, Any]) -> None:
        if not any(c.get(k) not in (None, "", False) for k in ("name", "louder_than", "rising", "side")):
            raise ValueError("A sound condition needs a name, louder_than, rising or side.")
        if c.get("name") and c["name"].lower() not in (k.lower() for k in self.known):
            raise ValueError(f"No sound called {c['name']} has been learned. Known: {', '.join(self.known) or 'none'}. Use louder_than, band or rising, or learn it when it plays.")

    def _sort(self, over: Any) -> str:
        share = [float(over[:, self.BAND[b]].sum()) for b in ("low", "mid", "high")]
        total = sum(share) or 1
        low, mid, high = (s / total for s in share)
        return "a low rumble" if low > 0.55 else "high and sharp, like a hiss or a whistle" if high > 0.5 else "in the middle, like a voice" if mid > 0.5 else "a mix of low and high, like a roar or a crash"

    def about(self, seconds: float = 3.0, name: bool = True) -> str:
        """The last seconds in words."""
        import numpy as np
        n = int(seconds * SECOND)
        level = self._recent(self.level, n)
        if not len(level) or level.max() < -58:
            return "Silent."
        now, then = self.loud("any", min(0.4, seconds / 3)), self.loud("any", min(0.4, seconds / 3), seconds * 0.7)
        bits = [f"Loudness {now} of 100" + (", getting louder" if now - then >= 6 else ", getting quieter" if then - now >= 6 else "")]
        over = self._recent(self.over, n)
        if over.mean() > 0.8:
            bits.append("what stands out is " + self._sort(over))
        v = self._recent(self.side, n)
        lean = float(np.average(v, weights=10 ** (level / 20)))
        if abs(lean) > 0.12:
            bits.append("more from the " + ("right" if lean > 0 else "left"))
        heard = [k for k, t in self.active.items() if self.clock() - t < seconds]
        if name and heard:
            bits.append("recognized: " + ", ".join(heard))
        return "; ".join(bits) + "."

    def words_in(self, seconds: float) -> Any:
        """The last seconds at 16 kHz, for the speech model."""
        import numpy as np
        with self._lock:
            x = np.concatenate(self._raw)[-int(seconds * RATE):] if self._raw else np.zeros(0, np.float32)
        x = np.convolve(x, np.ones(3, np.float32) / 3, "same")[::3] if len(x) > 3 else x
        top = float(np.abs(x).max()) if len(x) else 0
        return (x * min(20.0, 0.6 / top)).astype(np.float32) if top > 1e-4 else np.zeros(0, np.float32)

    def picture(self, seconds: float) -> dict[str, Any]:
        """The sound as a picture, for an AI that can see but not hear."""
        import numpy as np
        from PIL import Image, ImageDraw
        v = np.clip((self._recent(self.bands, int(seconds * SECOND)) + 70) / 60, 0, 1)
        h, w = 252, 640
        img = Image.fromarray((np.flipud(v.T) * 255).astype(np.uint8), "L").resize((w, h), Image.Resampling.BILINEAR)
        out = Image.new("L", (w + 60, h + 24), 0)
        out.paste(img, (60, 0))
        d = ImageDraw.Draw(out)
        for i, t in ((0, "60 Hz"), (9, "310 Hz"), (19, "1.9 kHz"), (27, "8 kHz")):
            d.text((4, h - 9 * i - 12), t, 200)
        d.text((60, h + 6), f"{seconds:.0f} s ago", 200)
        d.text((w + 34, h + 6), "now", 200)
        buf = io.BytesIO()
        out.save(buf, "PNG")
        return {"type": "image", "media_type": "image/png", "data": base64.b64encode(buf.getvalue()).decode()}
