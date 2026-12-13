from __future__ import annotations

import asyncpg

from app.group.model import Group, GroupDetail, Member
from app.message.model import Message


class GroupRepo:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def group_exists(self, group_id: str) -> bool:
        async with self.pool.acquire() as conn:
            return bool(
                await conn.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM groups WHERE id = $1)", group_id
                )
            )

    async def member_info(self, group_id: str, user_id: str) -> tuple[str, bool]:
        async with self.pool.acquire() as conn:
            username = await conn.fetchval(
                "SELECT u.username FROM memberships m INNER JOIN users u ON u.id = m.user_id "
                "WHERE m.group_id = $1 AND m.user_id = $2",
                group_id,
                user_id,
            )
        return (username, True) if username is not None else ("", False)

    async def create(self, name: str, user_id: str) -> Group:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "INSERT INTO groups (name, created_by) VALUES ($1, $2) "
                "RETURNING id, name, created_by, created_at",
                name,
                user_id,
            )
            await conn.execute(
                "INSERT INTO memberships (group_id, user_id) VALUES ($1, $2)",
                str(row["id"]),
                user_id,
            )
        return _group(row)

    async def history(
        self, group_id: str, limit: int, before: object | None
    ) -> tuple[list[Message], bool]:
        async with self.pool.acquire() as conn:
            sql = (
                "SELECT id, group_id, sender_id, content, created_at FROM messages "
                "WHERE group_id = $1"
            )
            args: list[object] = [group_id]
            if before is not None:
                sql += " AND created_at < $2"
                args.append(before)
            sql += f" ORDER BY created_at DESC LIMIT ${len(args) + 1}"
            args.append(limit + 1)
            rows = await conn.fetch(sql, *args)
        has_more = len(rows) > limit
        return [_message(row) for row in rows[:limit]], has_more

    async def by_user(self, user_id: str) -> list[Group]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT g.id, g.name, g.created_by, g.created_at FROM groups g "
                "INNER JOIN memberships m ON g.id = m.group_id WHERE m.user_id = $1 "
                "ORDER BY g.created_at DESC",
                user_id,
            )
        return [_group(row) for row in rows]

    async def available(self, user_id: str) -> list[Group]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT g.id, g.name, g.created_by, g.created_at FROM groups g "
                "WHERE NOT EXISTS (SELECT 1 FROM memberships m "
                "WHERE m.group_id = g.id AND m.user_id = $1) ORDER BY g.created_at DESC",
                user_id,
            )
        return [_group(row) for row in rows]

    async def with_members(self, group_id: str) -> GroupDetail | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT id, name, created_by, created_at FROM groups WHERE id = $1", group_id
            )
            if row is None:
                return None
            members = await conn.fetch(
                "SELECT m.user_id, u.username, m.joined_at FROM memberships m "
                "INNER JOIN users u ON m.user_id = u.id WHERE m.group_id = $1",
                group_id,
            )
        detail = _group(row).model_dump()
        detail["members"] = [
            Member(
                user_id=str(m["user_id"]),
                username=m["username"],
                joined_at=m["joined_at"],
            )
            for m in members
        ]
        return GroupDetail(**detail)

    async def add_members(self, group_id: str, user_ids: list[str]) -> None:
        async with self.pool.acquire() as conn:
            for user_id in user_ids:
                await conn.execute(
                    "INSERT INTO memberships (group_id, user_id) VALUES ($1, $2) "
                    "ON CONFLICT DO NOTHING",
                    group_id,
                    user_id,
                )

    async def is_member(self, group_id: str, user_id: str) -> bool:
        async with self.pool.acquire() as conn:
            return bool(
                await conn.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM memberships WHERE group_id = $1 AND user_id = $2)",
                    group_id,
                    user_id,
                )
            )

    async def join(self, group_id: str, user_id: str) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO memberships (group_id, user_id) VALUES ($1, $2) "
                "ON CONFLICT DO NOTHING",
                group_id,
                user_id,
            )

    async def leave(self, group_id: str, user_id: str) -> bool:
        async with self.pool.acquire() as conn:
            result = await conn.execute(
                "DELETE FROM memberships WHERE group_id = $1 AND user_id = $2",
                group_id,
                user_id,
            )
        return result == "DELETE 1"


def _group(row: asyncpg.Record) -> Group:
    return Group(
        id=str(row["id"]),
        name=row["name"],
        created_by=str(row["created_by"]),
        created_at=row["created_at"],
    )


def _message(row: asyncpg.Record) -> Message:
    return Message(
        id=str(row["id"]),
        group_id=str(row["group_id"]),
        sender_id=str(row["sender_id"]),
        content=row["content"],
        created_at=row["created_at"],
    )
