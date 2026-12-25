"""Turns a web app folder into an installable Android app, without Java or the Android SDK.

template.apk is a small shell that shows assets/www in full screen (source in /android). This fills in the app's name,
package, version, icon, permissions and files, then signs the result (APK Signature Scheme v2, Android 8 and later).
"""
from __future__ import annotations

import datetime
import hashlib
import io
import json
import re
import struct
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from PIL import Image, ImageDraw, ImageFont

TEMPLATE = Path(__file__).with_name("template.apk")
EMOJI = ["seguiemj.ttf", "NotoColorEmoji.ttf", "Apple Color Emoji.ttc"]
SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv"}
MAX_BYTES = 200_000_000
PERMISSIONS = {
    "camera": ["CAMERA"], "microphone": ["RECORD_AUDIO", "MODIFY_AUDIO_SETTINGS"],
    "location": ["ACCESS_FINE_LOCATION", "ACCESS_COARSE_LOCATION"],
}
ORIENTATION = {"any": 0xFFFFFFFF, "portrait": 1, "landscape": 6}
PACKAGE = re.compile(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+")


@dataclass
class AppInfo:
    name: str
    package: str = ""
    version: str = "1.0"
    color: str = "#2b3a67"
    orientation: str = "any"
    permissions: list[str] = field(default_factory=list)
    icon: Path | None = None
    symbol: str = ""  # one letter or emoji
    pairing: bool = False  # only OmniHub's own app opens omnihub:// links

    def __post_init__(self) -> None:
        self.name = " ".join(self.name.split())[:50]
        if not self.name:
            raise ValueError("The app needs a name.")
        slug = re.sub(r"[^a-z0-9]+", "", self.name.lower()) or "app"
        self.package = self.package.strip() or f"app.made.{slug if slug[0].isalpha() else 'a' + slug}"
        if not PACKAGE.fullmatch(self.package):
            raise ValueError("The package must look like com.example.app, in small letters.")
        if self.orientation not in ORIENTATION:
            raise ValueError("The orientation must be any, portrait or landscape.")
        if bad := set(self.permissions) - set(PERMISSIONS):
            raise ValueError(f"Unknown permission: {', '.join(sorted(bad))}. Choose from {', '.join(PERMISSIONS)}.")
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", self.color):
            raise ValueError("The colour must look like #2b3a67.")


# Android's binary XML -----------------------------------------------------
class BinaryXml:
    POOL, START, END = 0x0001, 0x0102, 0x0103
    NONE = 0xFFFFFFFF

    def __init__(self, data: bytes):
        self.chunks: list[tuple[int, bytearray]] = []
        at = struct.unpack_from("<H", data, 2)[0]
        while at < len(data):
            kind, _, size = struct.unpack_from("<HHI", data, at)
            self.chunks.append((kind, bytearray(data[at:at + size])))
            at += size
        self.strings = self._strings(bytes(self.chunks.pop(0)[1]))

    @staticmethod
    def _strings(c: bytes) -> list[str]:
        count, _, flags, start, _ = struct.unpack_from("<IIIII", c, 8)
        out = []
        for i in range(count):
            p = start + struct.unpack_from("<I", c, 28 + 4 * i)[0]
            if flags & 0x100:  # UTF-8: length in characters, then length in bytes
                p += 2 if c[p] & 0x80 else 1
                n = c[p]
                p += 1
                if n & 0x80:
                    n = (n & 0x7F) << 8 | c[p]
                    p += 1
                out.append(c[p:p + n].decode("utf-8"))
            else:
                n = struct.unpack_from("<H", c, p)[0]
                p += 2
                if n & 0x8000:
                    n = (n & 0x7FFF) << 16 | struct.unpack_from("<H", c, p)[0]
                    p += 2
                out.append(c[p:p + 2 * n].decode("utf-16-le"))
        return out

    def _pool(self) -> bytes:
        offsets, body = [], bytearray()
        for s in self.strings:
            offsets.append(len(body))
            raw = s.encode("utf-16-le")
            body += struct.pack("<H", len(raw) // 2) + raw + b"\0\0"
        body += b"\0" * (-len(body) % 4)
        start = 28 + 4 * len(offsets)
        return struct.pack("<HHIIIIII", self.POOL, 28, start + len(body), len(offsets), 0, 0, start, 0) \
            + struct.pack(f"<{len(offsets)}I", *offsets) + bytes(body)

    def text(self, i: int) -> str:
        return "" if i == self.NONE else self.strings[i]

    def name(self, c: bytearray) -> str:
        return self.text(struct.unpack_from("<I", c, 20)[0])

    def attributes(self, c: bytearray) -> dict[str, tuple[int, int, int]]:
        """name -> (offset of the value, type, data)"""
        start, size, count = struct.unpack_from("<HHH", c, 24)
        out = {}
        for i in range(count):
            p = 16 + start + i * size
            _, name, _, _, _, kind, data = struct.unpack_from("<IIIHBBI", c, p)
            out[self.text(name)] = (p + 16, kind, data)
        return out

    def drop(self, wanted: Any) -> None:
        """Removes every element for which wanted(element, everything inside it) is true."""
        keep, i = [], 0
        while i < len(self.chunks):
            if self.chunks[i][0] == self.START:
                depth, j = 1, i
                while depth:
                    j += 1
                    depth += {self.START: 1, self.END: -1}.get(self.chunks[j][0], 0)
                if wanted(self.chunks[i][1], [c for k, c in self.chunks[i:j + 1] if k == self.START]):
                    i = j + 1
                    continue
            keep.append(self.chunks[i])
            i += 1
        self.chunks = keep

    def set_number(self, element: str, attribute: str, value: int) -> None:
        for kind, c in self.chunks:
            if kind == self.START and self.name(c) == element and (a := self.attributes(c).get(attribute)):
                struct.pack_into("<I", c, a[0], value)
                return
        raise RuntimeError(f"The app template has no {attribute}.")

    def build(self) -> bytes:
        body = self._pool() + b"".join(bytes(c) for _, c in self.chunks)
        return struct.pack("<HHI", 0x0003, 8, len(body) + 8) + body


def manifest(data: bytes, info: AppInfo, code: int) -> bytes:
    x = BinaryXml(data)
    swap = {"app.omnihub.template": info.package, "TEMPLATE_LABEL": info.name, "TEMPLATE_VERSION": info.version}
    if missing := set(swap) - set(x.strings):
        raise RuntimeError(f"The app template is damaged: {missing}")
    x.strings = [swap.get(s, s) for s in x.strings]
    allowed = {f"android.permission.{p}" for g in info.permissions for p in PERMISSIONS[g]}
    optional = {f"android.permission.{p}" for g in PERMISSIONS.values() for p in g}

    def extra(c: bytearray, within: list[bytearray]) -> bool:
        if x.name(c) == "uses-permission":
            name = x.text(x.attributes(c)["name"][2])
            return name in optional and name not in allowed
        return x.name(c) == "intent-filter" and not info.pairing and any(x.name(e) == "data" for e in within)
    x.drop(extra)
    x.set_number("manifest", "versionCode", code)
    x.set_number("activity", "screenOrientation", ORIENTATION[info.orientation])
    return x.build()


def emoji_font(name: str) -> ImageFont.FreeTypeFont | None:
    for size in (190, 160, 109):  # some emoji fonts hold pictures of one size only
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return None


def symbol(img: Image.Image, text: str, ink: str) -> None:
    """Draws a letter or an emoji in the middle, whatever its own proportions are."""
    fonts = [ImageFont.load_default(190)] if text.isascii() else [f for f in map(emoji_font, EMOJI) if f]
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    for font in fonts or [ImageFont.load_default(190)]:
        ImageDraw.Draw(layer).text((img.width / 2, img.height / 2), text[:8], fill=ink, anchor="mm", font=font, embedded_color=not text.isascii())
        if box := layer.getbbox():
            art = layer.crop(box)
            art.thumbnail((230, 230), Image.Resampling.LANCZOS)
            img.alpha_composite(art, ((img.width - art.width) // 2, (img.height - art.height) // 2))
            return


# icon ----------------------------------------------------------------------
def icons(info: AppInfo) -> dict[str, bytes]:
    """The two layers of an Android icon. Phones cut their own shape out of them, so the edges stay empty."""
    size, inner = 432, 288
    front = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    color = info.color
    if info.icon:
        art = Image.open(info.icon).convert("RGBA")
        art.thumbnail((inner, inner), Image.Resampling.LANCZOS)
        front.alpha_composite(art, ((size - art.width) // 2, (size - art.height) // 2))
        corner = art.getpixel((1, 1))
        if corner[3] > 250:
            color = "#%02x%02x%02x" % corner[:3]
    else:
        r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
        ink = "#18191c" if r * .3 + g * .59 + b * .11 > 150 else "#ffffff"
        symbol(front, info.symbol.strip() or info.name[0].upper(), ink)
    out = {}
    for name, img in (("icon_front", front), ("icon_back", Image.new("RGBA", (size, size), color))):
        buf = io.BytesIO()
        img.save(buf, "PNG")
        out[name] = buf.getvalue()
    return out


# signing -------------------------------------------------------------------
def new_key(name: str = "OmniHub app") -> str:
    """A key and its certificate as text. An app can only be updated by an app signed with the same one."""
    key = ec.generate_private_key(ec.SECP256R1())
    who = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.UTC)
    cert = (x509.CertificateBuilder().subject_name(who).issuer_name(who).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=365 * 40)).sign(key, hashes.SHA256()))
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return json.dumps({"key": pem.decode(), "cert": cert.public_bytes(serialization.Encoding.PEM).decode()})


def pack(*items: bytes) -> bytes:
    """Each item with its length in front, which is how the signature block stores everything."""
    return b"".join(struct.pack("<I", len(i)) + i for i in items)


def sign(data: bytes, secret: str) -> bytes:
    s = json.loads(secret)
    key = serialization.load_pem_private_key(s["key"].encode(), None)
    cert = x509.load_pem_x509_certificate(s["cert"].encode())
    end = data.rfind(b"PK\x05\x06")
    directory = struct.unpack_from("<I", data, end + 16)[0]
    parts = (data[:directory], data[directory:end], data[end:])
    digests = [hashlib.sha256(b"\xa5" + struct.pack("<I", len(c)) + c).digest()
               for p in parts for c in (p[i:i + 2**20] for i in range(0, len(p), 2**20))]
    digest = hashlib.sha256(b"\x5a" + struct.pack("<I", len(digests)) + b"".join(digests)).digest()
    algorithm = struct.pack("<I", 0x0201)  # ECDSA with SHA-256
    signed = pack(pack(algorithm + pack(digest)), pack(cert.public_bytes(serialization.Encoding.DER)), b"")
    signature = key.sign(signed, ec.ECDSA(hashes.SHA256()))
    public = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    block = pack(pack(pack(signed, pack(algorithm + pack(signature)), public)))
    pair = struct.pack("<QI", len(block) + 4, 0x7109871A) + block
    size = struct.pack("<Q", len(pair) + 24)
    whole = size + pair + size + b"APK Sig Block 42"
    tail = bytearray(parts[2])
    struct.pack_into("<I", tail, 16, directory + len(whole))
    return parts[0] + whole + parts[1] + bytes(tail)


# putting it together --------------------------------------------------------
def web_files(folder: Path) -> list[tuple[Path, str]]:
    if not (folder / "index.html").is_file():
        raise ValueError("That folder has no index.html. Put the app's start page there first.")
    root, out, total = folder.resolve(), [], 0
    for p in sorted(folder.rglob("*")):
        rel = p.relative_to(folder)
        if any(part in SKIP or part.startswith(".") for part in rel.parts) or not p.is_file() or p.suffix.lower() in (".apk", ".map"):
            continue
        if not p.resolve().is_relative_to(root):  # a link that leads out of the folder
            continue
        total += p.stat().st_size
        if total > MAX_BYTES:
            raise ValueError("The app is larger than 200 MB. Leave out files it does not need.")
        out.append((p, rel.as_posix()))
    return out


def build(folder: Path, info: AppInfo, secret: str, target: Path) -> int:
    files = web_files(folder)
    if info.icon is None and (folder / "icon.png").is_file():
        info.icon = folder / "icon.png"
    art = icons(info)
    buf = io.BytesIO()
    with zipfile.ZipFile(TEMPLATE) as src, zipfile.ZipFile(buf, "w", allowZip64=False) as z:
        def add(name: str, data: bytes, method: int = zipfile.ZIP_DEFLATED) -> None:
            item = zipfile.ZipInfo(name, (1981, 1, 1, 1, 1, 2))
            item.compress_type = method
            if method == zipfile.ZIP_STORED:  # Android reads these straight from the file, on a 4-byte boundary
                item.extra = b"\0" * (-(buf.tell() + 30 + len(name.encode())) % 4)
            z.writestr(item, data)
        for name in src.namelist():
            data = src.read(name)
            stem = Path(name).stem
            if name == "AndroidManifest.xml":
                data = manifest(data, info, int(time.time() // 60))
            elif name.startswith("res/drawable") and stem in art:
                data = art[stem]
            add(name, data, zipfile.ZIP_STORED if name == "resources.arsc" else zipfile.ZIP_DEFLATED)
        for path, name in files:
            add(f"assets/www/{name}", path.read_bytes())
    out = sign(buf.getvalue(), secret)
    tmp = target.with_suffix(".tmp")
    tmp.write_bytes(out)
    tmp.replace(target)
    return len(out)
