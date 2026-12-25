"""Paths and process-wide configuration."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Config:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("OMNIHUB_DATA", ROOT / "data")))
    host: str = field(default_factory=lambda: os.environ.get("OMNIHUB_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(os.environ.get("OMNIHUB_PORT", "8765")))
    token: str = ""

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir).resolve()
        for d in (self.data_dir, self.snapshots, self.exports, self.workspaces):
            d.mkdir(parents=True, exist_ok=True)
        self.token = self.token or os.environ.get("OMNIHUB_TOKEN") or self._load_token()

    def _load_token(self) -> str:
        """The pairing token stays the same between starts so paired phones keep working."""
        path = self.data_dir / "access-token"
        if path.exists() and (t := path.read_text("ascii").strip()):
            return t
        t = secrets.token_urlsafe(32)
        path.write_text(t, "ascii")
        return t

    @property
    def db_path(self) -> Path:
        return self.data_dir / "omnihub.db"

    @property
    def snapshots(self) -> Path:
        return self.data_dir / "snapshots"

    @property
    def exports(self) -> Path:
        return self.data_dir / "exports"

    @property
    def workspaces(self) -> Path:
        return self.data_dir / "workspaces"

    @property
    def dist(self) -> Path:
        return Path(os.environ.get("OMNIHUB_DIST") or ROOT / "frontend" / "dist")
