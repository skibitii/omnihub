"""Turns speech into text on this computer. The sound is never saved and never sent anywhere."""
from __future__ import annotations

import asyncio
import hashlib
import re
import tarfile
import threading
import time
import unicodedata
from collections import deque
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import httpx

RATE, WINDOW = 16000, 512
BUILT_IN = Path(__file__).resolve().parent.parent / "voice"
SOURCE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
# English comes with OmniHub. The other one is downloaded when somebody chooses it.
PACKS: dict[str, dict[str, Any]] = {
    "en": {"name": "English", "size": 0},
    "eu": {"name": "25 European languages", "size": 488_251_891, "file": "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8", "sha256": "a2bc508667e1016024d4a335627c1f3d866a0b9e70a2279fed299b18e756e3d1"},
}
HELLO = {"hey", "hi", "hello", "hallo", "ok", "okay", "yo", "hay", "hei", "oye", "hola", "salut", "ciao", "a", "eh", "and", "so", "um", "uh"}
# A sentence that stops on one of these is not finished: the speaker is thinking.
OPEN_END = {"and", "the", "to", "a", "an", "with", "for", "of", "my", "um", "uh", "but", "so", "because", "then", "or", "in", "on", "at", "from", "about", "called", "is", "wait", "actually", "like", "into", "if",
            "basically", "which", "while", "until", "than", "as", "by", "we", "i", "they", "its", "im", "want", "need", "make", "just", "also", "your", "our", "their", "his", "her", "every", "maybe", "gonna", "wanna", "plus", "without", "between"}
WHOLE = {"like this", "like that", "im in", "log in", "sign in", "what is it", "where is it", "who is it", "come on", "zoom in"}
SIDE = {"after", "before", "when", "whenever", "once", "if", "while", "because", "since", "until", "unless", "although", "as"}  # "after we get that working" waits for its main part
STOP = {"stop", "cancel", "quit", "enough", "hey stop", "stop it", "stop that", "stop now", "please stop"}  # anybody may say this
SAME_VOICE = 0.5     # two recordings of one person are usually above 0.6, of two people below 0.35
SURELY = 0.58        # sure enough to learn from it
CALLS = 5            # so many times one voice has to call the name before it is taken for the owner's
PC_SOUND = 0.56      # measured with made-up voices: the PC's own sound is nearly always above 0.57 after a room and an echo filter, other speech below 0.53
NOISE = {"uh", "um", "hmm", "hm", "mm", "mhm", "ah", "oh", "huh", "er"}


def words(text: str) -> list[str]:
    plain = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    return re.findall(r"\w+", plain.replace("'", "").replace("’", ""))


def called(text: str, names: list[str]) -> str | None:
    """What was said after the name, or None if the name was not called. "Hey Jarvis, open Steam" gives "open Steam"."""
    spoken = [(m.group(), m.end()) for m in re.finditer(r"[\w'’]+", text)]
    plain = ["".join(words(w)) for w, _ in spoken]
    best: tuple[float, int] | None = None
    for name in names:
        want = words(name)
        if not want:
            continue
        for start in range(min(3, len(plain))):
            if any(w not in HELLO for w in plain[:start]):
                break
            for n in range(max(1, len(want) - 1), len(want) + 2):
                if start + n > len(plain):
                    break
                score = SequenceMatcher(None, "".join(plain[start:start + n]), "".join(want)).ratio()
                # a greeting in front makes it likely that the name follows, so it may be heard less exactly
                if score >= (0.75 if start else 0.86) and (best is None or (score, spoken[start + n - 1][1]) > best):
                    best = (score, spoken[start + n - 1][1])
    return text[best[1]:].lstrip(" ,.!?;:-") if best else None


def tidy(text: str) -> str:
    """Speech models sometimes get stuck and say the same thing again and again."""
    return re.sub(r"(\b[\w'’]+(?:[ ,.!?]+[\w'’]+){2,}?[,.!?]*)(?:\s+\1){1,}", r"\1", text, flags=re.I).strip()


def patience(text: str, seconds: float) -> float:
    """How much longer to wait after a pause, because the speaker is only thinking. Short, complete wishes never wait."""
    w = words(text)
    if len(w) < 2 or " ".join(w[-3:]) in WHOLE or " ".join(w[-2:]) in WHOLE:
        return 0.0
    if w[-1] in OPEN_END or text.rstrip().endswith((",", "-", ":", "...", "\u2026")):
        return 1.8
    first = next((x for x in w if x not in HELLO and x not in ("then", "but", "well")), "")
    body = re.sub(rf"(?i)^\W*(?:(?:{'|'.join(HELLO)})\b\W*)+", "", text)  # the comma of "Hey, once this is done" is not the one that counts
    if first in SIDE and "," not in body and len(w) < 12 and not text.rstrip().endswith("?"):
        return 1.6
    return 1.1 if seconds > 7 else 0.6 if seconds > 4 else 0.0


class Ears:
    """The speech model, shared by every microphone in use. It loads when it is first needed."""

    def __init__(self, data: Path):
        self.folder = data / "voice"
        self._lock = threading.Lock()
        self._loaded: tuple[str, Any] | None = None
        self.getting: dict[str, float] = {}
        self._speaker: Any = None
        self._me: Any = None
        self.ignored = 0  # voices that were not the owner's, since the start
        self._near: list[float] = []

    # whose voice it is ---------------------------------------------------
    @property
    def me(self) -> Path:
        """What the owner's voice is like, as 512 numbers. The sound itself is not kept, and this stays on the computer."""
        return self.folder / "my-voice.npy"

    @property
    def callers(self) -> Path:
        """The voices that called the name lately, in the same numbers, until it is clear which one is the owner's."""
        return self.folder / "callers.npy"

    def _numbers(self, file: Path) -> Any:
        import numpy as np
        try:
            return np.load(file, allow_pickle=False)
        except (OSError, ValueError):
            return None

    def _keep(self, file: Path, v: Any) -> None:
        import numpy as np
        self.folder.mkdir(parents=True, exist_ok=True)
        np.save(file, v, allow_pickle=False)

    def knows(self) -> dict[str, Any]:
        c = None if self.me.is_file() else self._numbers(self.callers)
        alike = 0 if c is None or not len(c) else int((c @ c.T >= SURELY).sum(axis=1).max())
        return {"known": self.me.is_file(), "calls": min(alike, CALLS), "needed": CALLS, "ignored": self.ignored}

    def print(self, samples: Any) -> Any:
        import numpy as np
        import sherpa_onnx as so
        with self._lock:
            if self._speaker is None:
                self._speaker = so.SpeakerEmbeddingExtractor(so.SpeakerEmbeddingExtractorConfig(model=str(BUILT_IN / "speaker.onnx"), num_threads=2))
            s = self._speaker.create_stream()
            s.accept_waveform(RATE, samples)
            s.input_finished()
            v = np.array(self._speaker.compute(s), np.float32)
        return v / (np.linalg.norm(v) or 1)

    def learn(self, prints: list[Any]) -> None:
        import numpy as np
        self._me = np.sum(prints, axis=0)  # the longer this gets, the less one more sentence changes it
        self._keep(self.me, self._me)
        self.callers.unlink(missing_ok=True)

    def forget(self) -> None:
        self.me.unlink(missing_ok=True)
        self.callers.unlink(missing_ok=True)
        self._me, self.ignored, self._near = None, 0, []

    def like_me(self, v: Any) -> float | None:
        """How much it sounds like the owner, or None when nobody has been learned."""
        import numpy as np
        if self._me is None and (me := self._numbers(self.me)) is not None:
            self._me = me
        return None if self._me is None else float(v @ self._me / (np.linalg.norm(self._me) or 1))

    def allow(self, v: Any, seconds: float, called: bool, clock: Any = time.monotonic) -> bool:
        """Is this the owner? With a cold, or on a new microphone, the owner sounds a little different, so somebody who is nearly like them
        and keeps calling the name is let in."""
        like = self.like_me(v)
        if like is None or like >= SAME_VOICE - (0.1 if seconds < 1.2 else 0):  # a short word says less about a voice
            return True
        if called and like >= SAME_VOICE - 0.15:
            self._near = [t for t in self._near if clock() - t < 90] + [clock()]
            if len(self._near) >= 3:
                self._near = []
                return True
        self.ignored += 1
        return False

    def notice(self, v: Any, called: bool) -> bool:
        """Learns a little from every sentence. True at the moment when it is clear whose voice the owner's is."""
        import numpy as np
        like = self.like_me(v)
        if like is not None:
            if like >= SURELY:  # voices change slowly, and so does this
                me = self._me + v
                self._me = me * min(1.0, 40 / np.linalg.norm(me))
                self._keep(self.me, self._me)
            return False
        if not called:
            return False
        old = self._numbers(self.callers)
        all_ = (np.vstack([old, v]) if old is not None and len(old) else v[None])[-30:]
        same = all_ @ v >= SURELY
        if same.sum() >= CALLS:
            self.learn(list(all_[same]))
            return True
        self._keep(self.callers, all_)
        return False

    def place(self, pack: str) -> Path:
        return BUILT_IN / "en" if pack == "en" else self.folder / PACKS[pack]["file"]

    def ready(self, pack: str) -> bool:
        return (self.place(pack) / "tokens.txt").is_file()

    def packs(self) -> list[dict[str, Any]]:
        return [{"id": k, "name": p["name"], "size": p["size"], "ready": self.ready(k), "share": self.getting.get(k)} for k, p in PACKS.items()]

    def load(self, pack: str) -> None:
        import sherpa_onnx as so
        with self._lock:
            if self._loaded and self._loaded[0] == pack:
                return
            d = self.place(pack)
            if not self.ready(pack):
                raise RuntimeError("This language has not been downloaded yet.")
            if pack == "en":
                model = so.OfflineRecognizer.from_moonshine_v2(str(d / "encoder_model.ort"), str(d / "decoder_model_merged.ort"), str(d / "tokens.txt"), num_threads=4)
            else:
                model = so.OfflineRecognizer.from_transducer(str(d / "encoder.int8.onnx"), str(d / "decoder.int8.onnx"), str(d / "joiner.int8.onnx"),
                                                             str(d / "tokens.txt"), num_threads=4, model_type="nemo_transducer")
            self._loaded = (pack, model)

    def hear(self, samples: Any) -> str:
        with self._lock:
            assert self._loaded
            stream = self._loaded[1].create_stream()
            stream.accept_waveform(RATE, samples)
            self._loaded[1].decode_stream(stream)
            return tidy(stream.result.text)

    def detector(self, silence: float) -> Any:
        import sherpa_onnx as so
        c = so.VadModelConfig()
        c.silero_vad.model = str(BUILT_IN / "silero_vad.onnx")
        c.silero_vad.threshold = 0.5
        c.silero_vad.min_silence_duration = silence
        c.silero_vad.min_speech_duration = 0.2
        c.silero_vad.max_speech_duration = 25
        c.sample_rate = RATE
        return so.VoiceActivityDetector(c, buffer_size_in_seconds=60)

    async def get(self, pack: str, progress: Any) -> None:
        """Downloads a language. The file must be exactly the one OmniHub was tested with."""
        p = PACKS[pack]
        self.folder.mkdir(parents=True, exist_ok=True)
        part = self.folder / f"{p['file']}.part"
        digest, done, told = hashlib.sha256(), 0, 0.0
        self.getting[pack] = 0.0
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=60) as web, web.stream("GET", f"{SOURCE}{p['file']}.tar.bz2") as r:
                r.raise_for_status()
                with part.open("wb") as f:
                    async for chunk in r.aiter_bytes(1 << 18):
                        await asyncio.to_thread(f.write, chunk)
                        digest.update(chunk)
                        done += len(chunk)
                        if time.monotonic() - told > 0.4:
                            told = time.monotonic()
                            self.getting[pack] = done / p["size"] * 0.95
                            progress()
            if digest.hexdigest() != p["sha256"]:
                raise RuntimeError("The download was damaged. Try again.")
            await asyncio.to_thread(self._unpack, part)
        finally:
            self.getting.pop(pack, None)
            part.unlink(missing_ok=True)

    def _unpack(self, part: Path) -> None:
        with tarfile.open(part, "r:bz2") as z:  # tokens.txt marks a finished pack, so it is written last
            for m in sorted((m for m in z.getmembers() if "/test_wavs" not in m.name), key=lambda m: m.name.endswith("tokens.txt")):
                z.extract(m, self.folder, filter="data")


class Listener:
    """One microphone. feed() takes 16 kHz sound and returns what happened.

    mode "type" writes down everything. "talk" is for Omni Agent when it is open: everything is said to it.
    "name" is for when its box is closed: it only reacts to its name.
    """

    def __init__(self, ears: Ears, mode: str = "type", names: list[str] | None = None, detector: Any = None, clock: Any = time.monotonic):
        import numpy as np
        self.np, self.ears, self.mode, self.names, self.clock = np, ears, mode, names or [], clock
        self.vad = detector or ears.detector(0.65)
        self.rest = np.zeros(0, np.float32)
        self.before: deque[Any] = deque(maxlen=int(0.4 * RATE / WINDOW))
        self.live: list[Any] = []
        self.next_look = 0.0
        self.shown = ""
        self.awake = 0.0     # until then the name is not needed
        self.woke = False
        self.short = None if detector else ears.detector(0.25)  # notices a small pause
        self.complete: Any = lambda text: False  # is this a whole wish already?
        self.know_me = True      # learn the owner's voice, and once it is known, leave others alone
        self.played: Any = None  # tells how much of a sound came from this computer
        self.checked = False
        self.print: Any = None
        self.named = False       # its name was in what is being said
        self.kept: Any = None    # an unfinished sentence, waiting for the rest
        self.wait = 0
        self.shared: Any = lambda: ""  # another program that is listened to by the same microphone, such as a call or a dictation
        self.prints: list[Any] = []

    @property
    def by_name(self) -> bool:
        """Whether its name has to come first."""
        return self.mode == "name" or (self.mode == "talk" and bool(self.shared()))

    def feed(self, pcm: bytes) -> list[dict[str, Any]]:
        np, out = self.np, []
        self.rest = np.concatenate([self.rest, np.frombuffer(pcm, np.int16).astype(np.float32) / 32768])
        while len(self.rest) >= WINDOW:
            w, self.rest = self.rest[:WINDOW], self.rest[WINDOW:]
            self.vad.accept_waveform(w)
            if self.short:
                self.short.accept_waveform(w)
                while not self.short.empty():
                    self.short.pop()
            if self.vad.is_speech_detected():
                if not self.live:
                    self.live, self.next_look = list(self.before), 0.5
                    if self.kept is None:
                        self.shown, self.woke, self.checked, self.named = "", False, False, False
                    else:
                        self.live, self.kept, self.next_look = [*self.kept, *self.live], None, 0
                self.live.append(w)
                if len(self.live) * WINDOW > 28 * RATE:
                    out += self._end()
                elif self.short and self.mode != "type" and self.shown and not self.short.is_speech_detected() and self.complete(self.shown):
                    self.vad.reset()  # nothing more to wait for
                    out += self._end(self.shown)
            elif self.live:
                out += self._end()
            elif self.kept is not None:
                self.wait -= 1
                if self.wait <= 0:
                    self.live, self.kept = self.kept, None
                    out += self._end(patient=False)
            self.before.append(w)
        if self.live and (seconds := len(self.live) * WINDOW / RATE) >= self.next_look:
            t = time.monotonic()
            text = self.ears.hear(np.concatenate(self.live))
            if len(words(text)) <= 4.5 * seconds + 2:  # nobody talks faster than that
                out += self._look(text)
            self.next_look = seconds + max(0.35, 2 * (time.monotonic() - t))
        return out

    def _look(self, text: str) -> list[dict[str, Any]]:
        """A first idea of what is being said, while it is still being said."""
        if self.mode == "learn":
            return []
        if self.mode != "type" and not self.checked:
            sound = self.np.concatenate(self.live)
            known = self.know_me and self.ears.me.is_file()
            if known and len(sound) < 1.2 * RATE or not self._for_me(sound, text, known):
                return []
            self.checked = known
        if self.by_name and self.clock() >= self.awake and not self.woke:
            if (after := called(text, self.names)) is None:
                return []
            self.woke, self.shown, self.named = True, after, True
            return [{"type": "wake"}, {"type": "partial", "text": after}]
        if self.mode != "type":
            after = called(text, self.names)
            self.named |= after is not None
            text = text if after is None else after
        if not text or text == self.shown:
            return []
        self.shown = text
        return [{"type": "partial", "text": text}]

    def _for_me(self, sound: Any, text: str, early: bool | None = None) -> bool:
        """Is somebody talking to it, and not the television, a video, or its own voice from the loudspeakers?
        early: it is still being said. Then it only looks, and it is True when the owner's voice is known."""
        v = self.print = self.ears.print(sound) if self.know_me and early is not False else None
        like = None if v is None else self.ears.like_me(v)
        if self.played and (pc := self.played(sound)) >= PC_SOUND and (like is None or like < SURELY or pc > 0.85):
            return False
        if v is None:
            return True
        if early:
            return like is None or like >= SAME_VOICE
        return self.ears.allow(v, len(sound) / RATE, self.named or called(text, self.names) is not None, self.clock)

    def _end(self, known: str = "", patient: bool = True) -> list[dict[str, Any]]:
        pieces, self.live = self.live, []
        sound = self.np.concatenate(pieces)
        while not self.vad.empty():
            self.vad.pop()
        text = known or (self.ears.hear(sound) if float(self.np.sqrt((sound ** 2).mean())) > 0.0015 else "")
        if not (w := words(text)) or all(x in NOISE for x in w):
            return [{"type": "nothing"}] if self.shown or self.woke else []
        if self.mode == "learn":
            if len(sound) < 1.5 * RATE:
                return [{"type": "learning", "text": str(len(self.prints))}]
            self.prints.append(self.ears.print(sound))
            if len(self.prints) == 3:
                self.ears.learn(self.prints)
                self.prints = []
                return [{"type": "learned"}]
            return [{"type": "learning", "text": str(len(self.prints))}]
        self.print = None
        if self.mode != "type" and " ".join(w) not in STOP:
            if self.checked:
                self.print = self.ears.print(sound)
            elif not self._for_me(sound, text):
                return [{"type": "nothing"}] if self.shown or self.woke else []
        after = called(text, self.names) if self.mode != "type" else None
        alone = self.mode != "type" and self.by_name
        if alone and self.clock() >= self.awake and after is None and not (self.mode == "talk" and " ".join(w) in STOP):
            return [{"type": "nothing"}] if self.woke or self.shown else []
        if patient and self.short and len(sound) < 25 * RATE and (not known or w[-1] in OPEN_END):
            more = patience(text if after is None else after, len(sound) / RATE)
            if self.mode == "type":  # for a text field the pieces are put together anyway
                more = 1.6 if w[-1] in OPEN_END and len(w) > 1 else 0
            if more:
                self.kept, self.wait = pieces, int(more * RATE / WINDOW)
                return []
        if self.mode == "type":
            return [{"type": "said", "text": text}]
        out: list[dict[str, Any]] = [] if self.woke or self.mode == "talk" else [{"type": "wake"}]
        if self.print is not None and len(sound) > 0.9 * RATE and self.ears.notice(self.print, self.named or after is not None):
            out.append({"type": "known"})
        if after is not None and not words(after):  # only the name: what comes next is the request
            self.awake = self.clock() + 8
            return [*out, {"type": "name"}]
        self.awake = self.clock() + 6 if alone and self.mode == "talk" else 0.0  # a second sentence right after it needs no name
        return [*out, {"type": "said", "text": text if after is None else after}]
