from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class Group(BaseModel):
    id: str
    name: str
    created_by: str
    created_at: datetime


class Member(BaseModel):
    user_id: str
    username: str
    joined_at: datetime


class GroupDetail(Group):
    members: list[Member] | None = None


class CreateIn(BaseModel):
    name: str


class AddMembersIn(BaseModel):
    user_ids: list[str]
