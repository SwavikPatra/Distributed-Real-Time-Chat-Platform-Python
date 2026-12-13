from __future__ import annotations

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.user.model import LoginIn, SignupIn
from app.user.service import DuplicateUserError, InvalidCredentialsError, UserService


class UserHandler:
    def __init__(self, service: UserService) -> None:
        self.service = service

    async def signup(self, request: Request) -> JSONResponse:
        try:
            body = SignupIn.model_validate(await request.json())
        except (ValidationError, ValueError) as exc:
            return JSONResponse(
                status_code=400, content={"error": "Error in input", "err": str(exc)}
            )
        try:
            await self.service.signup(body)
        except DuplicateUserError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return JSONResponse(
            status_code=201, content={"Success": "User created successfully."}
        )

    async def login(self, request: Request) -> JSONResponse:
        try:
            body = LoginIn.model_validate(await request.json())
        except (ValidationError, ValueError) as exc:
            return JSONResponse(
                status_code=400, content={"error": "Error in input", "err": str(exc)}
            )
        try:
            token = await self.service.login(body)
        except InvalidCredentialsError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        return JSONResponse(
            status_code=200, content={"message": "Login successfull", "token": token}
        )
