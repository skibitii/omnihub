"""Crash-recovery snapshots.

One JSONL file per run. Every write replaces the whole file through a temp file,
fsync and rename, so a power cut leaves either the old file or the new one and
never half a line. Each line carries a checksum so a damaged line is skipped.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

import psutil

KEEP_LINES = 12


def _digest(body: str) -> str:
    return hashlib.sha256(body.encode()).hexdigest()[:16]


def atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    for attempt in range(10):  # antivirus can hold the target open for a moment
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.02 * (attempt + 1))


class SnapshotStore:
    def __init__(self, folder: Path):
        self.folder = folder
        self._locks: dict[str, asyncio.Lock] = {}
        for stale in folder.glob("*.tmp"):
            stale.unlink(missing_ok=True)

    def path(self, run_id: str) -> Path:
        return self.folder / f"{run_id}.jsonl"

    async def write(self, run_id: str, phase: str, state: dict[str, Any]) -> None:
        async with self._locks.setdefault(run_id, asyncio.Lock()):
            await asyncio.to_thread(self._write, run_id, phase, state)

    def _write(self, run_id: str, phase: str, state: dict[str, Any]) -> None:
        path = self.path(run_id)
        lines = path.read_text("utf-8").splitlines() if path.exists() else []
        body = json.dumps({"ts": time.time(), "run_id": run_id, "phase": phase, "state": state}, ensure_ascii=False)
        lines.append(json.dumps({"sha": _digest(body), "body": body}, ensure_ascii=False))
        atomic_write(path, "\n".join(lines[-KEEP_LINES:]) + "\n")

    def read(self, run_id: str) -> list[dict[str, Any]]:
        path = self.path(run_id)
        out = []
        if not path.exists():
            return out
        for line in path.read_text("utf-8", errors="replace").splitlines():
            try:
                rec = json.loads(line)
                if rec["sha"] == _digest(rec["body"]):
                    out.append(json.loads(rec["body"]))
            except (ValueError, KeyError, TypeError):
                continue
        return out

    def latest(self, run_id: str) -> dict[str, Any] | None:
        recs = self.read(run_id)
        return recs[-1] if recs else None

    def run_ids(self) -> list[str]:
        return [p.stem for p in self.folder.glob("*.jsonl")]

    def discard(self, run_id: str) -> None:
        self.path(run_id).unlink(missing_ok=True)
        self._locks.pop(run_id, None)


class SessionMarker:
    """Tells a clean exit from a crash: the marker says clean only after a normal shutdown."""

    def __init__(self, path: Path):
        self.path = path

    def begin(self) -> bool:
        """Mark the session as open. Returns True when the previous one ended badly."""
        dirty = False
        if self.path.exists():
            try:
                prev = json.loads(self.path.read_text("utf-8"))
                dirty = not prev.get("clean", False)
                pid = prev.get("pid")
                if dirty and pid != os.getpid() and self._same_process(pid, prev.get("started", 0)):
                    raise RuntimeError(f"OmniHub is already running with this data folder (process {pid}).")
            except ValueError:
                dirty = True
        atomic_write(self.path, json.dumps({
            "clean": False, "pid": os.getpid(), "started": psutil.Process().create_time()}))
        return dirty

    @staticmethod
    def _same_process(pid: int | None, started: float) -> bool:
        try:
            return bool(pid) and abs(psutil.Process(pid).create_time() - started) < 1
        except psutil.Error:
            return False

    def end(self) -> None:
        atomic_write(self.path, json.dumps({"clean": True, "ended": time.time()}))
