from __future__ import annotations

import logging
from pathlib import Path

import asyncpg

from app.config import MAX_IDLE_CONNS, MAX_IDLE_TIME_SECONDS, MAX_OPEN_CONNS

log = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


async def create_pool(dsn: str) -> asyncpg.Pool:
    return await asyncpg.create_pool(
        dsn,
        min_size=MAX_IDLE_CONNS,
        max_size=MAX_OPEN_CONNS,
        max_inactive_connection_lifetime=MAX_IDLE_TIME_SECONDS,
    )


async def run_migrations(pool: asyncpg.Pool) -> None:
    async with pool.acquire() as conn:
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT now())"
        )
        applied = {row["name"] for row in await conn.fetch("SELECT name FROM schema_migrations")}
        for path in sorted(MIGRATIONS_DIR.glob("*.up.sql")):
            if path.name in applied:
                continue
            async with conn.transaction():
                await conn.execute(path.read_text())
                await conn.execute(
                    "INSERT INTO schema_migrations (name) VALUES ($1) ON CONFLICT DO NOTHING",
                    path.name,
                )
            log.info("applied migration %s", path.name)
