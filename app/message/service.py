from __future__ import annotations

from app.message.model import Message
from app.message.repo import MessageRepo


class MessageService:
    def __init__(self, repo: MessageRepo) -> None:
        self.repo = repo

    async def save(self, group_id: str, sender_id: str, content: str) -> Message:
        return await self.repo.save(group_id, sender_id, content)
