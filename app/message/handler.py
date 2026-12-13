from __future__ import annotations

import uuid

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.group.repo import GroupRepo
from app.message.model import CreateIn
from app.message.service import MessageService

MAX_CONTENT_LENGTH = 4000


class MessageHandler:
    def __init__(self, service: MessageService, groups: GroupRepo) -> None:
        self.service = service
        self.groups = groups

    async def create(self, request: Request, group_id: str, user_id: str) -> JSONResponse:
        try:
            parsed = str(uuid.UUID(group_id))
        except (ValueError, AttributeError, TypeError) as exc:
            raise HTTPException(status_code=400, detail="invalid group id") from exc
        if not await self.groups.is_member(parsed, user_id):
            raise HTTPException(status_code=403, detail="not a member of this group")
        try:
            body = CreateIn.model_validate(await request.json())
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="invalid request body") from exc
        content = body.content.strip()
        if not content:
            raise HTTPException(status_code=400, detail="empty message")
        if len(content) > MAX_CONTENT_LENGTH:
            raise HTTPException(status_code=400, detail="message too long")
        message = await self.service.save(parsed, user_id, content)
        return JSONResponse(status_code=201, content=message.model_dump(mode="json"))
