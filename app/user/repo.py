from __future__ import annotations

import asyncpg


class UserRepo:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def user_exists(self, username: str) -> bool:
        async with self.pool.acquire() as conn:
            return bool(
                await conn.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM users WHERE username = $1)", username
                )
            )

    async def email_exists(self, email: str) -> bool:
        async with self.pool.acquire() as conn:
            return bool(
                await conn.fetchval("SELECT EXISTS(SELECT 1 FROM users WHERE email = $1)", email)
            )

    async def create_user(self, username: str, email: str, password_hash: str) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO users (email, username, password_hash) VALUES ($1, $2, $3)",
                email,
                username,
                password_hash,
            )

    async def get_by_username(self, username: str) -> asyncpg.Record | None:
        async with self.pool.acquire() as conn:
            return await conn.fetchrow(
                "SELECT id, username, email, password_hash, created_at "
                "FROM users WHERE username = $1",
                username,
            )
