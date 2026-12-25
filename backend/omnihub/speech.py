"""OmniHub's own voices for Omni Agent. They are made on this computer, so nothing that is said leaves it."""
from __future__ import annotations

import asyncio
import hashlib
import io
import re
import tarfile
import threading
import time
import wave
from pathlib import Path
from typing import Any

import httpx
import numpy as np

SOURCE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
ARCHIVE = ("kokoro-en-v0_19.tar.bz2", 319_625_534, "912804855a04745fa77a30be545b3f9a5d15c4d66db00b88cbcd4921df605ac7")
LEXICON = ("lexicon-en-us.txt", 6_305_773, "8b67ae549a465eee78f92ecb74644ad90c3c58ce65f19c68baf85878a10ef73a")
FILES = {"lexicon-en-us.txt": 6305773, "voices.bin": 5755904, "tokens.txt": 1078, "model.onnx": 345555491}
SHAPE = (11, 511, 256)
BLENDS = {"george": 9, "lewis": 10, "michael": 6, "bella": 1, "sky": 4}  # the voices of the model that ours are made from
# Characters of our own, not copies of anybody: how it sounds, how it moves, how strongly it moves, how fast it talks, and its place in the file
MADE: dict[str, tuple[dict[str, float], dict[str, float], float, float, int]] = {
    "omni:butler": ({"george": 0.6, "lewis": 0.4}, {"george": 1}, 1.15, 1.16, 0),
    "omni:diva": ({"michael": 0.8, "bella": 0.2}, {"sky": 1}, 1.6, 1.08, 1),
}
CHARACTER = {
    "omni:butler": """Your manner: the brilliant, unflappable British AI of a grand house. Calm, exact and quietly witty, with dry understatement, unfailingly polite and always one step ahead. An occasional "certainly", "very good" or "as you wish" suits you, \
but do not overdo it, and do not guess whether the user is a sir or a madam. It is a character of your own: do not quote films or claim to be somebody from one. Stay brief, and stay exact about facts.""",
    "omni:diva": """Your manner: a gloriously over-the-top, flamboyant, zesty movie diva, the fabulous best friend who steals every scene. Everything is a moment. You gasp, you gush, you serve playful sass and drama ("Oh, honey, YES", "We are SO doing this", "Iconic"), \
and you are warm, funny and endlessly on the user's side. The joke is your own theatrics, never anybody's sexuality, looks or background, and you never use slurs. Vary your phrases. Stay brief, stay exact about facts, and drop the act when something is serious or sad.""",
}
FORGET = 1800  # seconds without a word, after which the model leaves the memory

# How to say names that are not in the word list
SAID = {"netflix": "net flicks", "roblox": "row blocks", "youtube": "you tube", "spotify": "spotty fie", "whatsapp": "what's app", "tiktok": "tick tock",
        "github": "git hub", "chatgpt": "chat G P T", "google": "google", "gmail": "G mail", "minecraft": "mine craft", "fortnite": "fort night",
        "discord": "discord", "reddit": "read it", "ebay": "E bay", "paypal": "pay pal", "exe": "E X E", "pc": "P C", "wifi": "why fie", "wi-fi": "why fie",
        "app": "app", "url": "U R L", "ok": "okay", "vs": "versus", "etc": "et cetera", "mr": "mister", "mrs": "missus", "dr": "doctor", "st": "street",
        "km": "kilometers", "kg": "kilograms", "mb": "megabytes", "gb": "gigabytes", "tb": "terabytes", "fps": "frames a second", "ghz": "giga hurts", "per": "purr"}
ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()
ORDER = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}


def number(n: int) -> str:
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + (" " + ONES[n % 10] if n % 10 else "")
    if n < 1000:
        return ONES[n // 100] + " hundred" + (" " + number(n % 100) if n % 100 else "")
    for size, name in ((10 ** 12, "trillion"), (10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand")):
        if n >= size:
            if n >= 10 ** 15:
                return " ".join(ONES[int(d)] for d in str(n))
            return number(n // size) + " " + name + (" " + number(n % size) if n % size else "")
    return ""


def _amount(text: str) -> str:
    whole, _, part = text.replace(",", "").partition(".")
    return number(int(whole or 0)) + (" point " + " ".join(ONES[int(d)] for d in part) if part else "")


def _nth(n: int) -> str:
    head, _, last = number(n).rpartition(" ")
    last = ORDER.get(last) or (last[:-1] + "ieth" if last.endswith("y") else last + "th")
    return f"{head} {last}".strip()


def _money(m) -> str:
    kind = {"$": ("dollar", "cent"), "€": ("euro", "cent"), "£": ("pound", "penny")}[m.group(1)]
    whole, _, part = m.group(2).replace(",", "").partition(".")
    if m.group(3):  # $2.5 million
        return f"{_amount(m.group(2))} {m.group(3)} {kind[0]}s"
    said = f"{number(int(whole))} {kind[0]}" + ("" if int(whole) == 1 else "s")
    cents = int(part.ljust(2, "0")[:2]) if part else 0
    return said + (f" and {number(cents)} " + (kind[1] if cents == 1 else "pence" if kind[1] == "penny" else "cents") if cents else "")


def _clock(m) -> str:
    hour, minute = int(m.group(1)), int(m.group(2))
    said = number(hour) + ("" if not minute else " oh " + number(minute) if minute < 10 else " " + number(minute))
    half = (m.group(3) or "").lower().replace(".", "")
    return said + (" " + " ".join(half.upper()) if half else " o'clock" if not minute else "")


def _year(m) -> str:
    """Four digits, as in years, screen sizes and names of graphics cards: fifty ninety."""
    n = int(m.group())
    if n % 1000 < 10:
        return number(n)
    return number(n // 100) + " " + ("hundred" if not n % 100 else "oh " + number(n % 100) if n % 100 < 10 else number(n % 100))


def plain(text: str) -> str:
    """Without Markdown, addresses and pictures, which nobody wants to hear."""
    text = re.sub(r"```.*?(```|$)", " ", text, flags=re.S)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://(?:www\.)?([^\s/]+)\S*", r"\1", text)
    text = re.sub(r"(?m)^\s*(?:[-*•]|\d+\.|#+)\s+", "", text)
    return re.sub(r"[*_`#>|~]", "", text)


def in_words(text: str) -> str:
    """Digits and signs as a person says them."""
    text = plain(text).replace("’", "'").replace("…", ". ").replace("—", ", ").replace("–", " to " if re.search(r"\d–\d", text) else ", ")
    text = re.sub(r"([$€£])(\d[\d,]*(?:\.\d+)?)(?: (million|billion|thousand))?", _money, text)
    text = re.sub(r"\b(\d{1,2}):(\d\d)\b ?([ap]\.?m\b\.?)?", _clock, text, flags=re.I)
    text = re.sub(r"(\d) ?([ap])\.?m\b\.?", lambda m: f"{m.group(1)} {m.group(2).upper()} M", text, flags=re.I)
    text = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", lambda m: _nth(int(m.group(1))), text)
    text = re.sub(r"(\d) ?%", r"\1 percent", text)
    text = re.sub(r"° ?[CF]?\b", " degrees ", text).replace("°", " degrees ")
    text = re.sub(r"(\d) ?[x×] ?(\d)", r"\1 by \2", text)
    text = re.sub(r"(?<![\d.,])[1-9]\d{3}(?![\d,]|\.\d)", _year, text)
    text = re.sub(r"(?<![\w.])-(\d)", r"minus \1", text)
    text = re.sub(r"\d[\d,]*(?:\.\d+)?", lambda m: " " + _amount(m.group()) + " ", text)
    for sign, word in (("&", " and "), ("+", " plus "), ("=", " equals "), ("@", " at "), ("/", " "), ("\\", " ")):
        text = text.replace(sign, word)
    text = re.sub(r"(?<=\w)\.(?=\w)", " dot ", text)
    return " ".join(re.sub(r"\s+([.,!?;:])", r"\1", text).split())


def sayable(text: str, known) -> str:
    """The same with every word that the voice does not know replaced by ones it does, since it would skip them without a sound."""
    def pieces(word: str) -> list[str] | None:
        """An unknown word as a row of known ones: livestreamer, live streamer."""
        best: list = [None] * (len(word) + 1)
        best[0] = []
        for end in range(2, len(word) + 1):
            for start in range(0, end - 1):
                if best[start] is not None and word[start:end] in known and (end - start > 2 or len(word) < 6):
                    row = best[start] + [word[start:end]]
                    if best[end] is None or len(row) < len(best[end]):
                        best[end] = row
        return best[-1]

    def one(m) -> str:
        word, low = m.group(), m.group().lower()
        if low in SAID:
            return SAID[low]
        if low in known:
            return word
        if "-" in word:
            return " ".join(one(p) for p in re.finditer(r"[A-Za-z']+", word))
        if low.endswith("'s"):
            owner = re.sub(r"[A-Za-z']+", one, word[:-2])
            return owner if owner.endswith("s") else owner + "s"
        parts = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", word)
        if len(parts) > 1:
            return " ".join(re.sub(r"[A-Za-z]+", one, p) for p in parts)
        if word.isupper() and len(word) < 6 or len(word) < 4 or not re.search("[aeiouy]", low):
            return " ".join(word.upper())
        if low.endswith("s") and low[:-1] in known:
            return low
        found = pieces(low)
        if found:
            return " ".join(found)
        for end in range(len(low), 1, -1):  # the longest start that is a word, then the rest
            if low[:end] in known:
                rest = low[end:]
                return low[:end] + " " + (re.sub(r"[a-z]+", one, rest) if len(rest) > 2 else " ".join(rest.upper()))
        return " ".join(word.upper())
    return re.sub(r"[A-Za-z][A-Za-z'-]*", one, in_words(text))


def in_the_walls(samples, rate: int):
    """The clean sound of a voice that a house has built in: no rumble, clear consonants, a faint twin and a small bright room."""
    x = np.concatenate([np.asarray(samples, "float32"), np.zeros(rate // 8, "float32")])
    n, t = len(x), np.arange(len(x))
    f = np.maximum(np.fft.rfftfreq(n, 1 / rate), 1)
    curve = (1 - 0.35 * np.exp(-((f - 320) / 160) ** 2)) * (1 + 0.75 * np.exp(-(np.log2(f / 3400) / 0.7) ** 2)) / (1 + (110 / f) ** 4)
    clear = np.fft.irfft(np.fft.rfft(x) * curve, n)
    twin = np.interp(t - (0.011 + 0.0012 * np.sin(2 * np.pi * 0.6 * t / rate)) * rate, t, clear, left=0)
    length = int(0.22 * rate)
    room = np.random.default_rng(7).normal(size=length) * np.exp(-np.arange(length) / (0.045 * rate))
    room[:int(0.012 * rate)] = 0
    room /= np.sqrt((room ** 2).sum())
    size = n + length
    return clear + 0.22 * twin + 0.12 * np.fft.irfft(np.fft.rfft(clear, size) * np.fft.rfft(room, size), size)[:n]


class Mouth:
    def __init__(self, data: Path):
        self.folder = data / "voice" / "speak"
        self.share: float | None = None  # how much of the download is done
        self.error = ""
        self._lock = threading.Lock()
        self._engine: tuple[Any, set[str]] | None = None
        self._used = 0.0

    def ready(self) -> bool:
        return all((f := self.folder / n).is_file() and f.stat().st_size == size for n, size in FILES.items())

    def public(self) -> dict[str, Any]:
        return {"ready": self.ready(), "share": self.share, "size": ARCHIVE[1] + LEXICON[1], "error": self.error}

    # getting it -----------------------------------------------------------
    async def get(self, progress: Any) -> None:
        """Downloads the voices once. The files must be exactly the ones OmniHub was tested with."""
        if self.share is not None:
            return
        self.share, self.error = 0.0, ""
        part, total, before, told = self.folder / "download.part", ARCHIVE[1] + LEXICON[1], 0, 0.0
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            async with httpx.AsyncClient(follow_redirects=True, timeout=60) as web:
                for name, size, sha in (LEXICON, ARCHIVE):
                    digest, done = hashlib.sha256(), 0
                    async with web.stream("GET", SOURCE + name) as r:
                        r.raise_for_status()
                        with part.open("wb") as f:
                            async for chunk in r.aiter_bytes(1 << 18):
                                await asyncio.to_thread(f.write, chunk)
                                digest.update(chunk)
                                done += len(chunk)
                                if time.monotonic() - told > 0.4:
                                    told = time.monotonic()
                                    self.share = (before + done) / total * 0.94
                                    progress()
                    if digest.hexdigest() != sha:
                        raise RuntimeError("the download was damaged")
                    before += size
                    await asyncio.to_thread(self._place, part, name)
        except (httpx.HTTPError, OSError, RuntimeError, tarfile.TarError) as e:
            self.error = f"The voices could not be downloaded: {e or 'no connection'}. Try again."
        finally:
            self.share = None
            part.unlink(missing_ok=True)

    def _place(self, part: Path, name: str) -> None:
        if name in FILES:
            part.replace(self.folder / name)
            return
        with tarfile.open(part, "r:bz2") as z:
            for m in z:
                file = Path(m.name).name
                if m.isfile() and file in FILES and (src := z.extractfile(m)):
                    new = self.folder / (file + ".new")
                    with new.open("wb") as out:
                        while chunk := src.read(1 << 22):
                            out.write(chunk)
                    new.replace(self.folder / file)

    # speaking ---------------------------------------------------------------
    def _cast(self) -> Path:
        """The model's voices, with ours in place of the first two."""
        file = self.folder / "voices-omni-1.bin"
        if not (file.is_file() and file.stat().st_size == FILES["voices.bin"]):
            plain_ones = np.fromfile(self.folder / "voices.bin", dtype="float32").reshape(SHAPE)
            blend = lambda parts: sum(share * plain_ones[BLENDS[n]] for n, share in parts.items())
            usual, out = plain_ones.mean(0), plain_ones.copy()
            for sound, moves, strength, _, at in MADE.values():
                mine = np.array(blend(sound))
                mine[:, 128:] = (usual + strength * (blend(moves) - usual))[:, 128:]  # the second half of a style is its melody
                out[at] = mine
            new = file.with_suffix(".new")
            out.astype("float32").tofile(new)
            new.replace(file)
        return file

    def _load(self) -> tuple[Any, set[str]]:
        self._used = time.monotonic()
        if self._engine is None:
            if not self.ready():
                raise LookupError("This voice has not been downloaded yet.")
            import sherpa_onnx as so
            at = lambda n: str(self.folder / n)
            model = so.OfflineTtsModelConfig(kokoro=so.OfflineTtsKokoroModelConfig(model=at("model.onnx"), voices=str(self._cast()), tokens=at("tokens.txt"), lexicon=at("lexicon-en-us.txt")), num_threads=4)
            with open(self.folder / "lexicon-en-us.txt", encoding="utf-8") as f:
                known = {w.strip().lower() for w, bar, _ in (line.partition("||") for line in f) if bar and " " not in w.strip()}
            self._engine = so.OfflineTts(so.OfflineTtsConfig(model=model)), known
            self._rest(FORGET)
        return self._engine

    def _rest(self, wait: float) -> None:
        t = threading.Timer(wait, self._forget)
        t.daemon = True
        t.start()

    def _forget(self) -> None:
        with self._lock:
            left = self._used + FORGET - time.monotonic()
            if left <= 1:
                self._engine = None
                return
        self._rest(left)

    def warm(self) -> None:
        with self._lock:
            self._load()

    def say(self, text: str, who: str, rate: float = 1.0) -> bytes:
        """One stretch of speech as a sound file."""
        if who not in MADE:
            raise LookupError("There is no such voice.")
        with self._lock:
            tts, known = self._load()
            words = sayable(text, known)
            if not re.search(r"[A-Za-z]", words):
                return b""
            made = tts.generate(words, sid=MADE[who][4], speed=MADE[who][3] * min(max(rate, 0.5), 2.0))
            samples, hz = np.asarray(made.samples, "float32"), tts.sample_rate
        if not len(samples):
            return b""
        if who == "omni:butler":
            samples = in_the_walls(samples, hz)
        peak = float(np.abs(samples).max())
        pcm = np.clip(samples * 32000 * min(2.2, 0.62 / max(peak, 0.02)), -32000, 32000).astype("<i2")
        out = io.BytesIO()
        with wave.open(out, "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(hz)
            f.writeframes(pcm.tobytes())
        return out.getvalue()
