from __future__ import annotations

from datetime import datetime

from app.group.model import Group, GroupDetail
from app.group.repo import GroupRepo
from app.message.model import Message


class NotMemberError(Exception):
    pass


class GroupNotFoundError(Exception):
    pass


class GroupService:
    def __init__(self, repo: GroupRepo) -> None:
        self.repo = repo

    async def require_member(self, group_id: str, user_id: str) -> None:
        if not await self.repo.group_exists(group_id):
            raise GroupNotFoundError()
        if not await self.repo.is_member(group_id, user_id):
            raise NotMemberError()

    async def create(self, name: str, user_id: str) -> Group:
        return await self.repo.create(name, user_id)

    async def by_user(self, user_id: str) -> list[Group]:
        return await self.repo.by_user(user_id)

    async def available(self, user_id: str) -> list[Group]:
        return await self.repo.available(user_id)

    async def detail(self, group_id: str) -> GroupDetail | None:
        return await self.repo.with_members(group_id)

    async def history(
        self, group_id: str, limit: int, before: datetime | None
    ) -> tuple[list[Message], bool]:
        if not await self.repo.group_exists(group_id):
            raise GroupNotFoundError()
        return await self.repo.history(group_id, limit, before)

    async def add_members(self, group_id: str, user_ids: list[str]) -> None:
        await self.repo.add_members(group_id, user_ids)

    async def join(self, group_id: str, user_id: str) -> None:
        await self.repo.join(group_id, user_id)

    async def leave(self, group_id: str, user_id: str) -> None:
        if not await self.repo.leave(group_id, user_id):
            raise NotMemberError()
