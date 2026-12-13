from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class Message(BaseModel):
    id: str
    group_id: str
    sender_id: str
    content: str
    created_at: datetime


class CreateIn(BaseModel):
    content: str
