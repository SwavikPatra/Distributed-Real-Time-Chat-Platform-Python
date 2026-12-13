from __future__ import annotations

import uuid

import jwt
from fastapi import HTTPException, Request


def parse_token(token: str, secret: str) -> str | None:
    try:
        claims = jwt.decode(token, secret, algorithms=["HS256"])
        user_id = claims.get("userID")
        if not isinstance(user_id, str) or not user_id:
            return None
        uuid.UUID(user_id)
        return user_id
    except (jwt.PyJWTError, ValueError, TypeError):
        return None


async def require_user(request: Request) -> str:
    header = request.headers.get("Authorization", "")
    if header.startswith("Bearer "):
        token = header[len("Bearer ") :]
    else:
        token = request.query_params.get("token", "")
        if not token:
            raise HTTPException(status_code=401, detail="missing bearer token")
    secret = request.app.state.config.jwt_secret
    user_id = parse_token(token, secret)
    if user_id is None:
        raise HTTPException(status_code=401, detail="invalid token")
    return user_id
