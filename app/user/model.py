from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class User(BaseModel):
    id: str
    username: str
    email: str
    created_at: datetime


class SignupIn(BaseModel):
    user_name: str
    email: str
    password: str


class LoginIn(BaseModel):
    user_name: str
    password: str
