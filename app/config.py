from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

MAX_OPEN_CONNS = 20
MAX_IDLE_CONNS = 10
MAX_IDLE_TIME_SECONDS = 5 * 60


@dataclass(frozen=True)
class Config:
    port: str
    server_id: str
    db_url: str
    redis_addr: str
    jwt_secret: str

    @classmethod
    def from_env(cls) -> Config:
        load_dotenv()
        db_url = os.getenv("DATABASE_URL", "")
        if not db_url:
            raise ValueError("DATABASE_URL is required")
        port = os.getenv("PORT") or "8001"
        return cls(
            port=port,
            server_id=os.getenv("SERVER_ID") or port,
            db_url=db_url,
            redis_addr=os.getenv("REDIS_ADDR") or "localhost:6379",
            jwt_secret=os.getenv("JWT_SECRET") or "dev-secret-change-me",
        )
