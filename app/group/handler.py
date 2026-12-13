from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.group.model import AddMembersIn, CreateIn
from app.group.service import (
    GroupNotFoundError,
    GroupService,
    NotMemberError,
)

DEFAULT_HISTORY_LIMIT = 50
MAX_HISTORY_LIMIT = 100


def parse_group_id(raw: str) -> str:
    try:
        return str(uuid.UUID(raw))
    except (ValueError, AttributeError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid group id") from exc


def parse_before(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail="invalid before cursor, expected RFC3339 timestamp"
        ) from exc


class GroupHandler:
    def __init__(self, service: GroupService) -> None:
        self.service = service

    async def gate(self, group_id: str, user_id: str) -> None:
        try:
            await self.service.require_member(group_id, user_id)
        except NotMemberError as exc:
            raise HTTPException(status_code=403, detail="not a member of this group") from exc
        except GroupNotFoundError as exc:
            raise HTTPException(status_code=404, detail="group not found") from exc

    async def list_groups(self, user_id: str, available: bool) -> dict:
        groups = (
            await self.service.available(user_id)
            if available
            else await self.service.by_user(user_id)
        )
        return {"groups": [group.model_dump(mode="json") for group in groups]}

    async def create(self, request: Request, user_id: str) -> JSONResponse:
        try:
            body = CreateIn.model_validate(await request.json())
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="invalid request body") from exc
        group = await self.service.create(body.name, user_id)
        return JSONResponse(status_code=201, content=group.model_dump(mode="json"))

    async def get_group(self, group_id: str, user_id: str) -> dict:
        await self.gate(group_id, user_id)
        detail = await self.service.detail(group_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="group not found")
        return detail.model_dump(mode="json")

    async def history(
        self, group_id: str, user_id: str, raw_limit: str | None, raw_before: str | None
    ) -> dict:
        await self.gate(group_id, user_id)
        limit = DEFAULT_HISTORY_LIMIT
        if raw_limit is not None:
            try:
                limit = int(raw_limit)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="invalid limit") from exc
            if limit < 1:
                raise HTTPException(status_code=400, detail="invalid limit")
            limit = min(limit, MAX_HISTORY_LIMIT)
        before = parse_before(raw_before)
        try:
            messages, has_more = await self.service.history(group_id, limit, before)
        except GroupNotFoundError as exc:
            raise HTTPException(status_code=404, detail="group not found") from exc
        return {
            "messages": [message.model_dump(mode="json") for message in messages],
            "has_more": has_more,
        }

    async def join(self, group_id: str, user_id: str) -> dict[str, str]:
        if not await self.service.repo.group_exists(group_id):
            raise HTTPException(status_code=404, detail="group not found")
        await self.service.join(group_id, user_id)
        return {"message": "joined group"}

    async def add_members(self, request: Request, group_id: str, user_id: str) -> dict[str, str]:
        try:
            body = AddMembersIn.model_validate(await request.json())
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="invalid request body") from exc
        await self.gate(group_id, user_id)
        await self.service.add_members(group_id, body.user_ids)
        return {"message": "members added"}

    async def leave(self, group_id: str, user_id: str) -> dict[str, str]:
        await self.gate(group_id, user_id)
        try:
            await self.service.leave(group_id, user_id)
        except NotMemberError as exc:
            raise HTTPException(status_code=403, detail="not a member of this group") from exc
        return {"message": "left group"}
