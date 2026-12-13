from __future__ import annotations

import uuid

import asyncpg

from app.message.model import Message


class MessageRepo:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def save(self, group_id: str, sender_id: str, content: str) -> Message:
        message_id = str(uuid.uuid4())
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "INSERT INTO messages (id, group_id, sender_id, content) "
                "VALUES ($1, $2, $3, $4) "
                "RETURNING id, group_id, sender_id, content, created_at",
                message_id,
                group_id,
                sender_id,
                content,
            )
        return Message(
            id=str(row["id"]),
            group_id=str(row["group_id"]),
            sender_id=str(row["sender_id"]),
            content=row["content"],
            created_at=row["created_at"],
        )
