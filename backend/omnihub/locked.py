"""Everything that leaves this PC for the person's own cloud, or as a backup file, is locked first. Only their passphrase opens it.
The Android app does the same (android/.../Locked.java), so both can read each other's data."""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import unicodedata
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ROUNDS = 600_000  # OWASP's number for PBKDF2 with SHA-256
SHORTEST = 10


class Wrong(ValueError):
    """The passphrase does not fit, or somebody changed the data."""


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def derive(words: str, salt: bytes, rounds: int = ROUNDS) -> bytes:
    if not 100_000 <= rounds <= 10_000_000:
        raise Wrong("This data was not made by OmniHub.")
    text = base64.b64encode(unicodedata.normalize("NFKC", words.strip()).encode())
    return hashlib.pbkdf2_hmac("sha256", text, salt, rounds, 32)


def seal(key: bytes, text: str, about: str) -> str:
    """about: what this is. It is not secret, but it cannot be swapped with that of another piece."""
    nonce = os.urandom(12)
    return b64(nonce + AESGCM(key).encrypt(nonce, gzip.compress(text.encode()), about.encode()))


def unseal(key: bytes, data: str, about: str) -> str:
    raw = base64.b64decode(data)
    try:
        return gzip.decompress(AESGCM(key).decrypt(raw[:12], raw[12:], about.encode())).decode()
    except (InvalidTag, ValueError) as e:
        raise Wrong("This data could not be opened.") from e


def new_lock(words: str, key: bytes | None = None) -> tuple[bytes, dict[str, Any]]:
    """A random key for the data, and the same key locked with the passphrase. That way the passphrase can change without locking everything again."""
    if len(words.strip()) < SHORTEST:
        raise ValueError(f"Use at least {SHORTEST} characters. A few words you can remember are best.")
    key, salt = key or os.urandom(32), os.urandom(16)
    return key, {"v": 1, "id": os.urandom(8).hex(), "salt": b64(salt), "rounds": ROUNDS, "key": seal(derive(words, salt), b64(key), "key")}


def open_lock(words: str, lock: dict[str, Any]) -> bytes:
    try:
        return base64.b64decode(unseal(derive(words, base64.b64decode(lock["salt"]), int(lock["rounds"])), lock["key"], "key"))
    except Wrong as e:
        raise Wrong("That passphrase does not fit.") from e
    except (KeyError, TypeError, ValueError) as e:
        raise Wrong("This data was not made by OmniHub.") from e


def pack(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
