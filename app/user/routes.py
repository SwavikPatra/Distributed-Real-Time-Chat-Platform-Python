from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.middleware.auth import require_user
from app.user.handler import UserHandler
from app.user.repo import UserRepo
from app.user.service import UserService


def handler_for(request: Request) -> UserHandler:
    config = request.app.state.config
    return UserHandler(UserService(UserRepo(request.app.state.pool), config.jwt_secret))


def create_router() -> APIRouter:
    router = APIRouter(prefix="/api/auth", tags=["auth"])

    @router.post("/signup")
    async def signup(request: Request):
        return await handler_for(request).signup(request)

    @router.post("/login")
    async def login(request: Request):
        return await handler_for(request).login(request)

    @router.get("/me", tags=["auth"])
    async def me(user_id: str = Depends(require_user)) -> dict[str, str]:
        return {"user_id": user_id}

    return router
