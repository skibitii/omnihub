"""Secrets live in the OS credential store (Windows Credential Manager) and nowhere else."""
from __future__ import annotations

import os
import json
from typing import Any

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

SERVICE = os.environ.get("OMNIHUB_VAULT") or "OmniHub"  # a separate test copy keeps its keys apart
CHUNK = 1000  # Windows Credential Manager allows 2560 bytes (UTF-16) per entry


class VaultError(RuntimeError):
    pass


class Vault:
    def __init__(self, service: str = SERVICE):
        self.service = service

    def _parts(self, name: str) -> int:
        head = keyring.get_password(self.service, name)
        return int(head[7:]) if head and head.startswith("\x00parts:") else 0

    def get(self, name: str) -> str | None:
        try:
            head = keyring.get_password(self.service, name)
            if head is None or not head.startswith("\x00parts:"):
                return head
            return "".join(keyring.get_password(self.service, f"{name}#{i}") or "" for i in range(int(head[7:])))
        except KeyringError as e:
            raise VaultError(f"Could not read the system credential store: {e}") from e

    def set(self, name: str, value: str) -> None:
        try:
            self.delete(name)
            if len(value) <= CHUNK:
                keyring.set_password(self.service, name, value)
                return
            chunks = [value[i:i + CHUNK] for i in range(0, len(value), CHUNK)]
            for i, c in enumerate(chunks):
                keyring.set_password(self.service, f"{name}#{i}", c)
            keyring.set_password(self.service, name, f"\x00parts:{len(chunks)}")
        except KeyringError as e:
            raise VaultError(f"Could not write to the system credential store: {e}") from e

    def delete(self, name: str) -> None:
        try:
            for i in range(self._parts(name)):
                keyring.delete_password(self.service, f"{name}#{i}")
            keyring.delete_password(self.service, name)
        except PasswordDeleteError:
            pass
        except KeyringError as e:
            raise VaultError(f"Could not change the system credential store: {e}") from e

    def has(self, name: str) -> bool:
        return self.get(name) is not None

    def get_json(self, name: str) -> dict[str, Any]:
        raw = self.get(name)
        return json.loads(raw) if raw else {}
