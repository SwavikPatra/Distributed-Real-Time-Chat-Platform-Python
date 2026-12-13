from __future__ import annotations

import time

import asyncpg
import bcrypt
import jwt

from app.user.model import LoginIn, SignupIn
from app.user.repo import UserRepo


class DuplicateUserError(Exception):
    pass


class InvalidCredentialsError(Exception):
    pass


class UserService:
    def __init__(self, repo: UserRepo, jwt_secret: str) -> None:
        self.repo = repo
        self.jwt_secret = jwt_secret

    async def signup(self, data: SignupIn) -> None:
        if await self.repo.user_exists(data.user_name):
            raise DuplicateUserError(f"User name {data.user_name} already exists")
        if await self.repo.email_exists(data.email):
            raise DuplicateUserError("email already exists")
        password_hash = bcrypt.hashpw(data.password.encode(), bcrypt.gensalt()).decode()
        try:
            await self.repo.create_user(data.user_name, data.email, password_hash)
        except asyncpg.UniqueViolationError as exc:
            raise DuplicateUserError("user already exists") from exc

    async def login(self, data: LoginIn) -> str:
        user = await self.repo.get_by_username(data.user_name)
        if user is None:
            raise InvalidCredentialsError("invalid credentials")
        try:
            valid = bcrypt.checkpw(data.password.encode(), user["password_hash"].encode())
        except ValueError:
            valid = False
        if not valid:
            raise InvalidCredentialsError("invalid credentials")
        now = int(time.time())
        return jwt.encode(
            {"userID": str(user["id"]), "exp": now + 24 * 60 * 60},
            self.jwt_secret,
            algorithm="HS256",
        )
