"""Starts the OmniHub engine: python -m omnihub"""
from __future__ import annotations

import asyncio
import logging
import logging.handlers
import os
import sqlite3
import json

import psutil
import uvicorn

from .config import Config
from .core import App
from .server import create


def lan_enabled(config: Config) -> bool:
    """Read before the server starts, because it decides which address to listen on."""
    try:
        con = sqlite3.connect(config.db_path)
        try:
            row = con.execute("SELECT value FROM settings WHERE key='general'").fetchone()
            return bool(row and json.loads(row[0]).get("allow_lan"))
        finally:
            con.close()
    except (sqlite3.Error, ValueError):
        return False


async def main() -> None:
    config = Config()
    log = logging.handlers.RotatingFileHandler(config.data_dir / "omnihub.log", maxBytes=2_000_000, backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.WARNING, handlers=[log, logging.StreamHandler()], format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if "OMNIHUB_HOST" not in os.environ and lan_enabled(config):
        config.host = "0.0.0.0"
    app = App(config)
    server = uvicorn.Server(uvicorn.Config(create(app), host=config.host, port=config.port, log_level="warning", timeout_graceful_shutdown=3,
                                           ws_max_size=1_000_000))
    app.on_exit = lambda: setattr(server, "should_exit", True)

    async def watch_parent(pid: int) -> None:
        """If the desktop window dies, finish cleanly instead of staying behind."""
        while psutil.pid_exists(pid):
            await asyncio.sleep(2)
        server.should_exit = True
    watcher = asyncio.create_task(watch_parent(int(p))) if (p := os.environ.get("OMNIHUB_PARENT_PID")) else None
    await server.serve()
    if watcher:
        watcher.cancel()


if __name__ == "__main__":
    asyncio.run(main())
