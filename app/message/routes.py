from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.group.repo import GroupRepo
from app.message.handler import MessageHandler
from app.message.repo import MessageRepo
from app.message.service import MessageService
from app.middleware.auth import require_user


def handler_for(request: Request) -> MessageHandler:
    pool = request.app.state.pool
    return MessageHandler(MessageService(MessageRepo(pool)), GroupRepo(pool))


def create_router() -> APIRouter:
    router = APIRouter(prefix="/api/message", tags=["message"])

    @router.post("/{group_id}")
    async def create(
        group_id: str, request: Request, user_id: str = Depends(require_user)
    ):
        return await handler_for(request).create(request, group_id, user_id)

    return router
