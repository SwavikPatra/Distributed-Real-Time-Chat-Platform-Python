from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.group.handler import GroupHandler, parse_group_id
from app.group.repo import GroupRepo
from app.group.service import GroupService
from app.middleware.auth import require_user


def handler_for(request: Request) -> GroupHandler:
    return GroupHandler(GroupService(GroupRepo(request.app.state.pool)))


def create_router() -> APIRouter:
    router = APIRouter(prefix="/api/group", tags=["group"])

    @router.get("/")
    async def list_groups(
        request: Request,
        user_id: str = Depends(require_user),
        available: bool = False,
    ):
        return await handler_for(request).list_groups(user_id, available)

    @router.post("/")
    async def create(request: Request, user_id: str = Depends(require_user)):
        return await handler_for(request).create(request, user_id)

    @router.get("/{group_id}")
    async def get_group(
        group_id: str, request: Request, user_id: str = Depends(require_user)
    ):
        return await handler_for(request).get_group(parse_group_id(group_id), user_id)

    @router.get("/{group_id}/messages")
    async def history(
        group_id: str,
        request: Request,
        user_id: str = Depends(require_user),
        limit: str | None = None,
        before: str | None = None,
    ):
        return await handler_for(request).history(parse_group_id(group_id), user_id, limit, before)

    @router.post("/{group_id}/join")
    async def join(group_id: str, request: Request, user_id: str = Depends(require_user)):
        return await handler_for(request).join(parse_group_id(group_id), user_id)

    @router.post("/{group_id}/members")
    async def add_members(
        group_id: str, request: Request, user_id: str = Depends(require_user)
    ):
        return await handler_for(request).add_members(request, parse_group_id(group_id), user_id)

    @router.delete("/{group_id}/members/me")
    async def leave(group_id: str, request: Request, user_id: str = Depends(require_user)):
        return await handler_for(request).leave(parse_group_id(group_id), user_id)

    return router
