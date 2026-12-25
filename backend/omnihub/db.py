"""SQLite storage. WAL + synchronous=FULL so a committed row survives a power cut."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS workspaces (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS threads (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'chat',
  workspace_id TEXT, config TEXT NOT NULL DEFAULT '{}', archived INTEGER NOT NULL DEFAULT 0,
  created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS messages (
  id TEXT PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
  run_id TEXT, kind TEXT NOT NULL, role_id TEXT, role_name TEXT, model TEXT,
  content TEXT NOT NULL DEFAULT '', parts TEXT NOT NULL DEFAULT '[]', usage TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'done', created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS ix_messages_thread ON messages(thread_id, created);
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, status TEXT NOT NULL, state TEXT NOT NULL DEFAULT '{}', error TEXT,
  tokens INTEGER NOT NULL DEFAULT 0, cost REAL NOT NULL DEFAULT 0,
  created REAL NOT NULL, updated REAL NOT NULL);
CREATE INDEX IF NOT EXISTS ix_runs_status ON runs(status);
CREATE TABLE IF NOT EXISTS artifacts (
  id TEXT PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
  run_id TEXT, name TEXT NOT NULL, kind TEXT NOT NULL, content TEXT NOT NULL, created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS ix_artifacts_thread ON artifacts(thread_id, created);
CREATE TABLE IF NOT EXISTS memories (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, content TEXT NOT NULL, pinned INTEGER NOT NULL DEFAULT 1,
  source TEXT NOT NULL DEFAULT 'user', created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, run_id TEXT, thread_id TEXT,
  actor TEXT, tool TEXT NOT NULL, args TEXT NOT NULL, decision TEXT NOT NULL, result TEXT);
CREATE INDEX IF NOT EXISTS ix_audit_run ON audit(run_id);
"""

JSON_COLS = {"config", "parts", "usage", "state", "args"}


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def decode(row: aiosqlite.Row) -> dict[str, Any]:
    d = dict(row)
    for k in JSON_COLS & d.keys():
        if isinstance(d[k], str):
            d[k] = json.loads(d[k])
    return d


def encode(values: dict[str, Any]) -> dict[str, Any]:
    return {k: json.dumps(v, ensure_ascii=False) if k in JSON_COLS and not isinstance(v, str) else v
            for k, v in values.items()}


def is_healthy(path: Path) -> bool:
    if not path.exists():
        return True
    try:
        con = sqlite3.connect(path)
        try:
            return con.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            con.close()
    except sqlite3.DatabaseError:
        return False


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.quarantined: Path | None = None
        self._con: aiosqlite.Connection | None = None
        self._lock = asyncio.Lock()

    @property
    def con(self) -> aiosqlite.Connection:
        assert self._con is not None, "database is not open"
        return self._con

    async def open(self) -> None:
        if not await asyncio.to_thread(is_healthy, self.path):
            # Keep the damaged file for the user; snapshots rebuild what they can.
            stamp = time.strftime("%Y%m%d-%H%M%S")
            self.quarantined = self.path.with_name(f"{self.path.stem}.damaged-{stamp}.db")
            self.path.replace(self.quarantined)
            for suffix in ("-wal", "-shm"):
                side = self.path.with_name(self.path.name + suffix)
                if side.exists():
                    side.replace(self.quarantined.with_name(self.quarantined.name + suffix))
        self._con = await aiosqlite.connect(self.path, isolation_level=None)
        self._con.row_factory = aiosqlite.Row
        await self._con.execute("PRAGMA journal_mode=WAL")
        await self._con.execute("PRAGMA synchronous=FULL")
        await self._con.execute("PRAGMA foreign_keys=ON")
        await self._con.execute("PRAGMA busy_timeout=5000")
        await self._con.executescript(SCHEMA)

    async def close(self) -> None:
        if self._con:
            await self._con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            await self._con.close()
            self._con = None

    async def pragma(self, name: str) -> Any:
        async with self.con.execute(f"PRAGMA {name}") as cur:
            return (await cur.fetchone())[0]

    @asynccontextmanager
    async def tx(self):
        """Serialised write transaction: everything inside commits, or nothing does."""
        async with self._lock:
            try:
                await self.con.execute("BEGIN IMMEDIATE")
                yield self.con
            except BaseException:
                with suppress(sqlite3.OperationalError):  # it did not even begin
                    await self._surely("ROLLBACK")
                raise
            await self._surely("COMMIT")

    async def _surely(self, sql: str) -> None:
        """Also finishes when the work is stopped at this very moment. A transaction left open would block every later save."""
        async def do() -> None:
            await self.con.execute(sql)
        task, stopped = asyncio.create_task(do()), False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                stopped = True
        task.result()
        if stopped:
            raise asyncio.CancelledError

    async def insert(self, table: str, **values: Any) -> dict[str, Any]:
        v = encode(values)
        async with self.tx() as con:
            await con.execute(
                f"INSERT INTO {table} ({','.join(v)}) VALUES ({','.join('?' * len(v))})", tuple(v.values()))
        return values

    async def update(self, table: str, id_: str, **values: Any) -> None:
        if not values:
            return
        v = encode(values)
        async with self.tx() as con:
            await con.execute(
                f"UPDATE {table} SET {','.join(f'{k}=?' for k in v)} WHERE id=?", (*v.values(), id_))

    async def delete(self, table: str, id_: str) -> None:
        async with self.tx() as con:
            await con.execute(f"DELETE FROM {table} WHERE id=?", (id_,))

    async def all(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        async with self.con.execute(sql, args) as cur:
            return [decode(r) for r in await cur.fetchall()]

    async def one(self, sql: str, *args: Any) -> dict[str, Any] | None:
        async with self.con.execute(sql, args) as cur:
            r = await cur.fetchone()
            return decode(r) if r else None

    async def get(self, table: str, id_: str) -> dict[str, Any] | None:
        return await self.one(f"SELECT * FROM {table} WHERE id=?", id_)

    # settings -----------------------------------------------------------
    async def get_setting(self, key: str, default: Any = None) -> Any:
        row = await self.one("SELECT value FROM settings WHERE key=?", key)
        return json.loads(row["value"]) if row else default

    async def set_setting(self, key: str, value: Any) -> None:
        async with self.tx() as con:
            await con.execute(
                "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value, ensure_ascii=False)))
